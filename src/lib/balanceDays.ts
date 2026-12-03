import type { BalanceReading } from "./api/groww";
import { isTradingDate } from "./market";

/**
 * The pure half of lib/balances: IST time and the working-out of each account's profit. It touches no
 * file and no network, so it can be tested on its own (scripts/test-balances.cjs).
 *
 * The owner's rule (30 Nov 2026): our share is 40% of whatever the account has above its base capital.
 * So what matters is the account's worth over time.
 *
 *  - Worth = clear cash − margin in use + the day's intraday P&L Groww has not settled yet; see worth().
 *    It can be read only while nothing is open, and not while Groww is settling (23:50–02:45 IST).
 *    An open position, or an MTF holding, has taken money out of the cash without losing it.
 *  - Profit over a stretch = worth at its end − worth at its start − money paid in + the money taken out of
 *    profit already shared. Money taken out comes first out of that profit, so taking it out is not a
 *    loss; only what goes below it, into the base capital, is made good before anything is shared again
 *    (the owner's rules, 1 and 3 Dec 2026). Groww's API does not report deposits and withdrawals, so the
 *    owner records them (MoneyMove).
 *  - A stretch is normally one trading day: from the last worth read before its session to the last
 *    one read before the next session. While something stays open across a day boundary, the days run
 *    together until it is closed ("27–30 Nov").
 */

export type ReadingWhy = "watch" | "linked" | "seed";

export interface BalanceRow extends BalanceReading {
  userId: string;
  at: number;
  why: ReadingWhy;
  /** Only on a "seed" or backfilled row: where its figures come from. */
  note?: string;
}

/** Money the owner says went into the account or out of it, which is not profit or loss. */
export interface MoneyMove {
  id: string;
  userId: string;
  /** IST date `YYYY-MM-DD`; counted at 12:00 IST that day. */
  date: string;
  /** Rupees, more than 0. */
  amount: number;
  /** "in": a deposit. "out": a withdrawal, or money taken out for any other reason. */
  kind: "in" | "out";
  note: string;
  addedAt: number;
}

const MINUTE = 60_000;
const DAY = 86_400_000;
const IST_OFFSET = 330 * MINUTE;
const round2 = (n: number) => Math.round(n * 100) / 100;

/* ------------------------------------------------------------------ IST time */

/** IST calendar date `YYYY-MM-DD` of an instant. */
export function istDate(at: number): string {
  return new Date(at + IST_OFFSET).toISOString().slice(0, 10);
}
/** IST minute of the day of an instant. */
export function istMinute(at: number): number {
  return Math.floor(((at + IST_OFFSET) % DAY) / MINUTE);
}
const at = (date: string, hhmm: string) => Date.parse(`${date}T${hhmm}:00+05:30`);
const sessionOpen = (date: string) => at(date, "09:15");
const sessionClose = (date: string) => at(date, "15:30");
/** The instant a money move counts at. */
export const moveAt = (m: MoneyMove) => at(m.date, "12:00");

/** Which part of an IST day an instant falls in: before the open, the session, after the close. */
export function windowOf(t: number): string {
  const m = istMinute(t);
  return `${istDate(t)}:${m < 9 * 60 + 15 ? "am" : m < 15 * 60 + 30 ? "mkt" : "pm"}`;
}

/** Groww settles a day into the balance after midnight (seen 27–30 Nov 2026: 00:00–01:30 IST). Its
 *  positions still show the day until about 02:45. A reading in between is part-settled. */
const settling = (m: number) => m >= 23 * 60 + 50 || m < 2 * 60 + 45;

/** True for a reading taken on a trading day after its session opened and before Groww settles it:
 *  its intraday P&L is not in the cash yet. */
function unsettled(r: BalanceRow): boolean {
  const m = istMinute(r.at);
  return isTradingDate(istDate(r.at)) && m >= 9 * 60 + 15 && !settling(m);
}

/**
 * The account's worth at this reading, or null when it cannot be read from it: something open (or not
 * known to be closed), Groww mid-settlement, or a figure missing.
 */
