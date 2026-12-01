import type { Metadata } from "next";
import Link from "next/link";
import QRCode from "qrcode";
import { requireAdminPage } from "@/lib/access";
import { currentUserId } from "@/lib/session";
import { ADMIN_ID, isReservedId } from "@/lib/auth";
import PrintButton from "@/components/PrintButton";
import { listUsers } from "@/lib/users";
import { kycNames } from "@/lib/kyc";
import { istDate, OUR_SHARE_PCT } from "@/lib/balanceDays";
import { payee, upiLink, type Payee } from "@/lib/collectionMail";
import { siteUrl } from "@/lib/siteUrl";
import BillSheet, { BILL_CSS, type Bill } from "./BillSheet";

export const dynamic = "force-dynamic";

/**
 * The bill (/admin/vivek/bill), the owner's own: choose a user, type the amount, and "Download PDF" saves
 * a payment bill as a PDF (the print dialog's "Save as PDF"; the file is named after the page's title).
 * It is sent in place of the collection email, so it says what that email says, with the same UPI QR code
 * (the amount filled in), the same UPI ID and payee name, and the same payment note, all from
 * lib/collectionMail and the server's settings (COLLECTION_UPI_ID, COLLECTION_PAYEE_NAME).
 *  - The amount is the owner's own: nothing here is worked out from the balances.
 *  - Nothing is sent or stored. The bill is made from its address: ?u=<user>&a=<amount>.
 */

type Query = { u?: string | string[]; a?: string | string[] };

