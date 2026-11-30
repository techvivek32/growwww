import type { Metadata } from "next";
import Link from "next/link";
import { requireAdminPage } from "@/lib/access";
import PrintButton from "@/components/PrintButton";
import { listUsers } from "@/lib/users";
import { kycNames } from "@/lib/kyc";
import { accountRecord, balanceRowsByUser, istDate, OUR_SHARE_PCT, shareOf, type AccountRecord, type MoneyMove, type Stretch } from "@/lib/balances";
import { listMoves } from "@/lib/moneyMoves";

export const dynamic = "force-dynamic";

/**
 * The P&L report (/admin/vivek/report), for the owner to keep or share as a PDF. "Download PDF" opens the
 * print dialog: "Save as PDF", with the file named after the page's title.
 *  - ?m=YYYY-MM, or m=all for all time. ?u=<user> narrows it to one user's statement.
 *  - All users: per user, for the period and till date (to the period's end, or today), the profit before
 *    our 40%, our 40%, what is left after it, and the return on the base capital. Then each user's days.
 *  - One user: their statement. It has the base capital, the period and till-date figures with the
 *    return, every day with its date and its return, and the money taken out or paid in.
 * The figures come from the same record as Today collection (lib/balanceDays). A stretch of days counts in
 * the month it ends in. Only days Groww has settled are in it (the owner's rule, 30 Nov 2026): a day still
 * waiting for Groww's overnight settlement appears the morning after.
 */

