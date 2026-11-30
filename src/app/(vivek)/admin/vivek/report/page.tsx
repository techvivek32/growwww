import type { Metadata } from "next";
import Link from "next/link";
import { requireAdminPage } from "@/lib/access";
import PrintButton from "@/components/PrintButton";
import { listUsers } from "@/lib/users";
import { kycNames } from "@/lib/kyc";
import { accountRecord, balanceRowsByUser, istDate, OUR_SHARE_PCT, shareOf, stretchLabel, type AccountRecord, type Stretch } from "@/lib/balances";
import { listMoves } from "@/lib/moneyMoves";

export const dynamic = "force-dynamic";

/**
 * The monthly P&L report (/admin/vivek/report?m=YYYY-MM), for the owner to keep as a PDF ("Download
 * PDF" opens the print dialog: "Save as PDF", with the file named after the page's title).
 *  - Per user, for the month and till date (to the end of the month, or today): the profit before our
 *    40%, our 40%, and what is left after it.
 *  - Then each user's stretches in the month, each with its profit before and after our 40%, and the
 *    money taken out or paid in (kept apart).
 * The figures come from the same record as Today collection (lib/balanceDays), and a stretch counts in
 * the month it ends in.
 */

const IST = "Asia/Kolkata";
const MONTH = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: IST });
const LONG = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long", year: "numeric", timeZone: IST });
const STAMP = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: IST });
const noon = (iso: string) => new Date(`${iso}T12:00:00+05:30`);
const rs = (n: number) => `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const signed = (n: number) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${rs(Math.abs(n))}`;
const tone = (n: number) => (n > 0 ? "text-up" : n < 0 ? "text-down" : "text-ink2");
const round2 = (n: number) => Math.round(n * 100) / 100;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);
const monthName = (m: string) => MONTH.format(noon(`${m}-15`));
/** The last calendar day of a month `YYYY-MM`. */
/** What is left of a profit after our share: the profit less 40% of it (a loss stays as it is). */
const afterShare = (p: number | null) => (p === null ? null : round2(p - shareOf(p, OUR_SHARE_PCT)));
const monthEnd = (m: string) => new Date(Date.UTC(Number(m.slice(0, 4)), Number(m.slice(5, 7)), 0)).toISOString().slice(0, 10);

/** The month asked for (`YYYY-MM`, not in the future), else the current one. */
function pickMonth(asked: string | undefined): string {
  const today = istDate(Date.now());
  return asked && /^\d{4}-(0[1-9]|1[0-2])$/.test(asked) && asked <= today.slice(0, 7) ? asked : today.slice(0, 7);
}

export async function generateMetadata({ searchParams }: { searchParams: Promise<{ m?: string | string[] }> }): Promise<Metadata> {
  const m = pickMonth(one((await searchParams).m));
  // Browsers name a saved PDF after the title.
  return { title: `MNHA P&L report · ${monthName(m)}` };
}

interface UserReport {
  id: string;
  email: string;
  name: string | null;
  rec: AccountRecord;
  /** The month's stretches (those that end in it), oldest first. */
  month: Stretch[];
  monthProfit: number | null;
  /** Profit above the base, stretch by stretch, to the end of the month (or today). */
  tillDate: number | null;
  monthMoves: { out: number; in: number };
  unsettled: boolean;
}