export function worth(r: BalanceRow): number | null {
  if (r.open !== false) return null;
  if (settling(istMinute(r.at))) return null;
  if (unsettled(r)) {
    if (r.pending === null || r.pending === undefined) return null;
    return round2(r.cash - r.used + r.pending);
  }
  return round2(r.cash - r.used);
}

/* --------------------------------------------------------------- the stretches */

export interface Point {
  at: number;
  worth: number;
  /** Read after Groww settled (or on a day with no session): final. Otherwise it can still move a little. */
  settled: boolean;
}

export interface Stretch {
  /** First and last trading date it covers (IST). */
  from: string;
  to: string;
  start: Point;
  /** null: something has stayed open since, so there is no worth to end on yet. */
  end: Point | null;
  paidIn: number;
  takenOut: number;
  /** The part of `takenOut` that went below the profit already shared, into the base capital: it is made
   *  good before anything is shared again. The rest came out of profit already shared. */
  capitalOut: number;
  /** end − start − paid in + the money taken out of profit already shared; null while open. Money taken
   *  out of the base capital is not added back, so it is made good first (the owner's rules, 1 and 3 Dec
   *  2026). */
  profit: number | null;
}

export interface AccountRecord {
  /** The first worth read: the base capital. */
  base: Point | null;
  /** Oldest first. */
  stretches: Stretch[];
  /** The latest worth read. */
  latest: Point | null;
  /** Money moves between the base and the latest worth. */
  paidIn: number;
  takenOut: number;
  /** latest − base − paid in: what the account really has above its base capital (money taken out is not
   *  added back). */
  profit: number | null;
  /** True when something is open right now (the latest reading), so `latest` is from before it. */
  openNow: boolean;
}

function tradingDates(from: string, to: string): string[] {
  const out: string[] = [];
  for (let t = Date.parse(`${from}T12:00:00Z`); ; t += DAY) {
    const d = new Date(t).toISOString().slice(0, 10);
    if (d > to) break;
    if (isTradingDate(d)) out.push(d);
  }
  return out;
}

function sumMoves(moves: MoneyMove[], after: number, upTo: number): { paidIn: number; takenOut: number } {
  let paidIn = 0;
  let takenOut = 0;
  for (const m of moves) {
    const t = moveAt(m);
    if (t <= after || t > upTo) continue;
    if (m.kind === "in") paidIn += m.amount;
    else takenOut += m.amount;
  }
  return { paidIn: round2(paidIn), takenOut: round2(takenOut) };
}

/** One account's record: its base capital, its profit stretch by stretch, and its profit above the base. */
export function accountRecord(rows: BalanceRow[], moves: MoneyMove[], now = Date.now()): AccountRecord {
  const sorted = [...rows].sort((a, b) => a.at - b.at);
  const points: Point[] = [];
  for (const r of sorted) {
    if (r.at > now) continue;
    const w = worth(r);
    if (w !== null) points.push({ at: r.at, worth: w, settled: !unsettled(r) });
  }
  const lastRow = sorted.filter((r) => r.at <= now).at(-1) ?? null;
  const openNow = lastRow ? lastRow.open !== false : false;
  if (!points.length) return { base: null, stretches: [], latest: null, paidIn: 0, takenOut: 0, profit: null, openNow };

  const base = points[0];
  const latest = points[points.length - 1];
  const dates = tradingDates(istDate(base.at), istDate(now)).filter((d) => sessionOpen(d) > base.at && sessionOpen(d) <= now);
  const stretches: Stretch[] = [];
  /** The last settled worth between the previous session's close and this session's open. */
  const boundary = (i: number): Point | null => {
    const after = sessionClose(dates[i - 1]);
    const before = sessionOpen(dates[i]);
    let found: Point | null = null;
    for (const p of points) if (p.settled && p.at > after && p.at < before) found = p;
    return found;
  };
  if (dates.length) {
    let from = dates[0];
    let start = base;
    for (let i = 1; i < dates.length; i++) {
      const b = boundary(i);
      if (!b) continue; // still open across this boundary: the days run together
      const mv = sumMoves(moves, start.at, b.at);
      stretches.push({ from, to: dates[i - 1], start, end: b, ...mv, capitalOut: 0, profit: round2(b.worth - start.worth - mv.paidIn) });
      from = dates[i];
      start = b;
    }
    // The stretch still running: it ends on the latest worth read after its start, if any.
    const tail = latest.at > start.at ? latest : null;
    const mv = sumMoves(moves, start.at, tail ? tail.at : now);
    stretches.push({
      from,
      to: dates[dates.length - 1],
      start,
      end: tail,
      ...mv,
      capitalOut: 0,
      profit: tail ? round2(tail.worth - start.worth - mv.paidIn) : null,
    });
  }
  addBackSharedProfit(stretches);
  const mv = sumMoves(moves, base.at, latest.at);
  return { base, stretches, latest, ...mv, profit: round2(latest.worth - base.worth - mv.paidIn), openNow };
}