const IST = "Asia/Kolkata";
const MONTH = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: IST });
const LONG = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long", year: "numeric", timeZone: IST });
const DATE = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: IST });
const DM = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: IST });
const STAMP = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: IST });
const noon = (iso: string) => new Date(`${iso}T12:00:00+05:30`);
const rs = (n: number) => `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const signed = (n: number) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${rs(Math.abs(n))}`;
const pct = (n: number) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(2)}%`;
const tone = (n: number) => (n > 0 ? "text-up" : n < 0 ? "text-down" : "text-ink2");
const round2 = (n: number) => Math.round(n * 100) / 100;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);
/** What is left of a profit after our share: the profit less 40% of it (a loss stays as it is). */
const afterShare = (p: number | null) => (p === null ? null : round2(p - shareOf(p, OUR_SHARE_PCT)));
/** A profit as a percentage of the capital it was made on. */
const returnOn = (p: number | null, capital: number) => (p === null || capital <= 0 ? null : (p / capital) * 100);
/** The last calendar day of a month `YYYY-MM`. */
const monthEnd = (m: string) => new Date(Date.UTC(Number(m.slice(0, 4)), Number(m.slice(5, 7)), 0)).toISOString().slice(0, 10);
/** A stretch's days in full: "Thu, 26 Nov 2026", or "27 Nov – Mon, 30 Nov 2026". */
const daysOf = (s: Stretch) => (s.from === s.to ? DATE.format(noon(s.from)) : `${DM.format(noon(s.from))} – ${DATE.format(noon(s.to))}`);

/** The period asked for: a month `YYYY-MM` (not in the future), "all", else the current month. */
function pickPeriod(asked: string | undefined): string {
  const month = istDate(Date.now()).slice(0, 7);
  if (asked === "all") return "all";
  return asked && /^\d{4}-(0[1-9]|1[0-2])$/.test(asked) && asked <= month ? asked : month;
}
const periodName = (p: string) => (p === "all" ? "All time" : MONTH.format(noon(`${p}-15`)));

export async function generateMetadata({ searchParams }: { searchParams: Promise<{ m?: string | string[]; u?: string | string[] }> }): Promise<Metadata> {
  const q = await searchParams;
  const period = pickPeriod(one(q.m));
  const uid = one(q.u);
  const who = uid ? (await listUsers()).find((u) => u.id === uid)?.email : undefined;
  // Browsers name a saved PDF after the title.
  return { title: who ? `MNHA statement · ${who} · ${periodName(period)}` : `MNHA P&L report · ${periodName(period)}` };
}

interface UserReport {
  id: string;
  email: string;
  name: string | null;
  rec: AccountRecord;
  base: number;
  /** The period's stretches (those that end in it), oldest first. */
  inPeriod: Stretch[];
  periodProfit: number | null;
  /** Profit above the base, stretch by stretch, to the end of the period (or today). */
  tillDate: number | null;
  moves: MoneyMove[];
  /** The last trading day covered by a settled stretch, or null. */
  settledTo: string | null;
}

async function load(period: string) {
  const now = Date.now();
  const today = istDate(now);
  const last = period === "all" || monthEnd(period) >= today ? today : monthEnd(period);
  const [users, byUser, moves, names] = await Promise.all([listUsers(), balanceRowsByUser(), listMoves(), kycNames()]);
  const reports: UserReport[] = [];
  let firstMonth = today.slice(0, 7);
  let firstDay = today;
  for (const u of users) {
    const rows = byUser.get(u.id);
    if (!rows?.length) continue;
    const mine = moves.filter((m) => m.userId === u.id);
    const rec = accountRecord(rows, mine, now);
    if (!rec.base) continue;
    const baseDay = istDate(rec.base.at);
    if (baseDay.slice(0, 7) < firstMonth) firstMonth = baseDay.slice(0, 7);
    if (baseDay < firstDay) firstDay = baseDay;
    // Settled stretches only: their end is a worth read after Groww's overnight settlement.
    const ended = rec.stretches.filter((s) => s.to <= last && s.profit !== null && s.end?.settled === true);
    const settledTo = ended.length ? ended[ended.length - 1].to : null;
    const inPeriod = period === "all" ? ended : ended.filter((s) => s.to.startsWith(period));
    const sum = (list: Stretch[]) => {
      const known = list.filter((s) => s.profit !== null);
      return known.length ? round2(known.reduce((t, s) => t + (s.profit as number), 0)) : null;
    };
    reports.push({
      id: u.id,
      email: u.email,
      name: names.get(u.id) ?? null,
      rec,
      base: rec.base.worth,
      inPeriod,
      periodProfit: sum(inPeriod),
      tillDate: sum(ended),
      moves: mine.filter((m) => settledTo !== null && m.date <= settledTo && (period === "all" || m.date.startsWith(period))),
      settledTo,
    });
  }
  reports.sort((a, b) => (b.periodProfit ?? -Infinity) - (a.periodProfit ?? -Infinity) || a.email.localeCompare(b.email));
  // The months there is anything for, newest first.
  const months: string[] = [];
  for (let m = today.slice(0, 7); m >= firstMonth; ) {
    months.push(m);
    const y = Number(m.slice(0, 4));
    const mo = Number(m.slice(5, 7));
    m = mo === 1 ? `${y - 1}-12` : `${y}-${String(mo - 1).padStart(2, "0")}`;
  }
  const total = (pick: (r: UserReport) => number | null) => round2(reports.reduce((t, r) => t + (pick(r) ?? 0), 0));
  const baseTotal = total((r) => r.base);
  return {
    reports,
    months,
    firstDay,
    made: now,
    totals: {
      base: baseTotal,
      periodProfit: total((r) => r.periodProfit),
      periodShare: total((r) => shareOf(r.periodProfit, OUR_SHARE_PCT)),
      periodAfter: total((r) => afterShare(r.periodProfit)),
      tillDate: total((r) => r.tillDate),
      tillShare: total((r) => shareOf(r.tillDate, OUR_SHARE_PCT)),
      tillAfter: total((r) => afterShare(r.tillDate)),
    },
  };
}

const th = "px-2.5 py-2 font-medium";
const td = "tnum px-2.5 py-2 text-right whitespace-nowrap";

export default async function Page({ searchParams }: { searchParams: Promise<{ m?: string | string[]; u?: string | string[] }> }) {
  await requireAdminPage();
  const q = await searchParams;
  const period = pickPeriod(one(q.m));
  const { reports, months, firstDay, made, totals } = await load(period);
  const uid = one(q.u) ?? "";
  const user = uid ? (reports.find((r) => r.id === uid) ?? null) : null;
  // Till the last day Groww has settled (for one user, theirs; for all, the latest of anyone's).
  const settledTo = user ? user.settledTo : reports.reduce<string | null>((t, r) => (r.settledTo && (!t || r.settledTo > t) ? r.settledTo : t), null);
  const upTo = settledTo ? `settled till ${LONG.format(noon(settledTo))}` : "nothing settled yet";
  const span = period === "all" ? `${LONG.format(noon(user ? istDate(user.rec.base!.at) : firstDay))} – ${upTo}` : upTo.charAt(0).toUpperCase() + upTo.slice(1);

  return (
    <main className="mx-auto max-w-[980px] px-4 py-8 sm:px-6 print:max-w-none print:px-0 print:py-0">
      {/* Print: force the light palette whatever the on-screen theme (browsers do not print backgrounds,
          so dark-theme text would come out white on white), and A4 pages. */}
      <style>{`@media print {
  :root, .dark, :root.dark {
    --c-bg: #fff; --c-surface: #fff; --c-surface-hover: #fff; --c-text: #15140f; --c-text-2: #4a463d; --c-text-3: #6e695e;
    --c-border: #d9d2c4; --c-border-strong: #15140f; --c-up: #2c6a47; --c-down: #b23a1c;
    color-scheme: light;
  }
  body { background: #fff }
  /* The report keeps its own 10 mm margin on every page, so "Margins: None" in the print dialog cuts
     nothing: the page margin is 0 either way, and the sheet pads itself (repeated on each page). */
  .report-sheet { padding: 10mm 10mm !important; box-decoration-break: clone; -webkit-box-decoration-break: clone; width: 100% !important; max-width: 100% !important; }
  .report-sheet table { width: 100% !important; min-width: 0 !important; font-size: 10.5px !important; }
  .report-sheet th, .report-sheet td { padding: 4px 5px !important; }
  .report-sheet td.wrap-print { white-space: normal !important; }
  table { page-break-inside: auto }
  tr, .keep { page-break-inside: avoid }
}
@page { size: A4 landscape; margin: 0 }`}</style>

      <div className="mb-5 flex flex-wrap items-center justify-between gap-3 print:hidden">
        <Link href="/admin/vivek" className="text-[13px] font-medium text-ink2 hover:text-ink">
          ← Users
        </Link>
        <div className="flex flex-wrap items-center gap-2">
          {/* A plain GET form keeps the page server-rendered. */}
          <form action="/admin/vivek/report" className="flex flex-wrap items-center gap-2">
            <select name="u" defaultValue={user?.id ?? ""} aria-label="User" className="h-9 max-w-[240px] border border-line2 bg-surface px-2.5 text-[13px] text-ink">
              <option value="">All users</option>
              {[...reports]
                .sort((a, b) => a.email.localeCompare(b.email))
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.email}
                  </option>
                ))}
            </select>
            <select name="m" defaultValue={period} aria-label="Period" className="h-9 border border-line2 bg-surface px-2.5 text-[13px] text-ink">
              {months.map((m) => (
                <option key={m} value={m}>
                  {periodName(m)}
                </option>
              ))}
              <option value="all">All time</option>
            </select>
            <button type="submit" className="h-9 border border-line2 px-3 text-[13px] text-ink hover:bg-surfaceh">
              Open
            </button>
          </form>
          <PrintButton label="Download PDF" />
        </div>
      </div>

      <div className="report-sheet border border-line bg-surface p-6 print:border-0">
        {user ? (
          <Statement r={user} period={period} span={span} made={made} />
        ) : uid ? (
          <p className="py-10 text-center text-[13.5px] text-ink3">This user has no balance reading yet.</p>
        ) : (
          <AllUsers reports={reports} period={period} span={span} made={made} totals={totals} />
        )}

        <p className="mt-8 border-t border-line pt-3 text-[10.5px] leading-relaxed text-ink3">
          Figures are Groww&apos;s own (clear cash, margin in use, positions), read by MNHA every 15 minutes. A day&apos;s profit is the
          account&apos;s worth after Groww settles it, less its worth before. Money taken out or paid in is kept apart. Our share is{" "}
          {OUR_SHARE_PCT}% of profit; nothing on a loss. &quot;After {OUR_SHARE_PCT}%&quot; is the profit less our share. Return: a day&apos;s
          profit on the worth it started with; a period&apos;s profit on the base capital. Days run together while a position stays open
          across them, and count in the month they end in. Only days Groww has settled are shown: a day waiting for Groww&apos;s
          overnight settlement appears the morning after.
        </p>
      </div>
    </main>
  );
}

/* ------------------------------------------------------------------ one user */

function Statement({ r, period, span, made }: { r: UserReport; period: string; span: string; made: number }) {
  const till = period !== "all";
  return (
    <>
      <header className="flex flex-wrap items-end justify-between gap-3 border-b-2 border-ink pb-4">
        <div className="min-w-0">
          <p className="font-mono text-[10.5px] tracking-[0.14em] text-ink3 uppercase">MNHA Financials · Account statement</p>
          <h1 className="pub-display mt-1 text-[26px] leading-tight break-all text-ink">{r.name ?? r.email}</h1>
          {r.name && <p className="text-[13px] text-ink2">{r.email}</p>}
          <p className="mt-1 text-[13px] text-ink2">
            {periodName(period)} · {span}
          </p>
        </div>
        <div className="text-right">
          <p className="font-mono text-[10px] tracking-[0.08em] text-ink3 uppercase">Base capital</p>
          <p className="tnum text-[20px] font-semibold text-ink">{rs(r.base)}</p>
          <p className="text-[11.5px] text-ink3">Made {STAMP.format(new Date(made))} IST</p>
        </div>
      </header>

      <table className="keep mt-5 w-full border-collapse text-left text-[13px]">
        <thead>
          <tr className="border-b border-ink font-mono text-[10px] tracking-[0.06em] text-ink3 uppercase">
            <th className={th} />
            <th className={`${th} text-right`}>Profit before {OUR_SHARE_PCT}%</th>
            <th className={`${th} text-right`}>Our {OUR_SHARE_PCT}%</th>
            <th className={`${th} text-right`}>After {OUR_SHARE_PCT}%</th>
            <th className={`${th} text-right`}>Return before {OUR_SHARE_PCT}%</th>
            <th className={`${th} text-right`}>Return after {OUR_SHARE_PCT}%</th>
          </tr>
        </thead>
        <tbody>
          <Totals label={periodName(period)} profit={r.periodProfit} capital={r.base} />
          {till && <Totals label="Till date" profit={r.tillDate} capital={r.base} />}
        </tbody>
      </table>

      <h2 className="mt-7 mb-2 text-[14px] font-semibold text-ink">Day by day</h2>
      {r.inPeriod.length === 0 ? (
        <p className="text-[13px] text-ink3">No trading day has ended in this period yet.</p>
      ) : (
        <table className="w-full border-collapse text-left text-[12.5px]">
          <thead>
            <tr className="border-b border-ink font-mono text-[10px] tracking-[0.06em] text-ink3 uppercase">
              <th className={th}>Date</th>
              <th className={`${th} text-right`}>Start</th>
              <th className={`${th} text-right`}>End</th>
              <th className={`${th} text-right`}>Before {OUR_SHARE_PCT}%</th>
              <th className={`${th} text-right`}>Our {OUR_SHARE_PCT}%</th>
              <th className={`${th} text-right`}>After {OUR_SHARE_PCT}%</th>
              <th className={`${th} text-right`}>Return before</th>
              <th className={`${th} text-right`}>Return after</th>
            </tr>
          </thead>
          <tbody>
            {r.inPeriod.map((s) => (
              <tr key={s.start.at} className="border-b border-line align-top">
                <td className="wrap-print px-2.5 py-2 whitespace-nowrap text-ink">
                  {daysOf(s)}
                  {s.from !== s.to && <p className="text-[10.5px] text-ink3">a position stayed open</p>}
                  {(s.takenOut > 0 || s.paidIn > 0) && (
                    <p className="text-[10.5px] text-ink3">
                      {s.takenOut > 0 && `${rs(s.takenOut)} taken out`}
                      {s.takenOut > 0 && s.paidIn > 0 && " · "}
                      {s.paidIn > 0 && `${rs(s.paidIn)} paid in`} (kept apart)
                    </p>
                  )}
                </td>
                <td className={`${td} text-ink2`}>{rs(s.start.worth)}</td>
                <td className={`${td} text-ink2`}>{s.end ? rs(s.end.worth) : "open"}</td>
                <Money v={s.profit} cls={`${td} font-semibold`} signedTone />
                <Money v={s.profit !== null ? shareOf(s.profit, OUR_SHARE_PCT) : null} cls={`${td} text-ink`} dashZero />
                <Money v={afterShare(s.profit)} cls={td} signedTone />
                <Pct v={returnOn(s.profit, s.start.worth)} />
                <Pct v={returnOn(afterShare(s.profit), s.start.worth)} />
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {r.moves.length > 0 && (
        <>
          <h2 className="mt-7 mb-2 text-[14px] font-semibold text-ink">Money taken out or paid in</h2>
          <table className="w-full border-collapse text-left text-[12.5px]">
            <tbody>
              {r.moves.map((m) => (
                <tr key={m.id} className="border-b border-line">
                  <td className="wrap-print px-2.5 py-1.5 whitespace-nowrap text-ink">{DATE.format(noon(m.date))}</td>
                  <td className={`${td} py-1.5 font-semibold ${m.kind === "out" ? "text-down" : "text-up"}`}>
                    {m.kind === "out" ? "Taken out" : "Paid in"} {rs(m.amount)}
                  </td>
                  <td className="px-2.5 py-1.5 text-ink3">{m.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}

/** One line of a statement's summary: a period's profit before and after our share, and its return. */
function Totals({ label, profit, capital }: { label: string; profit: number | null; capital: number }) {
  return (
    <tr className="border-b border-line">
      <td className="px-2.5 py-2.5 font-semibold text-ink">{label}</td>
      <Money v={profit} cls={`${td} text-[14px] font-semibold`} signedTone />
      <Money v={profit !== null ? shareOf(profit, OUR_SHARE_PCT) : null} cls={`${td} text-[14px] text-ink`} dashZero />
      <Money v={afterShare(profit)} cls={`${td} text-[14px] font-semibold`} signedTone />
      <Pct v={returnOn(profit, capital)} strong />
      <Pct v={returnOn(afterShare(profit), capital)} strong />
    </tr>
  );
}

/* ------------------------------------------------------------------ all users */

function AllUsers({
  reports,
  period,
  span,
  made,
  totals,
}: {
  reports: UserReport[];
  period: string;
  span: string;
  made: number;
  totals: Awaited<ReturnType<typeof load>>["totals"];
}) {
  const till = period !== "all";
  const group = (label: string) => (
    <th className={`${th} border-l border-line text-center`} colSpan={3}>
      {label}
    </th>
  );
  const cols = (
    <>
      <th className={`${th} border-l border-line text-right`}>Before {OUR_SHARE_PCT}%</th>
      <th className={`${th} text-right`}>Our {OUR_SHARE_PCT}%</th>
      <th className={`${th} text-right`}>After {OUR_SHARE_PCT}% · return</th>
    </>
  );
  return (
    <>
      <header className="flex flex-wrap items-end justify-between gap-3 border-b-2 border-ink pb-4">
        <div>
          <p className="font-mono text-[10.5px] tracking-[0.14em] text-ink3 uppercase">MNHA Financials · P&amp;L report</p>
          <h1 className="pub-display mt-1 text-[28px] leading-tight text-ink">{periodName(period)}</h1>
          <p className="mt-1 text-[13px] text-ink2">{span}</p>
        </div>
        <p className="text-[11.5px] text-ink3">Made {STAMP.format(new Date(made))} IST</p>
      </header>

      <div className="keep mt-5 grid gap-px border border-line bg-line sm:grid-cols-[120px_1fr_1fr_1fr]">
        <Row label={periodName(period)} before={totals.periodProfit} share={totals.periodShare} after={totals.periodAfter} capital={totals.base} />
        {till && <Row label="Till date" before={totals.tillDate} share={totals.tillShare} after={totals.tillAfter} capital={totals.base} />}
      </div>

      {reports.length === 0 ? (
        <p className="mt-8 text-center text-[13.5px] text-ink3">No account has a balance reading for this period.</p>
      ) : (
        <>
          <h2 className="mt-7 mb-2 text-[14px] font-semibold text-ink">By user</h2>
          <div className="overflow-x-auto print:overflow-visible">
            <table className="w-full min-w-[880px] border-collapse text-left text-[12.5px] print:min-w-0">
              <thead>
                <tr className="font-mono text-[10px] tracking-[0.06em] text-ink3 uppercase">
                  <th className={th} rowSpan={2}>
                    User
                  </th>
                  <th className={`${th} text-right`} rowSpan={2}>
                    Base capital
                  </th>
                  {group(periodName(period))}
                  {till && group("Till date")}
                </tr>
                <tr className="border-b border-ink font-mono text-[10px] tracking-[0.06em] text-ink3 uppercase">
                  {cols}
                  {till && cols}
                </tr>
              </thead>
              <tbody>
                {reports.map((r) => (
                  <tr key={r.id} className="border-b border-line align-top">
                    <td className="max-w-[220px] px-2.5 py-2">
                      <Link href={`/admin/vivek/report?u=${encodeURIComponent(r.id)}&m=${period}`} className="block truncate text-ink underline decoration-line2 underline-offset-4 hover:decoration-ink print:no-underline">
                        {r.email}
                      </Link>
                      {r.name && <p className="truncate text-[11px] text-ink3">{r.name}</p>}
                    </td>
                    <td className={`${td} text-ink2`}>{rs(r.base)}</td>
                    <Three profit={r.periodProfit} capital={r.base} />
                    {till && <Three profit={r.tillDate} capital={r.base} />}
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t-2 border-ink font-semibold">
                  <td className="px-2.5 py-2 text-ink">Total</td>
                  <td className={`${td} text-ink2`}>{rs(totals.base)}</td>
                  <Three profit={totals.periodProfit} capital={totals.base} share={totals.periodShare} after={totals.periodAfter} />
                  {till && <Three profit={totals.tillDate} capital={totals.base} share={totals.tillShare} after={totals.tillAfter} />}
                </tr>
              </tfoot>
            </table>
          </div>

          {reports
            .filter((r) => r.inPeriod.length)
            .map((r) => (
              <section key={r.id} className="keep mt-7">
                <h3 className="text-[13.5px] font-semibold text-ink">
                  {r.email}
                  {r.name && <span className="ml-2 text-[12px] font-normal text-ink3">{r.name}</span>}
                </h3>
                <table className="mt-2 w-full border-collapse text-left text-[12px]">
                  <thead>
                    <tr className="border-b border-line font-mono text-[10px] tracking-[0.06em] text-ink3 uppercase">
                      <th className={th}>Date</th>
                      <th className={`${th} text-right`}>Start</th>
                      <th className={`${th} text-right`}>End</th>
                      <th className={`${th} text-right`}>Before {OUR_SHARE_PCT}%</th>
                      <th className={`${th} text-right`}>Our {OUR_SHARE_PCT}%</th>
                      <th className={`${th} text-right`}>After {OUR_SHARE_PCT}%</th>
                      <th className={`${th} text-right`}>Return after</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.inPeriod.map((s) => (
                      <tr key={s.start.at} className="border-b border-line">
                        <td className="wrap-print px-2.5 py-1.5 whitespace-nowrap text-ink">
                          {daysOf(s)}
                        </td>
                        <td className={`${td} py-1.5 text-ink2`}>{rs(s.start.worth)}</td>
                        <td className={`${td} py-1.5 text-ink2`}>{s.end ? rs(s.end.worth) : "open"}</td>
                        <Money v={s.profit} cls={`${td} py-1.5 font-semibold`} signedTone />
                        <Money v={s.profit !== null ? shareOf(s.profit, OUR_SHARE_PCT) : null} cls={`${td} py-1.5 text-ink`} dashZero />
                        <Money v={afterShare(s.profit)} cls={`${td} py-1.5`} signedTone />
                        <Pct v={returnOn(afterShare(s.profit), s.start.worth)} />
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            ))}
        </>
      )}
    </>
  );
}

/** Before, our share, after (with its return on the capital), for one user or the total. */
function Three({ profit, capital, share, after }: { profit: number | null; capital: number; share?: number; after?: number }) {
  const s = share ?? (profit !== null ? shareOf(profit, OUR_SHARE_PCT) : null);
  const a = after ?? afterShare(profit);
  const ret = returnOn(a, capital);
  return (
    <>
      <Money v={profit} cls={`${td} border-l border-line font-semibold`} signedTone />
      <Money v={s} cls={`${td} text-ink`} dashZero={share === undefined} />
      <td className={`${td} ${a !== null ? tone(a) : "text-ink3"}`}>
        {a !== null ? signed(a) : "—"}
        {ret !== null && <span className="block text-[10.5px] font-normal text-ink3">{pct(ret)}</span>}
      </td>
    </>
  );
}

/** One summary line: the profit before our share, our share, and what is left after it (with its return). */
function Row({ label, before, share, after, capital }: { label: string; before: number; share: number; after: number; capital: number }) {
  const ret = returnOn(after, capital);
  return (
    <>
      <div className="flex items-center bg-surface px-4 py-3 text-[13px] font-semibold text-ink">{label}</div>
      <Fig label={`Profit before ${OUR_SHARE_PCT}%`} value={signed(before)} cls={tone(before)} sub={returnOn(before, capital) !== null ? `${pct(returnOn(before, capital)!)} return` : undefined} />
      <Fig label={`Our ${OUR_SHARE_PCT}%`} value={rs(share)} />
      <Fig label={`After ${OUR_SHARE_PCT}%`} value={signed(after)} cls={tone(after)} sub={ret !== null ? `${pct(ret)} return` : undefined} />
    </>
  );
}

function Fig({ label, value, cls = "text-ink", sub }: { label: string; value: string; cls?: string; sub?: string }) {
  return (
    <div className="bg-surface px-4 py-3">
      <p className="font-mono text-[10px] tracking-[0.08em] text-ink3 uppercase">{label}</p>
      <p className={`tnum mt-1.5 text-[18px] leading-none font-semibold ${cls}`}>{value}</p>
      {sub && <p className="tnum mt-1 text-[11px] text-ink3">{sub}</p>}
    </div>
  );
}

/** One money cell: signed and coloured by sign, or plain; a dash when unknown (or zero, if asked). */
function Money({ v, cls, signedTone = false, dashZero = false }: { v: number | null; cls: string; signedTone?: boolean; dashZero?: boolean }) {
  if (v === null || (dashZero && v === 0)) return <td className={`${cls} text-ink3`}>—</td>;
  return <td className={`${cls} ${signedTone ? tone(v) : ""}`}>{signedTone ? signed(v) : rs(v)}</td>;
}

/** One percentage cell, coloured by sign. */
function Pct({ v, strong = false }: { v: number | null; strong?: boolean }) {
  if (v === null) return <td className={`${td} text-ink3`}>—</td>;
  return <td className={`${td} ${tone(v)} ${strong ? "text-[14px] font-semibold" : ""}`}>{pct(v)}</td>;
}
