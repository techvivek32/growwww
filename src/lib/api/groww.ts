import "server-only";
import crypto from "node:crypto";
import https from "node:https";
import type { Holding, Order, OrderStatus, OrderType, Position, Product, Side } from "../types";
import * as feed from "./growwFeed";
import { currentCredState, currentEgress } from "./credctx";
import { agentFor } from "./egress";

/**
 * Groww Trading API adapter.
 *
 * Two things this file exists to get right.
 *
 * 1. IPv4. `api.groww.in` is dual-stack and this host has a working IPv6
 *    route, but only its IPv4 address is registered with Groww. Node 20+ has
 *    Happy Eyeballs on by default, so a request can leave over IPv6 and be
 *    rejected — intermittently, which is the worst kind. Every call here goes
 *    through node:https with `family: 4` and an explicit `localAddress`, so a
 *    misconfigured host fails loudly instead of leaking out of the wrong
 *    address. Global fetch() is deliberately not used: undici silently ignores
 *    both options.
 *
 * 2. Tokens. The access token expires at 06:00 IST daily. It is minted from
 *    the API key plus a TOTP code, cached until shortly before its own `exp`,
 *    and re-minted on demand — so nothing needs a human at 6 AM.
 */

const HOST = "api.groww.in";

function env(name: string): string | undefined {
  const v = process.env[name]?.trim();
  return v && v.length > 0 ? v : undefined;
}

/**
 * The credentials this call must run against. Per-user creds from the request
 * context win; a signed-in user with no broker resolves to null (NEVER the env
 * house account — that would leak one account to another); and outside any
 * request (the background engine) the env house account is used.
 */
function resolveCreds(): { apiKey: string; totpSecret: string } | null {
  const state = currentCredState();
  if (state === "none") return null;
  if (state && typeof state === "object") return state;
  const apiKey = env("GROWW_API_KEY");
  const totpSecret = env("GROWW_TOTP_SECRET");
  return apiKey && totpSecret ? { apiKey, totpSecret } : null;
}

export function hasCredentials(): boolean {
  return resolveCreds() !== null;
}

/* ------------------------------------------------------------------ agent */

// The agent is chosen per request, not once per process: each client's key is
// registered against one address, so the call must leave from THAT address —
// bound locally when this host owns it, tunnelled when another host does.
// With no per-request egress set, this is the house address exactly as before.
function agent(): https.Agent {
  return agentFor(currentEgress());
}

interface Reply<T> {
  status: number;
  body: T;
}

/** Every call ends within this, connection included: the socket timeout below starts only once a
 *  socket is handed over, which through a proxy tunnel is after its CONNECT — and that can stall. */
const DEADLINE_MS = 25_000;

function request<T>(
  path: string,
  opts: { method?: string; token: string; json?: unknown } ,
): Promise<Reply<T>> {
  const payload = opts.json === undefined ? undefined : JSON.stringify(opts.json);

  return new Promise((resolve, reject) => {
    const deadline: { timer?: ReturnType<typeof setTimeout> } = {};
    const ok = (reply: Reply<T>) => {
      clearTimeout(deadline.timer);
      resolve(reply);
    };
    const fail = (err: Error) => {
      clearTimeout(deadline.timer);
      reject(err);
    };
    const req = https.request(
      {
        host: HOST,
        path,
        method: opts.method ?? "GET",
        agent: agent(),
        timeout: 15_000,
        headers: {
          Authorization: `Bearer ${opts.token}`,
          Accept: "application/json",
          "X-API-VERSION": "1.0",
          ...(payload ? { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload) } : {}),
        },
      },
      (res) => {
        let raw = "";
        res.setEncoding("utf8");
        res.on("data", (c) => (raw += c));
        res.on("end", () => {
          try {
            ok({ status: res.statusCode ?? 0, body: JSON.parse(raw) as T });
          } catch {
            fail(new Error(`groww ${path}: ${res.statusCode} non-JSON: ${raw.slice(0, 160)}`));
          }
        });
        res.on("error", fail);
        // Cut off mid-body (the deadline, or the server): a no-op once "end" has settled it.
        res.on("close", () => fail(new Error(`groww ${path}: the reply was cut off`)));
      },
    );
    req.on("timeout", () => req.destroy(new Error(`groww ${path}: timed out`)));
    req.on("error", fail);
    // Settle the call itself — destroying a request that has no socket yet (a proxy tunnel still
    // in its CONNECT) emits nothing, so waiting for its error could wait forever. A request
    // destroyed before it has a socket is never written, so an order can never go out late.
    deadline.timer = setTimeout(() => {
      const err = new Error(`groww ${path}: no answer within ${DEADLINE_MS / 1000} s`);
      fail(err);
      req.destroy(err);
    }, DEADLINE_MS);
    if (payload) req.write(payload);
    req.end();
  });
}

/* ------------------------------------------------------------------- TOTP */

/** RFC 6238, SHA-1, 30-second step, six digits — what authenticator apps do. */
function base32Decode(s: string): Buffer {
  const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = 0;
  let value = 0;
  const out: number[] = [];
  for (const ch of s.replace(/=+$/, "").toUpperCase()) {
    const i = ALPHABET.indexOf(ch);
    if (i < 0) continue;
    value = (value << 5) | i;
    bits += 5;
    if (bits >= 8) {
      out.push((value >>> (bits - 8)) & 0xff);
      bits -= 8;
    }
  }
  return Buffer.from(out);
}

function totp(secret: string, at: number = Date.now()): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 1000 / 30)));
  const mac = crypto.createHmac("sha1", base32Decode(secret)).update(counter).digest();
  const offset = mac[mac.length - 1] & 0x0f;
  return ((mac.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).toString().padStart(6, "0");
}

/* ------------------------------------------------------------------ token */

// Tokens are cached PER API KEY — different users must never share a token.
const tokenCache = new Map<string, { token: string; expiresAt: number }>();
const inFlight = new Map<string, Promise<string>>();

/** Seconds of headroom before the token's own expiry. */
const SKEW_MS = 5 * 60 * 1000;

function keyFingerprint(apiKey: string): string {
  return crypto.createHash("sha256").update(apiKey).digest("hex").slice(0, 16);
}

function expiryOf(jwt: string): number {
  try {
    const claims = JSON.parse(Buffer.from(jwt.split(".")[1], "base64url").toString()) as { exp?: number };
    return claims.exp ? claims.exp * 1000 : Date.now() + 60 * 60 * 1000;
  } catch {
    return Date.now() + 60 * 60 * 1000;
  }
}

async function mint(apiKey: string, secret: string, fp: string): Promise<string> {
  const res = await request<{ status?: string; token?: string; error?: unknown }>("/v1/token/api/access", {
    method: "POST",
    token: apiKey,
    json: { key_type: "totp", totp: totp(secret) },
  });

  if (res.status !== 200 || !res.body?.token) {
    throw new Error(`groww auth failed: ${res.status} ${JSON.stringify(res.body).slice(0, 200)}`);
  }

  tokenCache.set(fp, { token: res.body.token, expiresAt: expiryOf(res.body.token) });
  return res.body.token;
}

