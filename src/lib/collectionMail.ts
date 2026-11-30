import "server-only";
import QRCode from "qrcode";
import { copyFile, mkdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { sendMail, type MailAttachment } from "./mailer";
import { brandedMail } from "./mailFrame";

/**
 * The collection email (/admin/vivek, "Send mail"): it asks a user to pay MNHA's 40% of their profit,
 * by UPI, before midnight on the day it is sent. The owner is copied, so every request is on record in
 * their inbox too, and every sent email is logged here.
 *
 * Where the money goes is set on the server, never in the code:
 *   COLLECTION_UPI_ID      the UPI ID clients pay to (the owner's)
 *   COLLECTION_PAYEE_NAME  the name shown in the UPI app
 *   COLLECTION_CC          the owner's emails, comma-separated, copied on every request
 */

export interface Payee {
  upi: string;
  name: string;
}

const env = (k: string) => process.env[k]?.trim() || null;

/** Where clients pay, or null when it is not set (no email can then be sent). */
export function payee(): Payee | null {
  const upi = env("COLLECTION_UPI_ID");
  if (!upi || !/^[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z][a-zA-Z0-9.\-]{1,64}$/.test(upi)) return null;
  return { upi, name: env("COLLECTION_PAYEE_NAME") ?? "MNHA Financials" };
}

/** The owner's address copied on every request, or null when it is not set. */
export function collectionCc(): string | null {
  // One address or several, separated by commas. Any malformed one stops every send, rather than
  // being dropped without a word.
  const list = (env("COLLECTION_CC") ?? "").split(/[,;]/).map((a) => a.trim()).filter(Boolean);
  if (!list.length || !list.every((a) => /^[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+$/.test(a))) return null;
  return list.join(", ");
}

export interface CollectionRequest {
  to: string;
  /** The user's verified name, if any. */
  name: string | null;
  /** The day(s) the profit was made, as shown on the page, e.g. "Mon, 30 Nov" or "27 Nov – 30 Nov". */
  period: string;
  /** The profit over that period, in rupees. */
  profit: number;
  /** What to pay: our share of it. */
  amount: number;
  /** Our share, in percent. */
  pct: number;
  /** The IST date it must be paid by, at midnight: `YYYY-MM-DD` (the day it is sent). */
  dueDate: string;
}

const rs = (n: number) => `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
const LONG = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long", year: "numeric", timeZone: "Asia/Kolkata" });
const SHORT = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
const noon = (iso: string) => new Date(`${iso}T12:00:00+05:30`);

/** The UPI payment link (NPCI's upi://pay), with the amount and a note filled in. */
export function upiLink(p: Payee, amount: number, note: string): string {
  const q = [`pa=${p.upi}`, `pn=${encodeURIComponent(p.name)}`, `am=${amount.toFixed(2)}`, "cu=INR", `tn=${encodeURIComponent(note.slice(0, 50))}`];
  return `upi://pay?${q.join("&")}`;
}

/**
 * The email itself. `qr: "cid"` attaches the QR code for an email; `qr: "data"` puts it inline in the
 * HTML, for a preview in the browser.
 */
export async function buildCollectionMail(
  r: CollectionRequest,
  p: Payee,
  qr: "cid" | "data" = "cid",
): Promise<{ subject: string; text: string; html: string; attachments: MailAttachment[] }> {
  const due = LONG.format(noon(r.dueDate));
  const note = `MNHA ${SHORT.format(noon(r.dueDate))}`;
  const link = upiLink(p, r.amount, note);
  const png = await QRCode.toBuffer(link, { type: "png", width: 360, margin: 1, errorCorrectionLevel: "M" });
  const src = qr === "cid" ? "cid:mnha-pay-qr" : `data:image/png;base64,${png.toString("base64")}`;
  const hello = r.name ? `Hello ${esc(r.name)},` : "Hello,";
  const cell = "padding:8px 0;border-bottom:1px solid #e0d9ca;font-size:14px";

  const html = brandedMail(
    "Payment due today",
    `<p style="margin:0 0 16px;font-size:15px;line-height:1.6;color:#4a463d">${hello} your trading account made a profit. Our ${r.pct}% share is due today.</p>
<p style="margin:0 0 6px;font-size:12px;letter-spacing:1px;text-transform:uppercase;color:#6e695e">Amount to pay</p>
<p style="margin:0 0 18px;font-family:Georgia,'Times New Roman',serif;font-size:38px;line-height:1;color:#15140f">${rs(r.amount)}</p>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 20px;border-top:1px solid #e0d9ca">
<tr><td style="${cell};color:#6e695e">Period</td><td align="right" style="${cell}">${esc(r.period)}</td></tr>
<tr><td style="${cell};color:#6e695e">Profit</td><td align="right" style="${cell};color:#1f7a4d">+${rs(r.profit)}</td></tr>
<tr><td style="${cell};color:#6e695e">Our share (${r.pct}%)</td><td align="right" style="${cell};font-weight:bold">${rs(r.amount)}</td></tr>
</table>
<p style="margin:0 0 22px;padding:12px 14px;background:#fbe9e4;border-left:3px solid #b23a1c;font-size:14px;line-height:1.5;color:#15140f"><b>Pay before 12:00 midnight tonight (${esc(due)}).</b> This payment is mandatory.</p>
<p style="margin:0 0 10px;font-size:12px;letter-spacing:1px;text-transform:uppercase;color:#6e695e">Pay by UPI</p>
<table role="presentation" cellspacing="0" cellpadding="0" style="margin:0 0 14px"><tr>
<td style="padding:0 18px 0 0;vertical-align:top"><img src="${src}" width="150" height="150" alt="UPI QR code for ${esc(rs(r.amount))}" style="display:block;border:1px solid #e0d9ca;background:#ffffff"></td>
<td style="vertical-align:top;font-size:14px;line-height:1.6;color:#4a463d">Scan with any UPI app: the amount is filled in.<br>
UPI ID: <b style="color:#15140f;user-select:all;-webkit-user-select:all">${esc(p.upi)}</b><br>Name: ${esc(p.name)}</td>
</tr></table>
<p style="margin:0 0 18px"><a href="${esc(link)}" style="display:inline-block;background:#15140f;color:#fbf9f4;padding:12px 18px;text-decoration:none;font-size:14px">Pay ${esc(rs(r.amount))} with UPI →</a></p>
<p style="margin:0;font-size:13px;line-height:1.6;color:#6e695e">The button opens your UPI app on a phone. On a computer, scan the code. Write "${esc(note)}" in the payment note.</p>`,
  );

  const text =
    `${r.name ? `Hello ${r.name},` : "Hello,"}\n\n` +
    `Your trading account made a profit. Our ${r.pct}% share is due today.\n\n` +
    `Amount to pay: ${rs(r.amount)}\n` +
    `Period: ${r.period}\nProfit: +${rs(r.profit)}\nOur share (${r.pct}%): ${rs(r.amount)}\n\n` +
    `Pay before 12:00 midnight tonight (${due}). This payment is mandatory.\n\n` +
    `Pay by UPI to ${p.upi} (${p.name}). Payment note: ${note}\n` +
    `UPI link (on a phone): ${link}\n\n` +
    `MNHA Financials. We will never ask for your Groww password, PIN or OTP.`;

  return {
    subject: `Payment due today: ${rs(r.amount)} · MNHA Financials`,
    text,
    html,
    attachments: qr === "cid" ? [{ filename: "pay-by-upi.png", content: png, contentType: "image/png", cid: "mnha-pay-qr" }] : [],
  };
}

/* --------------------------------------------------------------- the record */

export interface SentMail {
  id: string;
  userId: string;
  /** The collection row it was for: "<userId>:<start of the period, ms>". */
  key: string;
  period: string;
  amount: number;
  to: string;
  cc: string;
  at: number;
}

const FILE = process.env.COLLECTION_MAILS_FILE ?? path.join(process.cwd(), "data", "collection-mails.json");
const g = globalThis as { __mnhaCollectMail?: { queue: Promise<unknown> } };
g.__mnhaCollectMail ??= { queue: Promise.resolve() };
function enqueue<T>(job: () => Promise<T>): Promise<T> {
  const run = g.__mnhaCollectMail!.queue.then(job, job);
  g.__mnhaCollectMail!.queue = run.catch(() => undefined);
  return run;
}
async function read(): Promise<{ sent: SentMail[] }> {
  let raw: string;
  try {
    raw = await readFile(FILE, "utf8");
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code === "ENOENT") return { sent: [] };
    throw e;
  }
  const parsed = JSON.parse(raw) as { sent: SentMail[] };
  if (!Array.isArray(parsed.sent)) throw new Error("collection mails: malformed store");
  return parsed;
}