const IST = "Asia/Kolkata";
const SHORT = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: IST });
const DMY = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: IST });
const noon = (iso: string) => new Date(`${iso}T12:00:00+05:30`);
const rs = (n: number) => `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);
/** The most one bill can be for (₹1 crore): a guard against a typo. */
const MAX = 10_000_000;
/** What most UPI apps allow in one payment. */
const UPI_LIMIT = 100_000;
const field = "h-9 w-full border border-line2 bg-surface px-2.5 text-[13px] text-ink outline-none placeholder:text-ink3 focus:border-ink";

/**
 * The amount typed, in rupees: "1532.82", "1,532.82", "1,00,000", "₹ 1532" or "Rs.500". Above ₹0, at most
 * 2 decimals; else null. A comma only groups digits: a decimal comma ("1532,82") is refused, never read
 * as ₹1,53,282.
 */
function parseAmount(raw: string): number | null {
  if (raw.length > 40) return null;
  const s = raw.trim().replace(/^(?:₹|rs\.?)\s*/i, "");
  if (!/^(?:\d{1,8}|\d{1,3}(?:,\d{2,3})*,\d{3})(?:\.\d{1,2})?$/.test(s)) return null;
  const n = Number(s.replace(/,/g, ""));
  return n > 0 && n <= MAX ? n : null;
}

/** The amount as typed in the address: the same text makes the bill and its title (too long is refused, never cut). */
const typedOf = (q: Query) => one(q.a) ?? "";

interface Member {
  id: string;
  email: string;
  name: string | null;
}

/** Every user who can be billed (not the owner's or the admin's own login), by name, else email. */
async function members(): Promise<Member[]> {
  const [users, names] = await Promise.all([listUsers(), kycNames()]);
  return users
    .filter((u) => !isReservedId(u.id))
    .map((u) => ({ id: u.id, email: u.email, name: names.get(u.id) ?? null }))
    .sort((a, b) => (a.name ?? a.email).localeCompare(b.name ?? b.email, "en-IN", { sensitivity: "base" }));
}

/** The bill for one user and amount, dated today (IST): the email's note, link and QR code. */
async function makeBill(m: Member, amount: number, p: Payee): Promise<Bill> {
  const date = istDate(Date.now());
  const note = `MNHA ${SHORT.format(noon(date))}`;
  const link = upiLink(p, amount, note);
  const svg = await QRCode.toString(link, { type: "svg", margin: 1, errorCorrectionLevel: "M" });
  return {
    name: m.name,
    email: m.email,
    amount,
    date,
    pct: OUR_SHARE_PCT,
    upi: p.upi,
    payee: p.name,
    note,
    link,
    qr: `data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}`,
    site: siteUrl(),
  };
}

export async function generateMetadata({ searchParams }: { searchParams: Promise<Query> }): Promise<Metadata> {
  const plain: Metadata = { title: "Bill · Vivek · MNHA Financials" };
  if ((await currentUserId()) !== ADMIN_ID) return plain;
  const q = await searchParams;
  const m = (await members()).find((x) => x.id === one(q.u));
  const amount = parseAmount(typedOf(q));
  // Browsers name a saved PDF after the title.
  return m && amount !== null ? { title: `MNHA bill · ${m.name ?? m.email} · ${rs(amount)} · ${DMY.format(new Date())}` } : plain;
}

export default async function Page({ searchParams }: { searchParams: Promise<Query> }) {
  await requireAdminPage();
  const q = await searchParams;
  const list = await members();
  const uid = one(q.u) ?? "";
  const typed = typedOf(q);
  const who = list.find((m) => m.id === uid) ?? null;
  const amount = parseAmount(typed);
  const p = payee();

  const problems: string[] = [];
  if (uid || typed) {
    if (!who) problems.push("Choose a user.");
    if (amount === null) problems.push("Enter the amount in rupees, above ₹0, with at most 2 decimals and a point before the paise: for example 1532.82 or 1,532.82.");
  }
  if (!p) problems.push("The UPI ID to pay to is not set on the server (COLLECTION_UPI_ID), so no bill can be made.");
  const bill = who && amount !== null && p ? await makeBill(who, amount, p) : null;

  return (
    <main className="mx-auto max-w-[760px] px-4 py-8 sm:px-6 sm:py-10 print:max-w-none print:p-0">
      <style>{BILL_CSS}</style>

      <div className="mb-6 print:hidden">
        <Link href="/admin/vivek" className="text-[13px] font-medium text-ink2 hover:text-ink">
          ← Users
        </Link>
        <h1 className="pub-display mt-3 text-[30px] leading-tight text-ink sm:text-[34px]">Bill PDF</h1>
        <p className="mt-1 text-[13px] text-ink3">
          Choose a user and type the amount. The bill has the same UPI QR code and UPI ID as the collection email, with the amount filled in.
        </p>

        {/* A plain GET form keeps the page server-rendered: the bill is made from the address. */}
        <form action="/admin/vivek/bill" className="mt-5 grid gap-2.5 sm:grid-cols-[minmax(0,1fr)_170px_auto] sm:items-end">
          <label className="grid gap-1 text-[11.5px] text-ink3">
            User
            <select name="u" required defaultValue={who?.id ?? ""} className={field}>
              <option value="">Choose a user</option>
              {list.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name ? `${m.name} · ${m.email}` : m.email}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1 text-[11.5px] text-ink3">
            Amount (₹)
            <input name="a" required maxLength={40} inputMode="decimal" autoComplete="off" defaultValue={typed.slice(0, 40)} placeholder="1532.82" className={field} />
          </label>
          <button type="submit" className="h-9 border border-brand bg-brand px-4 text-[13px] font-medium text-onbrand transition-opacity hover:opacity-85">
            Generate
          </button>
        </form>

        {problems.length > 0 && (
          <p role="alert" className="mt-3 text-[12.5px] text-down">
            {problems.join(" ")}
          </p>
        )}
        {bill && (
          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
            <p className="text-[12.5px] text-ink3">
              Bill for <span className="text-ink">{bill.name ?? bill.email}</span>, <span className="tnum text-ink">{rs(bill.amount)}</span>. Check it below, then
              Download PDF and choose &quot;Save as PDF&quot;.
            </p>
            <PrintButton label="Download PDF" />
          </div>
        )}
        {bill && bill.amount > UPI_LIMIT && (
          <p className="mt-2 text-[12px] text-warn">Most UPI apps take at most ₹1,00,000 in one payment, so the QR code may not work for this amount.</p>
        )}
      </div>

      {bill && <BillSheet bill={bill} />}
    </main>
  );
}