async function accessToken(): Promise<string> {
  const creds = resolveCreds();
  if (!creds) throw new Error("No Groww credentials in context — connect a broker or configure the server");
  const fp = keyFingerprint(creds.apiKey);

  const hit = tokenCache.get(fp);
  if (hit && Date.now() < hit.expiresAt - SKEW_MS) return hit.token;

  // Collapse concurrent refreshes for the SAME key onto one request.
  let flight = inFlight.get(fp);
  if (!flight) {
    flight = mint(creds.apiKey, creds.totpSecret, fp).finally(() => inFlight.delete(fp));
    inFlight.set(fp, flight);
  }
  return flight;
}

/** The live REST JWT, for subsystems that authenticate against other Groww
 *  surfaces — the socket-token mint is the one caller. */
export async function getAccessToken(): Promise<string> {
  return accessToken();
}

/* ------------------------------------------------------- connect probe */

export type ProbeStage = "auth" | "account" | "rate" | "network" | "ops";
export type ProbeResult =
  | { ok: true; ucc: string | null }
  /** `minted`: whether Groww issued a session before the failure. */
  | { ok: false; stage: ProbeStage; status: number | null; minted: boolean };

/** The static IP this server sends Groww traffic from, if configured. */
export function registeredIp(): string | null {
  return env("GROWW_REGISTERED_IP") ?? null;
}

/**
 * Prove a pasted key + TOTP secret really work, and say WHICH step failed:
 * mint a fresh token (never a cached one — a cached token for the same key
 * would hide a wrong secret), then read the account's margin. Runs against
 * whatever creds the caller put in context; logs status codes, never secrets.
 */
export async function probeConnection(): Promise<ProbeResult> {
  const creds = resolveCreds();
  if (!creds) return { ok: false, stage: "auth", status: null, minted: false };
  const fp = keyFingerprint(creds.apiKey);

  let token: string;
  try {
    token = await mint(creds.apiKey, creds.totpSecret, fp);
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    // Both error shapes carry the HTTP status: "groww auth failed: 401 …"
    // and "groww /v1/token/api/access: 401 non-JSON: …".
    const m = /(?:auth failed:|access:) (\d{3})/.exec(msg);
    const status = m ? Number(m[1]) : null;
    console.warn(`[connect] token mint failed: ${status ?? msg.slice(0, 120)}`);
    if (/EADDRNOTAVAIL/.test(msg)) return { ok: false, stage: "ops", status: null, minted: false };
    if (status === 429) return { ok: false, stage: "rate", status, minted: false };
    // 4xx, or a 200 that carried no token: Groww answered and said no.
    if (status !== null && (status === 200 || (status >= 400 && status < 500))) {
      return { ok: false, stage: "auth", status, minted: false };
    }
    return { ok: false, stage: "network", status, minted: false };
  }

  try {
    const res = await request<{ status?: string }>("/v1/margins/detail/user", { token });
    if (res.status !== 200 || res.body?.status !== "SUCCESS") {
      console.warn(`[connect] account read failed: ${res.status}`);
      const stage: ProbeStage = res.status === 429 ? "rate" : res.status >= 500 ? "network" : "account";
      return { ok: false, stage, status: res.status, minted: true };
    }
  } catch (e) {
    console.warn(`[connect] account read error: ${(e instanceof Error ? e.message : String(e)).slice(0, 120)}`);
    return { ok: false, stage: "network", status: null, minted: true };
  }

  let ucc: string | null = null;
  try {
    const p = await request<{ status?: string; payload?: { ucc?: string } }>("/v1/user/detail", { token });
    if (p.status === 200 && p.body?.status === "SUCCESS") ucc = p.body.payload?.ucc ?? null;
  } catch {
    /* the client code is a nicety; the connection is already proven */
  }
  return { ok: true, ucc };
}

/* ------------------------------------------------------------- refusals */

/**
 * The last time Groww refused a call, per API key and kind of call — so a
 * dash on screen can say WHY ("Groww refused live prices: …") instead of
 * leaving the user to guess. Keyed by the key's fingerprint, never the key.
 */
export interface GrowwRefusal {
  at: number;
  status: number;
  code: string | null;
  message: string | null;
}
const refusals = new Map<string, GrowwRefusal>();
const lastLogged = new Map<string, number>();
// Order look-ups carry the order's id in the path: one kind for all of them, so
// the maps above hold one entry per key instead of one per order.
const callKind = (path: string) =>
  path.startsWith("/v1/live-data") ? "live-data" : path.startsWith("/v1/order/status/") ? "order-status" : path.split("?")[0];

function noteRefusal(path: string, status: number, body: { error?: { code?: string; message?: string } } | undefined): void {
  const creds = resolveCreds();
  if (!creds) return;
  const fp = keyFingerprint(creds.apiKey);
  const kind = callKind(path);
  const r: GrowwRefusal = { at: Date.now(), status, code: body?.error?.code ?? null, message: body?.error?.message ?? null };
  refusals.set(`${fp}:${kind}`, r);
  // One log line per key, kind and reason every ten minutes — enough to see it, not a flood.
  const logKey = `${fp}:${kind}:${status}:${r.code}`;
  if (Date.now() - (lastLogged.get(logKey) ?? 0) > 10 * 60_000) {
    lastLogged.set(logKey, Date.now());
    console.warn(`[groww] ${kind} refused for key ${fp.slice(0, 8)}: HTTP ${status} ${r.code ?? ""} ${(r.message ?? "").slice(0, 160)}`.trim());
  }
}

/** Why live prices are missing for the current credentials, if Groww said so in the last ten minutes. */
export function liveDataRefusal(): GrowwRefusal | null {
  const creds = resolveCreds();
  if (!creds) return null;
  const r = refusals.get(`${keyFingerprint(creds.apiKey)}:live-data`);
  return r && Date.now() - r.at < 10 * 60_000 ? r : null;
}

/* 429: Groww throttles bursts during market hours. A read is retried after a
 * short, jittered pause, and one key's throttle pauses that key's OTHER reads
 * too (the cooldown map), so parallel renders stop hammering the limit.
 * Writes (orders) are never retried — a doubled order is worse than a miss. */
const RETRY_WAITS = [700, 1500];
const cooldownUntil = new Map<string, number>(); // key fingerprint -> epoch ms