/** Every request sent, oldest first. */
export async function listSent(): Promise<SentMail[]> {
  return (await read()).sent;
}

/** Send one request and log it. Returns null when it went, else why it did not. */
export async function sendCollectionMail(userId: string, key: string, r: CollectionRequest): Promise<string | null> {
  const p = payee();
  if (!p) return "The UPI ID to pay to is not set on the server (COLLECTION_UPI_ID).";
  // The owner asked to be copied on every request, as their record: none goes without it.
  const cc = collectionCc();
  if (!cc) return "Your CC email is not set on the server (COLLECTION_CC), so no request is sent.";
  const mail = await buildCollectionMail(r, p, "cid");
  const ok = await sendMail({ to: r.to, cc, ...mail });
  if (!ok) return "The email could not be sent. Check the SMTP settings and try again.";
  await enqueue(async () => {
    const store = await read();
    store.sent.push({ id: `cm-${Date.now().toString(36)}-${randomBytes(3).toString("hex")}`, userId, key, period: r.period, amount: r.amount, to: r.to, cc, at: Date.now() });
    await mkdir(path.dirname(FILE), { recursive: true });
    try {
      await copyFile(FILE, `${FILE}.bak`);
    } catch {
      /* first write */
    }
    const tmp = `${FILE}.tmp`;
    await writeFile(tmp, JSON.stringify(store, null, 2), { encoding: "utf8", mode: 0o600 });
    await rename(tmp, FILE);
  });
  return null;
}

/** Erase one account's log: on full account deletion. */
export async function deleteSentMails(userId: string): Promise<void> {
  return enqueue(async () => {
    const store = await read();
    const before = store.sent.length;
    store.sent = store.sent.filter((m) => m.userId !== userId);
    if (store.sent.length === before) return;
    const tmp = `${FILE}.tmp`;
    await writeFile(tmp, JSON.stringify(store, null, 2), { encoding: "utf8", mode: 0o600 });
    await rename(tmp, FILE);
  });
}