async function load(month: string) {
  const now = Date.now();
  const today = istDate(now);
  const last = monthEnd(month) < today ? monthEnd(month) : today;
  const [users, byUser, moves, names] = await Promise.all([listUsers(), balanceRowsByUser(), listMoves(), kycNames()]);
  const reports: UserReport[] = [];
  let firstMonth = month;
  for (const u of users) {
    const rows = byUser.get(u.id);
    if (!rows?.length) continue;
    const mine = moves.filter((m) => m.userId === u.id);
    const rec = accountRecord(rows, mine, now);
    if (!rec.base) continue;
    const baseMonth = istDate(rec.base.at).slice(0, 7);
    if (baseMonth < firstMonth) firstMonth = baseMonth;
    const ended = rec.stretches.filter((s) => s.to <= last);
    const inMonth = ended.filter((s) => s.to.startsWith(month));
    const sum = (list: Stretch[]) => {
      const known = list.filter((s) => s.profit !== null);
      return known.length ? round2(known.reduce((t, s) => t + (s.profit as number), 0)) : null;
    };
    const monthMoves = { out: 0, in: 0 };
    for (const m of mine) if (m.date.startsWith(month)) monthMoves[m.kind === "out" ? "out" : "in"] += m.amount;
    reports.push({
      id: u.id,
      email: u.email,
      name: names.get(u.id) ?? null,
      rec,
      month: inMonth,
      monthProfit: sum(inMonth),
      tillDate: sum(ended),
      monthMoves: { out: round2(monthMoves.out), in: round2(monthMoves.in) },
      unsettled: inMonth.some((s) => !s.end?.settled),
    });
  }
  reports.sort((a, b) => (b.monthProfit ?? -Infinity) - (a.monthProfit ?? -Infinity) || a.email.localeCompare(b.email));
  // The months there is anything for, newest first.
  const months: string[] = [];
  for (let m = today.slice(0, 7); m >= firstMonth; ) {
    months.push(m);
    const y = Number(m.slice(0, 4));
    const mo = Number(m.slice(5, 7));
    m = mo === 1 ? `${y - 1}-12` : `${y}-${String(mo - 1).padStart(2, "0")}`;
  }
  const total = (pick: (r: UserReport) => number | null) => round2(reports.reduce((t, r) => t + (pick(r) ?? 0), 0));
  return {
    reports,
    months,
    last,
    made: now,
    totals: {
      monthProfit: total((r) => r.monthProfit),
      monthShare: total((r) => shareOf(r.monthProfit, OUR_SHARE_PCT)),
      monthAfter: total((r) => afterShare(r.monthProfit)),
      tillDate: total((r) => r.tillDate),
      tillShare: total((r) => shareOf(r.tillDate, OUR_SHARE_PCT)),
      tillAfter: total((r) => afterShare(r.tillDate)),
    },
  };
}