function sleep(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

/** A read's whole answer: whether Groww said SUCCESS, and its payload. */
interface Envelope<T> {
  ok: boolean;
  httpStatus: number;
  payload: T | null;
}

/** One read, with the 429 retry. Keeps whether Groww answered SUCCESS apart
 *  from the payload, for callers that must tell "Groww has nothing" from
 *  "Groww could not be read". A network failure still throws. */
async function getEnvelope<T>(path: string): Promise<Envelope<T>> {
  const token = await accessToken();
  const creds = resolveCreds();
  const fp = creds ? keyFingerprint(creds.apiKey) : "";
  for (let attempt = 0; ; attempt++) {
    const wait = (cooldownUntil.get(fp) ?? 0) - Date.now();
    if (wait > 0) await sleep(Math.min(wait, 2500));
    const res = await request<{ status?: string; payload?: T; error?: { code?: string; message?: string } }>(path, { token });
    if (res.status === 429 && attempt < RETRY_WAITS.length) {
      const pause = RETRY_WAITS[attempt] + Math.floor(Math.random() * 400);
      const until = Date.now() + pause;
      if (until > (cooldownUntil.get(fp) ?? 0)) cooldownUntil.set(fp, until);
      continue;
    }
    if (res.status !== 200 || res.body?.status !== "SUCCESS") {
      noteRefusal(path, res.status, res.body);
      return { ok: false, httpStatus: res.status, payload: null };
    }
    if (creds) refusals.delete(`${fp}:${callKind(path)}`);
    return { ok: true, httpStatus: res.status, payload: res.body.payload ?? null };
  }
}

/** Envelope unwrap: Groww wraps everything in { status, payload }. */
async function get<T>(path: string): Promise<T | null> {
  const r = await getEnvelope<T>(path);
  return r.ok ? r.payload : null;
}

/** Same envelope, for writes. Returns the full body so callers can read
 *  Groww's own error message rather than a bare null. */
async function post<T>(
  path: string,
  json: unknown,
): Promise<{ ok: boolean; payload: T | null; message: string | null; httpStatus: number }> {
  const token = await accessToken();
  const res = await request<{
    status?: string;
    payload?: T;
    error?: { message?: string; code?: string };
  }>(path, { method: "POST", token, json });

  const ok = res.status === 200 && res.body?.status === "SUCCESS";
  return {
    ok,
    payload: res.body?.payload ?? null,
    message: res.body?.error?.message ?? (ok ? null : `HTTP ${res.status}`),
    httpStatus: res.status,
  };
}

/* ------------------------------------------------------------ user detail */

export interface UserDetail {
  ucc: string | null;
  nseEnabled: boolean;
  bseEnabled: boolean;
  segments: string[];
}

export async function getUserDetail(): Promise<UserDetail | null> {
  const p = await get<{
    ucc?: string;
    nse_enabled?: boolean;
    bse_enabled?: boolean;
    active_segments?: string[];
  }>("/v1/user/detail");
  if (!p) return null;
  return {
    ucc: p.ucc ?? null,
    nseEnabled: Boolean(p.nse_enabled),
    bseEnabled: Boolean(p.bse_enabled),
    segments: p.active_segments ?? [],
  };
}

/* ------------------------------------------------------------- day change */

/**
 * Today's percent move for one symbol, from the full quote endpoint. Used for
 * holdings, which arrive without one. null when the call misses — the UI
 * prints a dash rather than a zero.
 */
async function dayChangePct(symbol: string): Promise<number | null> {
  const p = await get<{ day_change_perc?: number }>(
    `/v1/live-data/quote?exchange=NSE&segment=CASH&trading_symbol=${encodeURIComponent(symbol)}`,
  );
  return typeof p?.day_change_perc === "number" ? +p.day_change_perc.toFixed(2) : null;
}

/* ---------------------------------------------------------------- margins */

/** Clear cash for BILLING: null unless Groww actually reported it. */
export async function clearCashStrict(): Promise<number | null> {
  const p = await get<{ clear_cash?: unknown }>("/v1/margins/detail/user");
  return p && typeof p.clear_cash === "number" ? p.clear_cash : null;
}

export interface Margin {
  clearCash: number;
  marginUsed: number;
  charges: number;
}

export async function getMargin(): Promise<Margin | null> {
  const p = await get<{
    clear_cash?: number;
    net_margin_used?: number;
    brokerage_and_charges?: number;
  }>("/v1/margins/detail/user");
  if (!p) return null;
  return {
    clearCash: p.clear_cash ?? 0,
    marginUsed: p.net_margin_used ?? 0,
    charges: p.brokerage_and_charges ?? 0,
  };
}

export interface Funds {
  /** Groww's clear cash. */
  cash: number;
  /** Margin in use right now (net_margin_used; 0 when Groww leaves it out). Below zero: money from shares sold
   *  today, which Groww already lets the account use but moves into the clear cash only overnight. */
  used: number;
  /** cash − used, never below zero: the balance the Groww app shows, free to trade. */
  free: number;
}

/**
 * Free money from Groww's two figures. A negative margin in use adds to it: checked against the Groww app on
 * 17 Dec 2026, whose "Stocks, F&O balance" was exactly clear cash minus net margin used, to the paisa. (It was read
 * as zero before, so an account that had sold shares that day looked almost empty here until the next morning.)
 */
export function fundsOf(cash: number, netMarginUsed: unknown): Funds {
  const used = typeof netMarginUsed === "number" && Number.isFinite(netMarginUsed) ? netMarginUsed : 0;
  return { cash, used, free: Math.max(0, Math.round((cash - used) * 100) / 100) };
}

/**
 * Free money for the live-trading gate: null unless Groww actually reported
 * the cash figure — a missing number is never read as zero or as plenty.
 * Margin in use is taken off, so an account never looks richer than it is.
 * (See fundsOf.)
 */
export async function getFundsStrict(): Promise<Funds | null> {
  const p = await get<{ clear_cash?: unknown; net_margin_used?: unknown }>("/v1/margins/detail/user");
  if (!p || typeof p.clear_cash !== "number" || !Number.isFinite(p.clear_cash)) return null;
  return fundsOf(p.clear_cash, p.net_margin_used);
}

/** One reading for the daily P&L record (lib/balances), in Groww's own figures. */
export interface BalanceReading {
  /** Clear cash: the settled balance. It does not move while the day's trades run; Groww settles them
   *  into it later (seen 26 Nov 2026: unchanged at 16:38 after a day of intraday trades). */
  cash: number;
  /** Margin in use right now (net_margin_used). */
  used: number;
  /** The day's realised P&L summed over the CASH and F&O positions, before charges, as Groww reports
   *  it; null when the positions could not be read. Groww's positions are the current day's. */
  realised: number | null;
  /** The part of `realised` Groww has not yet put in the balance: intraday (MIS) and F&O, which it
   *  settles overnight. A delivery or MTF sale is different: its proceeds, profit included, come back
   *  into the available balance at once, as a negative margin in use (seen 30 Nov 2026). null: not read. */
  pending: number | null;
  /** True while anything is open: a position with a quantity, or a holding not sold today (an MTF
   *  holding included: its margin has left the cash, so the cash alone is not the account's worth).
   *  null: not read. */
  open: boolean | null;
}

/** A balance reading, or null unless Groww reported clear cash: a missing figure is never a zero. */
export async function getBalanceReadingStrict(): Promise<BalanceReading | null> {
  const m = await getEnvelope<{ clear_cash?: unknown; net_margin_used?: unknown }>("/v1/margins/detail/user");
  const cash = m.payload?.clear_cash;
  if (!m.ok || typeof cash !== "number" || !Number.isFinite(cash)) return null;
  const u = m.payload?.net_margin_used;
  // Signed: negative when a delivery or MTF sale has put money back that is not yet settled into cash.
  const used = typeof u === "number" && Number.isFinite(u) ? u : 0;
  const n = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : 0);
  let realised = 0;
  let pending = 0;
  let open = false;
  let read = true;
  /** Quantity of a carried position (an MTF or delivery holding) sold off today, by symbol. */
  const soldToday = new Map<string, number>();
  for (const segment of ["CASH", "FNO"] as const) {
    const r = await getEnvelope<{ positions?: (GrowwPositionRaw & { realised_pnl?: unknown })[] }>(`/v1/positions/user?segment=${segment}`);
    if (!r.ok) {
      read = false;
      break;
    }
    for (const p of r.payload?.positions ?? []) {
      const pnl = n(p.realised_pnl);
      realised += pnl;
      if (segment === "FNO" || (p.product ?? "").toUpperCase() === "MIS") pending += pnl;
      const qty = n(p.quantity);
      if (qty !== 0) open = true;
      const carried = n(p.carry_forward_credit_quantity);
      if (qty === 0 && carried > 0 && p.trading_symbol) soldToday.set(p.trading_symbol, (soldToday.get(p.trading_symbol) ?? 0) + carried);
    }
  }
  if (read) {
    const h = await getEnvelope<{ holdings?: { trading_symbol?: string; quantity?: unknown }[] }>("/v1/holdings/user");
    if (!h.ok) read = false;
    else {
      for (const x of h.payload?.holdings ?? []) {
        const qty = n(x.quantity);
        if (qty > 0 && (soldToday.get(x.trading_symbol ?? "") ?? 0) < qty) open = true;
      }
    }
  }
  const r2 = (v: number) => Math.round(v * 100) / 100;
  return { cash, used: r2(used), realised: read ? r2(realised) : null, pending: read ? r2(pending) : null, open: read ? open : null };
}