/**
 * Money taken out comes first out of profit already shared (the owner's rule, 3 Dec 2026: on 2 Dec a
 * member took out the profit above ₹5,00,000, and that is not a loss). So each stretch's profit gets back
 * the part of its withdrawals that came out of that profit; only what went below it, into the base capital,
 * stays a fall to make good (`capitalOut`). It follows the account's real worth above its base (less money
 * paid in) and the most of it shared so far: the high-water mark of stretchDues, lowered by what is taken
 * out of it. A withdrawal counts at the start of its stretch. In place, oldest first.
 */
function addBackSharedProfit(stretches: Stretch[]): void {
  let real = 0;
  let shared = 0;
  for (const s of stretches) {
    if (s.profit === null) continue;
    const fromShared = round2(Math.min(s.takenOut, shared));
    shared = round2(shared - fromShared);
    real = round2(real + s.profit);
    s.capitalOut = round2(s.takenOut - fromShared);
    s.profit = round2(s.profit + fromShared);
    shared = Math.max(shared, real);
  }
}

/** The owner's share of a profit: `pct` of it, nothing on a loss. */
export function shareOf(profit: number | null, pct: number): number {
  return profit !== null && profit > 0 ? round2((profit * pct) / 100) : 0;
}

/** Our share of the profit above the base capital (the owner's rule, 30 Nov 2026). */
export const OUR_SHARE_PCT = 40;

const LABEL_DAY = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "2-digit", month: "short", timeZone: "Asia/Kolkata" });
const LABEL_DM = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", timeZone: "Asia/Kolkata" });
const noonOf = (iso: string) => new Date(`${iso}T12:00:00+05:30`);

/** A stretch's days as shown everywhere: "Mon, 30 Nov", or "27 Nov – 30 Nov" when it ran over several. */
export function stretchLabel(s: Pick<Stretch, "from" | "to">): string {
  return s.from === s.to ? LABEL_DAY.format(noonOf(s.from)) : `${LABEL_DM.format(noonOf(s.from))} – ${LABEL_DM.format(noonOf(s.to))}`;
}

/** The collection row key of a stretch: "<userId>:<start of the stretch, ms>". */
export const stretchKey = (userId: string, s: Pick<Stretch, "start">) => `${userId}:${s.start.at}`;

/**
 * Our share stretch by stretch (the owner's rule, 1 Dec 2026): a loss is first made good up to the base
 * capital, and only what then goes above it is shared. In effect a high-water mark that starts at the base:
 * profit that only wins back a loss is never shared, and profit already shared once is never shared again.
 * Money taken out of profit already shared is not a loss (accountRecord adds it back), so the profit made
 * after it is shared again. Oldest first, aligned with `stretches`; a stretch still open owes nothing yet.
 */
export function stretchDues(stretches: Stretch[], pct = OUR_SHARE_PCT): number[] {
  let cum = 0;
  let peak = 0;
  return stretches.map((s) => {
    if (s.profit === null) return 0;
    cum = round2(cum + s.profit);
    const due = shareOf(cum - peak, pct);
    peak = Math.max(peak, cum);
    return due;
  });
}