export default async function Page({ searchParams }: { searchParams: Promise<{ m?: string | string[] }> }) {
  await requireAdminPage();
  const month = pickMonth(one((await searchParams).m));
  const { reports, months, last, made, totals } = await load(month);
  const th = "px-2.5 py-2 font-medium";
  const td = "tnum px-2.5 py-2 text-right whitespace-nowrap";

  return (
    <main className="mx-auto max-w-[960px] px-4 py-8 sm:px-6 print:max-w-none print:px-0 print:py-0">
      {/* Print: force the light palette whatever the on-screen theme (browsers do not print backgrounds,
          so dark-theme text would come out white on white), and A4 pages. */}
      <style>{`@media print {
  :root, .dark, :root.dark {
    --c-bg: #fff; --c-surface: #fff; --c-surface-hover: #fff; --c-text: #15140f; --c-text-2: #4a463d; --c-text-3: #6e695e;
    --c-border: #d9d2c4; --c-border-strong: #15140f; --c-up: #2c6a47; --c-down: #b23a1c;
    color-scheme: light;
  }
  body { background: #fff }
  table { page-break-inside: auto }
  tr, .keep { page-break-inside: avoid }
}
@page { size: A4 landscape; margin: 12mm }`}</style>

      <div className="mb-5 flex flex-wrap items-center justify-between gap-3 print:hidden">
        <Link href="/admin/vivek" className="text-[13px] font-medium text-ink2 hover:text-ink">
          ← Users
        </Link>
        <div className="flex flex-wrap items-center gap-2">
          {/* A plain GET form keeps the page server-rendered. */}
          <form action="/admin/vivek/report" className="flex items-center gap-2">
            <select name="m" defaultValue={month} aria-label="Month" className="h-9 border border-line2 bg-surface px-2.5 text-[13px] text-ink">
              {months.map((m) => (
                <option key={m} value={m}>
                  {monthName(m)}
                </option>
              ))}
            </select>
            <button type="submit" className="h-9 border border-line2 px-3 text-[13px] text-ink hover:bg-surfaceh">
              Open
            </button>
          </form>
          <PrintButton label="Download PDF" />
        </div>
      </div>

      <div className="border border-line bg-surface p-6 print:border-0 print:p-0">
        <header className="flex flex-wrap items-end justify-between gap-3 border-b-2 border-ink pb-4">
          <div>
            <p className="font-mono text-[10.5px] tracking-[0.14em] text-ink3 uppercase">MNHA Financials · P&amp;L report</p>
            <h1 className="pub-display mt-1 text-[28px] leading-tight text-ink">{monthName(month)}</h1>
            <p className="mt-1 text-[13px] text-ink2">Till {LONG.format(noon(last))}</p>
          </div>
          <p className="text-[11.5px] text-ink3">Made {STAMP.format(new Date(made))} IST</p>
        </header>

        <div className="keep mt-5 grid gap-px border border-line bg-line sm:grid-cols-[120px_1fr_1fr_1fr]">
          <Row label="This month" before={totals.monthProfit} share={totals.monthShare} after={totals.monthAfter} />
          <Row label="Till date" before={totals.tillDate} share={totals.tillShare} after={totals.tillAfter} />
        </div>

        {reports.length === 0 ? (
          <p className="mt-8 text-center text-[13.5px] text-ink3">No account has a balance reading for this month.</p>
        ) : (
          <>
            <h2 className="mt-7 mb-2 text-[14px] font-semibold text-ink">By user</h2>
            <div className="overflow-x-auto print:overflow-visible">
              <table className="w-full min-w-[860px] border-collapse text-left text-[12.5px] print:min-w-0">
                <thead>
                  <tr className="font-mono text-[10px] tracking-[0.06em] text-ink3 uppercase">
                    <th className={th} rowSpan={2}>User</th>
                    <th className={`${th} text-right`} rowSpan={2}>Base capital</th>
                    <th className={`${th} border-l border-line text-center`} colSpan={3}>This month</th>
                    <th className={`${th} border-l border-line text-center`} colSpan={3}>Till date</th>
                  </tr>
                  <tr className="border-b border-ink font-mono text-[10px] tracking-[0.06em] text-ink3 uppercase">
                    <th className={`${th} border-l border-line text-right`}>Before {OUR_SHARE_PCT}%</th>
                    <th className={`${th} text-right`}>Our {OUR_SHARE_PCT}%</th>
                    <th className={`${th} text-right`}>After {OUR_SHARE_PCT}%</th>
                    <th className={`${th} border-l border-line text-right`}>Before {OUR_SHARE_PCT}%</th>
                    <th className={`${th} text-right`}>Our {OUR_SHARE_PCT}%</th>
                    <th className={`${th} text-right`}>After {OUR_SHARE_PCT}%</th>
                  </tr>
                </thead>
                <tbody>
                  {reports.map((r) => (
                    <tr key={r.id} className="border-b border-line align-top">
                      <td className="max-w-[220px] px-2.5 py-2">
                        <p className="truncate text-ink">{r.email}</p>
                        {r.name && <p className="truncate text-[11px] text-ink3">{r.name}</p>}
                        {r.unsettled && <p className="text-[10.5px] text-ink3">part of the month not settled yet</p>}
                      </td>
                      <td className={`${td} text-ink2`}>{rs(r.rec.base!.worth)}</td>
                      <Money v={r.monthProfit} cls={`${td} border-l border-line font-semibold`} signedTone />
                      <Money v={r.monthProfit !== null ? shareOf(r.monthProfit, OUR_SHARE_PCT) : null} cls={`${td} text-ink`} dashZero />
                      <Money v={afterShare(r.monthProfit)} cls={td} signedTone />
                      <Money v={r.tillDate} cls={`${td} border-l border-line font-semibold`} signedTone />
                      <Money v={r.tillDate !== null ? shareOf(r.tillDate, OUR_SHARE_PCT) : null} cls={`${td} text-ink`} dashZero />
                      <Money v={afterShare(r.tillDate)} cls={td} signedTone />
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="border-t-2 border-ink font-semibold">
                    <td className="px-2.5 py-2 text-ink">Total</td>
                    <td />
                    <Money v={totals.monthProfit} cls={`${td} border-l border-line`} signedTone />
                    <Money v={totals.monthShare} cls={`${td} text-ink`} />
                    <Money v={totals.monthAfter} cls={td} signedTone />
                    <Money v={totals.tillDate} cls={`${td} border-l border-line`} signedTone />
                    <Money v={totals.tillShare} cls={`${td} text-ink`} />
                    <Money v={totals.tillAfter} cls={td} signedTone />
                  </tr>
                </tfoot>
              </table>
            </div>

            {reports
              .filter((r) => r.month.length)
              .map((r) => (
                <section key={r.id} className="keep mt-7">
                  <h3 className="text-[13.5px] font-semibold text-ink">
                    {r.email}
                    {r.name && <span className="ml-2 text-[12px] font-normal text-ink3">{r.name}</span>}
                  </h3>
                  {(r.monthMoves.out > 0 || r.monthMoves.in > 0) && (
                    <p className="mt-0.5 text-[11.5px] text-ink3">
                      Kept apart this month: {r.monthMoves.out > 0 && `${rs(r.monthMoves.out)} taken out`}
                      {r.monthMoves.out > 0 && r.monthMoves.in > 0 && " · "}
                      {r.monthMoves.in > 0 && `${rs(r.monthMoves.in)} paid in`}
                    </p>
                  )}
                  <table className="mt-2 w-full border-collapse text-left text-[12px]">
                    <thead>
                      <tr className="border-b border-line font-mono text-[10px] tracking-[0.06em] text-ink3 uppercase">
                        <th className={th}>Day</th>
                        <th className={`${th} text-right`}>Start</th>
                        <th className={`${th} text-right`}>End</th>
                        <th className={`${th} text-right`}>Before {OUR_SHARE_PCT}%</th>
                        <th className={`${th} text-right`}>Our {OUR_SHARE_PCT}%</th>
                        <th className={`${th} text-right`}>After {OUR_SHARE_PCT}%</th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.month.map((s) => (
                        <tr key={s.start.at} className="border-b border-line">
                          <td className="px-2.5 py-1.5 whitespace-nowrap text-ink">
                            {stretchLabel(s)}
                            {s.end && !s.end.settled && <span className="ml-1.5 text-[10.5px] text-ink3">not settled</span>}
                          </td>
                          <td className={`${td} py-1.5 text-ink2`}>{rs(s.start.worth)}</td>
                          <td className={`${td} py-1.5 text-ink2`}>{s.end ? rs(s.end.worth) : "open"}</td>
                          <td className={`${td} py-1.5 font-semibold ${s.profit !== null ? tone(s.profit) : "text-ink3"}`}>{s.profit !== null ? signed(s.profit) : "—"}</td>
                          <td className={`${td} py-1.5 text-ink`}>{s.profit !== null && s.profit > 0 ? rs(shareOf(s.profit, OUR_SHARE_PCT)) : "—"}</td>
                          <Money v={afterShare(s.profit)} cls={`${td} py-1.5`} signedTone />
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </section>
              ))}
          </>
        )}

        <p className="mt-8 border-t border-line pt-3 text-[10.5px] leading-relaxed text-ink3">
          Figures are Groww&apos;s own (clear cash, margin in use, positions), read by MNHA every 15 minutes. A day&apos;s profit is
          the account&apos;s worth after Groww settles it, less its worth before. Money taken out or paid in is kept apart. Our share
          is {OUR_SHARE_PCT}% of profit; nothing on a loss. &quot;After {OUR_SHARE_PCT}%&quot; is the profit less our share. A stretch of days counts in the month it ends in. &quot;Not settled&quot;:
          before Groww&apos;s overnight settlement, so it can still move a little.
        </p>
      </div>
    </main>
  );
}

/** One summary line: the profit before our share, our share, and what is left after it. */
function Row({ label, before, share, after }: { label: string; before: number; share: number; after: number }) {
  return (
    <>
      <div className="flex items-center bg-surface px-4 py-3 text-[13px] font-semibold text-ink">{label}</div>
      <Fig label={`Profit before ${OUR_SHARE_PCT}%`} value={signed(before)} cls={tone(before)} />
      <Fig label={`Our ${OUR_SHARE_PCT}%`} value={rs(share)} />
      <Fig label={`After ${OUR_SHARE_PCT}%`} value={signed(after)} cls={tone(after)} />
    </>
  );
}

function Fig({ label, value, cls = "text-ink" }: { label: string; value: string; cls?: string }) {
  return (
    <div className="bg-surface px-4 py-3">
      <p className="font-mono text-[10px] tracking-[0.08em] text-ink3 uppercase">{label}</p>
      <p className={`tnum mt-1.5 text-[18px] leading-none font-semibold ${cls}`}>{value}</p>
    </div>
  );
}

/** One money cell: signed and coloured by sign, or plain; a dash when unknown (or zero, if asked). */
function Money({ v, cls, signedTone = false, dashZero = false }: { v: number | null; cls: string; signedTone?: boolean; dashZero?: boolean }) {
  if (v === null || (dashZero && v === 0)) return <td className={`${cls} text-ink3`}>—</td>;
  return <td className={`${cls} ${signedTone ? tone(v) : ""}`}>{signedTone ? signed(v) : rs(v)}</td>;
}