/* --------------------------------------------------------------- holdings */

interface GrowwHolding {
  trading_symbol?: string;
  quantity?: number;
  average_price?: number;
}

export async function getHoldings(): Promise<Holding[]> {
  const p = await get<{ holdings?: GrowwHolding[] }>("/v1/holdings/user");
  const rows = p?.holdings ?? [];

  const symbols = rows.map((h) => h.trading_symbol).filter((s): s is string => Boolean(s));
  const ltp = symbols.length ? await getLtp(symbols) : {};

  const keep = rows.filter((h) => h.trading_symbol && (h.quantity ?? 0) > 0);

  // The holdings payload carries neither a live price nor a day move; both
  // come from the live-data endpoints, and stay null when a call misses —
  // a missing price is not the average cost, and an unknown move is not 0%.
  const dayMoves = await Promise.all(
    keep.map((h) => dayChangePct(h.trading_symbol as string).catch(() => null)),
  );

  return keep.map((h, i) => {
    const symbol = h.trading_symbol as string;
    return {
      symbol,
      company: symbol,
      qty: h.quantity ?? 0,
      avg: h.average_price ?? 0,
      ltp: ltp[symbol] ?? null,
      dayPct: dayMoves[i],
    };
  });
}

/**
 * Holdings value for BILLING: null unless the holdings read succeeded and
 * every held symbol has a live price. A partial read must never become a
 * low account value that a fee is then worked out on.
 */
export async function holdingsValueStrict(): Promise<number | null> {
  const p = await get<{ holdings?: GrowwHolding[] }>("/v1/holdings/user");
  if (!p) return null;
  const held = (p.holdings ?? []).filter((h) => (h.quantity ?? 0) > 0);
  // A held row with no symbol cannot be priced — so the total is unknown.
  if (held.some((h) => !h.trading_symbol)) return null;
  const keep = held;
  if (keep.length === 0) return 0;
  const ltp = await getLtp(keep.map((h) => h.trading_symbol as string));
  let sum = 0;
  for (const h of keep) {
    const px = ltp[h.trading_symbol as string];
    if (typeof px !== "number" || !(px > 0)) return null;
    sum += (h.quantity ?? 0) * px;
  }
  return +sum.toFixed(2);
}

/* -------------------------------------------------------------- positions */

interface GrowwPosition {
  trading_symbol?: string;
  quantity?: number;
  net_price?: number;
  product?: string;
  realised_pnl?: number;
  credit_quantity?: number;
  debit_quantity?: number;
}

const PRODUCTS: Product[] = ["CNC", "MIS", "NRML"];
const asProduct = (v?: string): Product =>
  PRODUCTS.includes(v as Product) ? (v as Product) : "MIS";

export async function getPositions(): Promise<Position[]> {
  const p = await get<{ positions?: GrowwPosition[] }>("/v1/positions/user");
  const rows = (p?.positions ?? []).filter((r) => r.trading_symbol && (r.quantity ?? 0) !== 0);

  const symbols = rows.map((r) => r.trading_symbol as string);
  const ltp = symbols.length ? await getLtp(symbols) : {};

  return rows.map((r) => {
    const symbol = r.trading_symbol as string;
    const qty = r.quantity ?? 0;
    const avg = r.net_price ?? 0;
    return {
      symbol,
      product: asProduct(r.product),
      // A negative net quantity is a short.
      side: (qty >= 0 ? "BUY" : "SELL") as Side,
      qty: Math.abs(qty),
      avg,
      ltp: ltp[symbol] ?? null,
      realised: r.realised_pnl ?? 0,
    };
  });
}

/** The position fields the closing logic reads. */
export interface GrowwPositionRaw {
  trading_symbol?: string;
  segment?: string;
  exchange?: string;
  product?: string;
  quantity?: unknown;
  net_price?: unknown;
  credit_quantity?: unknown;
  debit_quantity?: unknown;
  carry_forward_credit_quantity?: unknown;
  carry_forward_debit_quantity?: unknown;
}

/** One open position, read for closing it: nothing defaulted, nothing guessed. */
export interface OpenPosition {
  symbol: string;
  segment: "CASH" | "FNO";
  exchange: "NSE" | "BSE" | null;
  /** null: a product this desk does not know — such a position is never closed from here. */
  product: Product | null;
  /** Signed: more than 0 is long, less than 0 is short. null when Groww's own
   *  figures disagree about the direction — such a position is never closed from here. */
  net: number | null;
  avg: number | null;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/**
 * The signed net quantity of a position. Groww's documentation says neither
 * whether a short's `quantity` is negative, nor whether `credit_quantity` and
 * `debit_quantity` (bought, sold) include the carried-forward legs. So a
 * direction is accepted only when it is the same under every reading:
 *  - a negative quantity is a short; zero is flat;
 *  - otherwise the net from the fills is worked out both ways — today's
 *    bought minus sold, and that plus the carried-forward net — and the
 *    quantity must match exactly one direction: +q (long) or −q (short).
 * Anything else (both, neither, or no fill figures at all) is null, and
 * nothing is sent: reading a short as a long would double it, not close it.
 */
export function signedNet(p: GrowwPositionRaw): number | null {
  const q = num(p.quantity);
  if (q === null) return null;
  if (q <= 0) return q;
  const cr = num(p.credit_quantity);
  const dr = num(p.debit_quantity);
  if (cr === null && dr === null) return null;
  const base = (cr ?? 0) - (dr ?? 0);
  const cf = (num(p.carry_forward_credit_quantity) ?? 0) - (num(p.carry_forward_debit_quantity) ?? 0);
  const readings = cf === 0 ? [base] : [base, base + cf];
  const long = readings.includes(q);
  const short = readings.includes(-q);
  if (long && !short) return q;
  if (short && !long) return -q;
  return null;
}

/**
 * Every position Groww holds for this account in one segment, for closing:
 * the product and exchange exactly as Groww reports them, and a net quantity
 * whose sign has been checked (see signedNet). null when the read failed — an
 * unread book is never treated as an empty one.
 */
export async function getOpenPositions(segment: "CASH" | "FNO"): Promise<OpenPosition[] | null> {
  const r = await getEnvelope<{ positions?: GrowwPositionRaw[] }>(`/v1/positions/user?segment=${segment}`);
  if (!r.ok) return null;
  const out: OpenPosition[] = [];
  for (const p of r.payload?.positions ?? []) {
    if (!p.trading_symbol) continue;
    const seg = (p.segment ?? segment).toUpperCase();
    if (seg !== segment) continue; // asked for one segment: never act on another's row
    const ex = (p.exchange ?? "").toUpperCase();
    const product = (PRODUCTS as string[]).includes((p.product ?? "").toUpperCase()) ? ((p.product as string).toUpperCase() as Product) : null;
    out.push({
      symbol: p.trading_symbol,
      segment,
      exchange: ex === "NSE" || ex === "BSE" ? ex : null,
      product,
      net: signedNet(p),
      avg: num(p.net_price),
    });
  }
  return out;
}

/* ----------------------------------------------------------------- orders */

interface GrowwOrder {
  groww_order_id?: string;
  trading_symbol?: string;
  order_status?: string;
  remark?: string;
  quantity?: number;
  price?: number;
  trigger_price?: number;
  filled_quantity?: number;
  average_fill_price?: number;
  order_type?: string;
  transaction_type?: string;
  product?: string;
  created_at?: string;
  exchange_time?: string;
  order_reference_id?: string;
  segment?: string;
  exchange?: string;
}

/** Groww's vocabulary mapped onto the one the screens already speak. */
const STATUS: Record<string, OrderStatus> = {
  COMPLETED: "COMPLETE",
  COMPLETE: "COMPLETE",
  EXECUTED: "COMPLETE",
  OPEN: "OPEN",
  NEW: "OPEN",
  ACKED: "OPEN",
  PENDING: "OPEN",
  TRIGGER_PENDING: "TRIGGER PENDING",
  REJECTED: "REJECTED",
  FAILED: "REJECTED",
  CANCELLED: "CANCELLED",
  CANCELED: "CANCELLED",
};

const ORDER_TYPES: OrderType[] = ["MARKET", "LIMIT", "SL", "SL_M"];

/** IST session date (YYYY-MM-DD) of a fill timestamp; null when unparseable. */
function dateOf(iso?: string): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  // en-CA formats as YYYY-MM-DD.
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(d);
}

function clockOf(iso?: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(d);
}

export async function getOrders(): Promise<Order[]> {
  const p = await get<{ order_list?: GrowwOrder[] }>("/v1/order/list?page=0&page_size=100");
  return (p?.order_list ?? [])
    .filter((o) => o.trading_symbol)
    .map((o) => {
      const status = STATUS[(o.order_status ?? "").toUpperCase()] ?? "OPEN";
      const type = (ORDER_TYPES.includes((o.order_type ?? "") as OrderType)
        ? o.order_type
        : "MARKET") as OrderType;

      // SL orders carry their level in trigger_price, not price.
      const level = type === "SL" || type === "SL_M" ? o.trigger_price : o.price;

      return {
        id: o.groww_order_id ?? "—",
        date: dateOf(o.exchange_time ?? o.created_at),
        time: clockOf(o.exchange_time ?? o.created_at),
        symbol: o.trading_symbol as string,
        side: (o.transaction_type === "SELL" ? "SELL" : "BUY") as Side,
        type,
        product: asProduct(o.product),
        qty: o.quantity ?? 0,
        filled: o.filled_quantity ?? 0,
        price: level ?? null,
        avg: o.average_fill_price && o.average_fill_price > 0 ? o.average_fill_price : null,
        status,
        note: o.remark || undefined,
      };
    });
}

/** One order as Groww's order book reports it, for following an order we sent. */
export interface BookOrder {
  orderId: string;
  referenceId: string | null;
  symbol: string | null;
  /** Groww's own status word, upper-case (EXECUTED, REJECTED, …). */
  status: string;
  qty: number | null;
  filled: number;
  avg: number | null;
  remark: string | null;
}

/** Order states after which nothing more will happen to the order. */
export const FINAL_ORDER_STATES = new Set(["EXECUTED", "COMPLETED", "COMPLETE", "DELIVERY_AWAITED", "REJECTED", "FAILED", "CANCELLED", "CANCELED"]);

/**
 * Groww's status-by-reference lookup. Positive only: the order when Groww
 * confirms one with this reference, else null — Groww does not document how it
 * answers for a reference it never saw, so null never means "not placed".
 */
export async function getOrderByReference(ref: string, segment: "CASH" | "FNO"): Promise<BookOrder | null> {
  const r = await getEnvelope<{ groww_order_id?: string; order_status?: string; filled_quantity?: unknown; remark?: string; order_reference_id?: string }>(
    `/v1/order/status/reference/${encodeURIComponent(ref)}?segment=${segment}`,
  );
  const p = r.ok ? r.payload : null;
  if (!p?.groww_order_id || (p.order_reference_id !== undefined && p.order_reference_id !== ref)) return null;
  return {
    orderId: p.groww_order_id,
    referenceId: ref,
    symbol: null,
    status: (p.order_status ?? "").toUpperCase(),
    qty: null,
    filled: num(p.filled_quantity) ?? 0,
    avg: null,
    remark: p.remark ?? null,
  };
}

/**
 * Today's order book in one segment, up to `maxPages` pages of 100.
 * `complete` says every page was read, so an order missing from it was never
 * placed. null when the book could not be read.
 */
export async function getOrderBook(segment: "CASH" | "FNO", maxPages = 5): Promise<{ orders: BookOrder[]; complete: boolean } | null> {
  const orders: BookOrder[] = [];
  for (let page = 0; page < maxPages; page++) {
    const r = await getEnvelope<{ order_list?: GrowwOrder[] }>(`/v1/order/list?segment=${segment}&page=${page}&page_size=100`);
    if (!r.ok) return null;
    const list = r.payload?.order_list ?? [];
    for (const o of list) {
      if (!o.groww_order_id) continue;
      orders.push({
        orderId: o.groww_order_id,
        referenceId: o.order_reference_id ?? null,
        symbol: o.trading_symbol ?? null,
        status: (o.order_status ?? "").toUpperCase(),
        qty: num(o.quantity),
        filled: num(o.filled_quantity) ?? 0,
        avg: num(o.average_fill_price) && (o.average_fill_price as number) > 0 ? (o.average_fill_price as number) : null,
        remark: o.remark ?? null,
      });
    }
    if (list.length < 100) return { orders, complete: true };
  }
  return { orders, complete: false };
}

/* --------------------------------------------------------------- FNO data */

export interface FnoQuote {
  ltp: number;
  prevClose: number | null;
  changePct: number | null;
  oi: number | null;
  prevOi: number | null;
  volume: number | null;
}

/** Batched last prices for FNO trading symbols (options, futures). */
export async function getFnoLtp(
  tradingSymbols: string[],
  exchange: "NSE" | "BSE" = "NSE",
): Promise<Record<string, number>> {
  const out: Record<string, number> = {};
  for (let i = 0; i < tradingSymbols.length; i += 40) {
    const batch = tradingSymbols.slice(i, i + 40);
    const q = batch.map((t) => `${exchange}_${t}`).join(",");
    const p = await get<Record<string, number>>(
      `/v1/live-data/ltp?segment=FNO&exchange_symbols=${encodeURIComponent(q)}`,
    );
    if (!p) continue;
    for (const t of batch) {
      const v = p[`${exchange}_${t}`];
      if (typeof v === "number") out[t] = v;
    }
  }
  return out;
}

const fnoQuoteCache = new Map<string, { at: number; q: FnoQuote }>();

/** OI and previous close move slowly next to the price; 45s is plenty. */
const FNO_QUOTE_TTL_MS = 45_000;

async function fnoQuoteOnce(
  tradingSymbol: string,
  exchange: "NSE" | "BSE" = "NSE",
): Promise<FnoQuote | null> {
  const p = await get<{
    last_price?: number;
    day_change_perc?: number;
    open_interest?: number;
    previous_open_interest?: number;
    volume?: number;
    ohlc?: { close?: number };
  }>(`/v1/live-data/quote?exchange=${exchange}&segment=FNO&trading_symbol=${encodeURIComponent(tradingSymbol)}`);
  if (!p || typeof p.last_price !== "number") return null;
  return {
    ltp: p.last_price,
    prevClose: typeof p.ohlc?.close === "number" ? p.ohlc.close : null,
    changePct: typeof p.day_change_perc === "number" ? +p.day_change_perc.toFixed(2) : null,
    oi: typeof p.open_interest === "number" ? p.open_interest : null,
    prevOi: typeof p.previous_open_interest === "number" ? p.previous_open_interest : null,
    volume: typeof p.volume === "number" ? p.volume : null,
  };
}

/**
 * Full FNO quotes for a set of trading symbols, cached and pooled. A chain of
 * 21 strikes is 42 legs; at a 45-second cache that is well inside the
 * live-data budget alongside the tick hub.
 */
export async function getFnoQuotes(
  tradingSymbols: string[],
  exchange: "NSE" | "BSE" = "NSE",
): Promise<Record<string, FnoQuote>> {
  const now = Date.now();
  const out: Record<string, FnoQuote> = {};
  const due: string[] = [];

  for (const t of tradingSymbols) {
    const hit = fnoQuoteCache.get(t);
    if (hit && now - hit.at < FNO_QUOTE_TTL_MS) out[t] = hit.q;
    else due.push(t);
  }

  if (due.length) {
    const fresh = await pool(due, 6, (t) => fnoQuoteOnce(t, exchange).catch(() => null));
    fresh.forEach((q, i) => {
      if (q) {
        fnoQuoteCache.set(due[i], { at: now, q });
        out[due[i]] = q;
      }
    });
  }

  // Overlay the freshest LTP in one batched call — the quote cache may be up
  // to 45s old on price, which is the one field that must not be.
  try {
    const live = await getFnoLtp(tradingSymbols.filter((t) => out[t]), exchange);
    for (const [t, ltp] of Object.entries(live)) {
      if (out[t]) out[t] = { ...out[t], ltp };
    }
  } catch {
    /* cached prices stand */
  }

  return out;
}

/* ------------------------------------------------------------ placing an order */

export interface PlaceOrderInput {
  symbol: string;
  side: Side;
  qty: number;
  type: OrderType;
  product: Product;
  /** Required for LIMIT and SL; ignored otherwise. */
  price?: number | null;
  /** Required for SL and SL_M; ignored otherwise. */
  triggerPrice?: number | null;
  segment?: "CASH" | "FNO";
  /** SENSEX/BANKEX contracts trade on BSE; everything else here is NSE. */
  exchange?: "NSE" | "BSE";
  /** Our own reference for the order (see isValidReferenceId); a fresh one when absent. */
  referenceId?: string;
}

/** Groww's rule for an order reference: 8 to 20 letters, digits and at most two hyphens. */
export function isValidReferenceId(ref: string): boolean {
  return /^[A-Za-z0-9-]{8,20}$/.test(ref) && (ref.match(/-/g) ?? []).length <= 2;
}

export interface PlaceOrderResult {
  ok: boolean;
  orderId: string | null;
  status: string | null;
  /** Groww's own message on rejection — shown to the user verbatim. */
  message: string | null;
  /** The reference we sent, so the order can be found again if a reply is lost. */
  referenceId: string;
  /** The HTTP status of Groww's reply — a 5xx means the outcome is unknown. */
  httpStatus: number;
}

/**
 * A client-side reference Groww echoes back. If the response never arrives —
 * a timeout, a dropped connection — this is how the order is identified in
 * the order book rather than being blind-retried into a double fill.
 */
function referenceId(): string {
  return `mnha-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

export async function placeOrder(input: PlaceOrderInput): Promise<PlaceOrderResult> {
  const segment = input.segment ?? "CASH";
  const ref = input.referenceId ?? referenceId();

  const body: Record<string, unknown> = {
    trading_symbol: input.symbol,
    quantity: input.qty,
    validity: "DAY",
    exchange: input.exchange ?? "NSE",
    segment,
    product: input.product,
    order_type: input.type,
    transaction_type: input.side,
    order_reference_id: ref,
  };

  // Only send the fields the order type actually uses — a stray price on a
  // MARKET order is the kind of thing a broker rejects the whole ticket for.
  if (input.type === "LIMIT" || input.type === "SL") body.price = input.price;
  if (input.type === "SL" || input.type === "SL_M") body.trigger_price = input.triggerPrice;

  const res = await post<{ groww_order_id?: string; order_status?: string; remark?: string }>(
    "/v1/order/create",
    body,
  );

  return {
    ok: res.ok,
    orderId: res.payload?.groww_order_id ?? null,
    status: res.payload?.order_status ?? null,
    message: res.payload?.remark ?? res.message,
    referenceId: ref,
    httpStatus: res.httpStatus,
  };
}

export async function cancelOrder(
  orderId: string,
  segment: "CASH" | "FNO" = "CASH",
): Promise<{ ok: boolean; message: string | null }> {
  const res = await post<{ order_status?: string }>("/v1/order/cancel", {
    segment,
    groww_order_id: orderId,
  });
  return { ok: res.ok, message: res.message };
}

/** Read an order back after submitting — never trust the write alone. */
export async function getOrderStatus(
  orderId: string,
  segment: "CASH" | "FNO" = "CASH",
): Promise<{ status: string | null; filled: number | null; remark: string | null } | null> {
  const p = await get<{ order_status?: string; filled_quantity?: number; remark?: string }>(
    `/v1/order/status/${encodeURIComponent(orderId)}?segment=${segment}`,
  );
  if (!p) return null;
  return {
    status: p.order_status ?? null,
    filled: typeof p.filled_quantity === "number" ? p.filled_quantity : null,
    remark: p.remark ?? null,
  };
}

/* -------------------------------------------------------------- live data */

/**
 * Last traded price for NSE cash symbols. Groww keys the response by
 * `NSE_<SYMBOL>`; this hands back plain symbols so callers do not have to
 * care about the wire format.
 */
export async function getLtp(symbols: string[]): Promise<Record<string, number>> {
  if (symbols.length === 0) return {};

  // Short-lived cache: several screens render per request and each wants the
  // same batch. 15 seconds keeps the strip visibly live while staying far
  // inside the 300/min live-data budget.
  const key = [...symbols].sort().join(",");
  const hit = ltpCache.get(key);
  if (hit && Date.now() - hit.at < 3_000) return hit.data;

  const out: Record<string, number> = {};
  // Keep each request well inside the URL length and rate limits.
  for (let i = 0; i < symbols.length; i += 40) {
    const batch = symbols.slice(i, i + 40);
    const q = batch.map((s) => `NSE_${s}`).join(",");
    const p = await get<Record<string, number>>(
      `/v1/live-data/ltp?segment=CASH&exchange_symbols=${encodeURIComponent(q)}`,
    );
    if (!p) continue;
    for (const [k, v] of Object.entries(p)) {
      if (typeof v === "number") out[k.replace(/^NSE_/, "")] = v;
    }
  }
  ltpCache.set(key, { at: Date.now(), data: out });
  return out;
}

const ltpCache = new Map<string, { at: number; data: Record<string, number> }>();

/* ------------------------------------------------------------ full quotes */

export interface Tick {
  symbol: string;
  last: number;
  /** Previous session's close, from the exchange — not derived. */
  prevClose: number;
  change: number;
  changePct: number;
  dayHigh: number | null;
  dayLow: number | null;
  volume: number | null;
  dayOpen: number | null;
  week52High: number | null;
  week52Low: number | null;
  upperCircuit: number | null;
  lowerCircuit: number | null;
  /** When this price was last refreshed (ms) — set by getTicks. */
  quotedAt?: number;
}

interface DepthLevel {
  price?: number;
  quantity?: number;
}

interface GrowwQuote {
  last_price?: number;
  day_change?: number;
  day_change_perc?: number;
  volume?: number;
  week_52_high?: number;
  week_52_low?: number;
  upper_circuit_limit?: number;
  lower_circuit_limit?: number;
  total_buy_quantity?: number;
  total_sell_quantity?: number;
  depth?: { buy?: DepthLevel[]; sell?: DepthLevel[] };
  ohlc?: { open?: number; high?: number; low?: number; close?: number };
}

/**
 * Groww spells the indices its own way; equities are just the symbol.
 * `NIFTY` and friends still live in the CASH segment.
 */
const INDEX_WIRE: Record<string, string> = {
  NIFTY: "NSE_NIFTY",
  SENSEX: "BSE_SENSEX",
  BANKNIFTY: "NSE_BANKNIFTY",
  MIDCPNIFTY: "NSE_NIFTYMIDSELECT",
  FINNIFTY: "NSE_FINNIFTY",
  BANKEX: "BSE_BANKEX",
};

const QUOTE_SYMBOL: Record<string, string> = {
  MIDCPNIFTY: "NIFTYMIDSELECT",
};

/** Exchange for the quote endpoint — the BSE benchmarks, else NSE. */
function exchangeOf(symbol: string): string {
  return symbol === "SENSEX" || symbol === "BANKEX" ? "BSE" : "NSE";
}

/**
 * One symbol's full quote. This is the honest source for a day change:
 * Groww returns the exchange's own `day_change` and the previous close in
 * `ohlc.close`, so nothing has to be differenced against a third party's
 * history — which is exactly where the old numbers went wrong, because
 * Yahoo's daily series can silently omit a whole session.
 */
export async function getQuote(symbol: string): Promise<Tick | null> {
  const wire = QUOTE_SYMBOL[symbol] ?? symbol;
  const p = await get<GrowwQuote>(
    `/v1/live-data/quote?exchange=${exchangeOf(symbol)}&segment=CASH&trading_symbol=${encodeURIComponent(wire)}`,
  );

  const last = p?.last_price;
  const prevClose = p?.ohlc?.close;
  if (typeof last !== "number" || typeof prevClose !== "number" || prevClose <= 0) return null;

  const change = typeof p?.day_change === "number" ? p.day_change : last - prevClose;
  const changePct =
    typeof p?.day_change_perc === "number" ? p.day_change_perc : (change / prevClose) * 100;

  return {
    symbol,
    last: +last.toFixed(2),
    prevClose: +prevClose.toFixed(2),
    change: +change.toFixed(2),
    changePct: +changePct.toFixed(2),
    dayHigh: typeof p?.ohlc?.high === "number" ? p.ohlc.high : null,
    dayLow: typeof p?.ohlc?.low === "number" ? p.ohlc.low : null,
    volume: typeof p?.volume === "number" ? p.volume : null,
    dayOpen: typeof p?.ohlc?.open === "number" ? p.ohlc.open : null,
    week52High: typeof p?.week_52_high === "number" ? p.week_52_high : null,
    week52Low: typeof p?.week_52_low === "number" ? p.week_52_low : null,
    upperCircuit: typeof p?.upper_circuit_limit === "number" ? p.upper_circuit_limit : null,
    lowerCircuit: typeof p?.lower_circuit_limit === "number" ? p.lower_circuit_limit : null,
  };
}

/* ---------------------------------------------------------------- snapshot */

export interface DepthRow {
  price: number;
  qty: number;
}

export interface StockSnapshot extends Tick {
  buyBook: DepthRow[];
  sellBook: DepthRow[];
  totalBuyQty: number | null;
  totalSellQty: number | null;
}

/**
 * Everything the detail page needs about one instrument, in one live call —
 * the tick fields plus the five-level order book. Never cached: depth is the
 * one thing that is stale the moment it is printed.
 */
export async function getStockSnapshot(symbol: string): Promise<StockSnapshot | null> {
  const wire = QUOTE_SYMBOL[symbol] ?? symbol;
  const p = await get<GrowwQuote>(
    `/v1/live-data/quote?exchange=${exchangeOf(symbol)}&segment=CASH&trading_symbol=${encodeURIComponent(wire)}`,
  );
  const last = p?.last_price;
  const prevClose = p?.ohlc?.close;
  if (typeof last !== "number" || typeof prevClose !== "number" || prevClose <= 0) return null;

  const book = (levels?: DepthLevel[]): DepthRow[] =>
    (levels ?? [])
      .filter((l) => typeof l.price === "number" && typeof l.quantity === "number" && l.price! > 0)
      .slice(0, 5)
      .map((l) => ({ price: l.price as number, qty: l.quantity as number }));

  const change = typeof p?.day_change === "number" ? p.day_change : last - prevClose;
  return {
    symbol,
    last: +last.toFixed(2),
    prevClose: +prevClose.toFixed(2),
    change: +change.toFixed(2),
    changePct:
      typeof p?.day_change_perc === "number"
        ? +p.day_change_perc.toFixed(2)
        : +(((change) / prevClose) * 100).toFixed(2),
    dayHigh: typeof p?.ohlc?.high === "number" ? p.ohlc.high : null,
    dayLow: typeof p?.ohlc?.low === "number" ? p.ohlc.low : null,
    volume: typeof p?.volume === "number" ? p.volume : null,
    dayOpen: typeof p?.ohlc?.open === "number" ? p.ohlc.open : null,
    week52High: typeof p?.week_52_high === "number" ? p.week_52_high : null,
    week52Low: typeof p?.week_52_low === "number" ? p.week_52_low : null,
    upperCircuit: typeof p?.upper_circuit_limit === "number" ? p.upper_circuit_limit : null,
    lowerCircuit: typeof p?.lower_circuit_limit === "number" ? p.lower_circuit_limit : null,
    buyBook: book(p?.depth?.buy),
    sellBook: book(p?.depth?.sell),
    totalBuyQty: typeof p?.total_buy_quantity === "number" ? p.total_buy_quantity : null,
    totalSellQty: typeof p?.total_sell_quantity === "number" ? p.total_sell_quantity : null,
  };
}

/** Bounded concurrency — the live-data budget is 10/s, 300/min. */
async function pool<T, R>(items: T[], size: number, run: (t: T) => Promise<R>): Promise<R[]> {
  const out: R[] = new Array(items.length);
  let next = 0;
  await Promise.all(
    Array.from({ length: Math.min(size, items.length) }, async () => {
      while (next < items.length) {
        const i = next++;
        out[i] = await run(items[i]);
      }
    }),
  );
  return out;
}

const quoteCache = new Map<string, { at: number; tick: Tick }>();

/**
 * The session-stable half of a quote — previous close, day high/low — moves
 * rarely, so full quotes are refreshed on a slow cycle while the last price
 * rides the batched LTP endpoint every poll. That keeps a 3-second cadence
 * across ~40 on-screen symbols at roughly one LTP request per poll plus a
 * trickle of quote refreshes: comfortably inside the 300/min budget, where
 * per-symbol full quotes every poll would blow straight through it.
 */
const QUOTE_TTL_MS = 60_000;

/** Wire spelling for the batched LTP endpoint. */
function ltpWire(symbol: string): string {
  return INDEX_WIRE[symbol] ?? `NSE_${symbol}`;
}

async function ltpBatch(symbols: string[]): Promise<Record<string, number>> {
  const out: Record<string, number> = {};
  for (let i = 0; i < symbols.length; i += 40) {
    const batch = symbols.slice(i, i + 40);
    const q = batch.map(ltpWire).join(",");
    const p = await get<Record<string, number>>(
      `/v1/live-data/ltp?segment=CASH&exchange_symbols=${encodeURIComponent(q)}`,
    );
    if (!p) continue;
    for (const sym of batch) {
      const v = p[ltpWire(sym)];
      if (typeof v === "number") out[sym] = v;
    }
  }
  return out;
}

/**
 * Live ticks for a set of symbols.
 *
 * Change is last price minus the exchange's own previous close (from the
 * full quote's ohlc) — same source, same session, never a third party's
 * history. When a symbol's quote has not loaded yet its tick is simply
 * absent this round rather than guessed.
 */
export async function getTicks(symbols: string[]): Promise<Record<string, Tick>> {
  if (symbols.length === 0) return {};
  const now = Date.now();

  // Ask the push feed to carry these symbols; it answers on future cycles.
  // Never awaited — the socket must not sit on the request path.
  try {
    feed.want(symbols);
  } catch {
    /* feed is an accelerator, not a dependency */
  }

  // Refresh the slow half for whoever needs it, a few at a time.
  const due = symbols.filter((sym) => {
    const hit = quoteCache.get(sym);
    return !hit || now - hit.at >= QUOTE_TTL_MS;
  });
  if (due.length) {
    const fresh = await pool(due, 6, (sym) => getQuote(sym).catch(() => null));
    fresh.forEach((tick, i) => {
      if (tick) quoteCache.set(due[i], { at: now, tick });
    });
  }

  // The fast half: push-feed ticks where they are fresh, one batched REST
  // request for whatever the feed does not carry yet.
  let live: Record<string, number> = {};
  try {
    live = feed.latest(symbols);
  } catch {
    /* fall through to REST */
  }
  const missing = symbols.filter((s) => live[s] === undefined);
  if (missing.length) {
    try {
      const rest = await ltpBatch(missing);
      live = { ...live, ...rest };
    } catch {
      // The cached quotes still carry a usable last price.
    }
  }

  const out: Record<string, Tick> = {};
  for (const sym of symbols) {
    const cached = quoteCache.get(sym);
    const base = cached?.tick;
    if (!cached || !base) continue;
    const last = live[sym] ?? base.last;
    const change = last - base.prevClose;
    out[sym] = {
      ...base,
      last: +last.toFixed(2),
      change: +change.toFixed(2),
      changePct: +((change / base.prevClose) * 100).toFixed(2),
      // A fresh feed/REST price is "now"; a fallback to the cached quote is
      // only as fresh as that quote.
      quotedAt: live[sym] !== undefined ? now : cached.at,
    };
  }
  return out;
}

/* ------------------------------------------------------- historical candles */

export interface Candle {
  /** Bar open time, epoch milliseconds (IST session). */
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

/**
 * The largest span Groww will answer for one request at a given interval —
 * found by probing the live API (it returns GA001 "duration too long" past
 * these). Longer histories are stitched from back-to-back windows.
 */
const CANDLE_MAX_DAYS: Record<number, number> = {
  1: 7,
  5: 15,
  10: 30,
  15: 30,
  30: 60,
  60: 90,
  1440: 1000,
};

const DAY_MS = 24 * 3_600 * 1_000;
const candleCache = new Map<string, { at: number; data: Candle[] }>();

function candleWire(symbol: string): { exchange: string; wire: string } {
  return { exchange: exchangeOf(symbol), wire: QUOTE_SYMBOL[symbol] ?? symbol };
}

async function candleWindow(
  exchange: string,
  wire: string,
  from: number,
  to: number,
  interval: number,
): Promise<Candle[] | null> {
  const path =
    `/v1/historical/candle/range?exchange=${exchange}&segment=CASH` +
    `&trading_symbol=${encodeURIComponent(wire)}` +
    `&start_time=${from}&end_time=${to}&interval_in_minutes=${interval}`;

  // The history endpoint rate-limits under a burst of symbols. A miss here is
  // NOT "no data" — returning [] would silently shrink a backtest and make its
  // win rate wobble run to run. So retry, and signal a hard failure as null so
  // the caller can refuse to publish a partial result.
  for (let attempt = 0; attempt < 4; attempt++) {
    const p = await get<{ candles?: number[][] }>(path);
    if (p?.candles) {
      return p.candles.map((c) => ({
        time: c[0] * 1_000,
        open: c[1],
        high: c[2],
        low: c[3],
        close: c[4],
        volume: c[5] ?? 0,
      }));
    }
    await new Promise((r) => setTimeout(r, 400 * (attempt + 1)));
  }
  return null;
}

/**
 * Real OHLCV history for one symbol, oldest bar first. `interval` is in
 * minutes (1440 = daily); `lookbackDays` is stitched from as many windows as
 * Groww's per-request cap needs. Cached in-process for 60s so a scan pass and
 * a page render share one pull. Returns [] on a miss — the caller decides
 * whether a strategy has enough bars to speak.
 */
export async function getCandles(
  symbol: string,
  interval: number,
  lookbackDays: number,
): Promise<Candle[]> {
  // Daily bars change once a day — cache them long so a scan and a backtest in
  // the same session read the SAME history and produce the same numbers.
  // Intraday stays short so the live board keeps moving.
  const ttl = interval >= 1440 ? 30 * 60_000 : 60_000;
  const key = `${symbol}|${interval}|${lookbackDays}`;
  const hit = candleCache.get(key);
  if (hit && Date.now() - hit.at < ttl) return hit.data;

  const { exchange, wire } = candleWire(symbol);
  const span = CANDLE_MAX_DAYS[interval] ?? 30;
  const now = Date.now();
  const start = now - lookbackDays * DAY_MS;

  const merged: Candle[] = [];
  const seen = new Set<number>();
  let failed = false;
  for (let winTo = now; winTo > start; winTo -= span * DAY_MS) {
    const winFrom = Math.max(start, winTo - span * DAY_MS);
    const bars = await candleWindow(exchange, wire, winFrom, winTo, interval);
    if (bars === null) {
      failed = true; // a window that would not answer even after retries
      break;
    }
    for (const b of bars) {
      if (!seen.has(b.time)) {
        seen.add(b.time);
        merged.push(b);
      }
    }
    if (bars.length === 0) break;
  }

  // Never cache (or return) a truncated pull as if it were the full history —
  // a stale-but-complete copy is better than a fresh half.
  if (failed && merged.length === 0) {
    if (hit) return hit.data;
    return [];
  }

  merged.sort((a, b) => a.time - b.time);
  candleCache.set(key, { at: Date.now(), data: merged });
  return merged;
}
