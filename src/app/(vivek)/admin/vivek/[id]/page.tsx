import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { requireAdminPage } from "@/lib/access";
import { isReservedId } from "@/lib/auth";
import { Card } from "@/components/ui";
import { listUsers } from "@/lib/users";
import { kycNames } from "@/lib/kyc";
import { accountRecord, balanceRows, istDate, OUR_SHARE_PCT, stretchDues, stretchLabel, type Point } from "@/lib/balances";
import { listMoves } from "@/lib/moneyMoves";
import { vivekRemoveMove } from "../actions";
import MoveForm from "./MoveForm";

export const metadata: Metadata = { title: "User · Vivek · MNHA Financials" };
export const dynamic = "force-dynamic";

/**
 * One user's money, opened from /admin/vivek. Everything comes from Groww's own figures, read every
 * quarter hour by lib/balances and worked out in lib/balanceDays.
 *  - On one side: the base capital, the account's worth now, money taken out or paid in, the profit
 *    above the base, and our 40% of it (the owner's rule, 30 Nov 2026).
 *  - Day by day: the profit of each trading day. The days run together while a position stays open
 *    across them.
 *  - The money moves: withdrawals and deposits, which the owner records here, because Groww's API does
 *    not report them.
 */

/** Our share of the profit above the base capital. */
const OUR_PCT = OUR_SHARE_PCT;

const IST = "Asia/Kolkata";
const DAY_YR = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "2-digit", timeZone: IST });
const DAY_TIME = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: IST });

const rs = (n: number) => `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const signed = (n: number) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${rs(Math.abs(n))}`;
const tone = (n: number) => (n > 0 ? "text-up" : n < 0 ? "text-down" : "text-ink2");
/** A date `YYYY-MM-DD`, read at noon IST so no zone can move it to another day. */
const noon = (iso: string) => new Date(`${iso}T12:00:00+05:30`);
const span = stretchLabel;
const when = (p: Point) => `${DAY_TIME.format(new Date(p.at))}${p.settled ? "" : " · not settled yet"}`;

async function load(userId: string) {
  const user = (await listUsers()).find((u) => u.id === userId);
  if (!user || isReservedId(user.id)) return null;
  const now = Date.now();
  const [rows, moves, names] = await Promise.all([balanceRows(user.id), listMoves(user.id), kycNames()]);
  return {
    user,
    name: names.get(user.id) ?? null,
    rec: accountRecord(rows, moves, now),
    moves,
    linked: rows.find((r) => r.why === "linked") ?? null,
    hasRows: rows.length > 0,
    today: istDate(now),
  };
}

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  await requireAdminPage();
  const { id } = await params;
  const data = await load(id);
  if (!data) notFound();
  const { user, name, rec, moves, linked, hasRows, today } = data;
  // A loss, or money taken out of the base capital, is first made good; only what goes above it is shared.
  // Money taken out of profit already shared is not a loss (lib/balanceDays).
  const dueList = stretchDues(rec.stretches, OUR_PCT);
  const dueOf = new Map(rec.stretches.map((s, i) => [s, dueList[i]]));
  const totalDue = Math.round(dueList.reduce((t, d) => t + d, 0) * 100) / 100;
  const stretches = [...rec.stretches].reverse();

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-10">
      <Link href="/admin/vivek" className="text-[13px] font-medium text-ink2 hover:text-ink">
        ← Users
      </Link>
      <h1 className="pub-display mt-3 text-[28px] leading-tight break-all text-ink sm:text-[34px]">{user.email}</h1>
      {name && <p className="mt-1 text-[13px] text-ink3">{name}</p>}

      {!user.hasBroker && !hasRows ? (
        <Card className="mt-6">
          <p className="text-[13.5px] text-ink2">Groww is not connected, so there is no balance to read.</p>
        </Card>
      ) : (
        <div className="mt-6 grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_300px]">
          {/* The side figures: first on a phone, on the right on a wide screen. */}
          <aside className="lg:order-2">
            <Card>
              <Fig label="Base capital">
                {rec.base ? (
                  <>
                    <p className="tnum text-[20px] font-semibold text-ink">{rs(rec.base.worth)}</p>
                    <p className="mt-0.5 text-[11.5px] leading-snug text-ink3">
                      {linked && linked.at === rec.base.at ? `When linked · ${DAY_TIME.format(new Date(rec.base.at))}` : `First reading · ${DAY_TIME.format(new Date(rec.base.at))}`}
                      {!linked && user.brokerConnectedAt ? `. Linked ${DAY_YR.format(new Date(user.brokerConnectedAt))}, before MNHA kept balances.` : ""}
                    </p>
                  </>
                ) : (
                  <p className="text-[13px] text-ink3">No reading yet</p>
                )}
              </Fig>
              <Fig label="Worth now">
                {rec.latest ? (
                  <>
                    <p className="tnum text-[20px] font-semibold text-ink">{rs(rec.latest.worth)}</p>
                    <p className="mt-0.5 text-[11.5px] leading-snug text-ink3">
                      {when(rec.latest)}
                      {rec.openNow && ". A position is open now: this is the last worth read with nothing open."}
                    </p>
                  </>
                ) : (
                  <p className="text-[13px] text-ink3">{rec.openNow ? "A position is open: read once it is closed." : "No reading yet"}</p>
                )}
              </Fig>
              {(rec.takenOut > 0 || rec.paidIn > 0) && (
                <Fig label="Money moves">
                  {rec.takenOut > 0 && <p className="tnum text-[14px] text-ink">Taken out {rs(rec.takenOut)}</p>}
                  {rec.paidIn > 0 && <p className="tnum text-[14px] text-ink">Paid in {rs(rec.paidIn)}</p>}
                  <p className="mt-0.5 text-[11.5px] text-ink3">
                    Money paid in is not profit. Money taken out comes first out of profit already shared, and that is not a loss; what it takes from the base capital
                    is made good before we share again.
                  </p>
                </Fig>
              )}
              <Fig label="Profit above base">
                <p className={`tnum text-[22px] font-semibold ${rec.profit !== null ? tone(rec.profit) : "text-ink3"}`}>{rec.profit !== null ? signed(rec.profit) : "—"}</p>
              </Fig>
              <Fig label={`Our ${OUR_PCT}%`} last>
                <p className="tnum text-[22px] font-semibold text-ink">{rec.profit !== null ? rs(totalDue) : "—"}</p>
              </Fig>
            </Card>
          </aside>

          <div className="grid min-w-0 gap-5 lg:order-1">
            <Card pad={false}>
              <h2 className="border-b border-line px-5 py-3.5 text-[14px] font-semibold text-ink">Day by day</h2>
              {stretches.length === 0 ? (
                <p className="px-5 py-10 text-center text-[13.5px] text-ink3">
                  {rec.base ? "Nothing to show yet: the first trading day after the base reading is not over." : "No reading yet. MNHA reads Groww every 15 minutes."}
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[560px] border-collapse text-left">
                    <thead>
                      <tr className="border-b border-line font-mono text-[10.5px] tracking-[0.08em] text-ink3 uppercase">
                        <th className="px-4 py-3 font-medium">Day</th>
                        <th className="px-4 py-3 text-right font-medium">Start</th>
                        <th className="px-4 py-3 text-right font-medium">End</th>
                        <th className="px-4 py-3 text-right font-medium">Profit</th>
                        <th className="px-4 py-3 text-right font-medium">Our {OUR_PCT}%</th>
                      </tr>
                    </thead>
                    <tbody>
                      {stretches.map((s) => (
                        <tr key={`${s.from}-${s.start.at}`} className="border-b border-line align-top last:border-0">
                          <td className="px-4 py-2.5 text-[12.5px] whitespace-nowrap text-ink">
                            {span(s)}
                            {s.to === today && <span className="ml-1.5 text-[11px] text-ink3">today</span>}
                            {s.from !== s.to && <p className="mt-0.5 text-[11px] text-ink3">a position stayed open</p>}
                          </td>
                          <td className="tnum px-4 py-2.5 text-right text-[12.5px] whitespace-nowrap text-ink2">{rs(s.start.worth)}</td>
                          <td className="tnum px-4 py-2.5 text-right text-[12.5px] whitespace-nowrap text-ink2">
                            {s.end ? rs(s.end.worth) : <span className="text-[11.5px] text-ink3">Position open</span>}
                            {s.end && !s.end.settled && <p className="mt-0.5 text-[11px] text-ink3">not settled yet</p>}
                          </td>
                          <td className="tnum px-4 py-2.5 text-right whitespace-nowrap">
                            {s.profit !== null ? <span className={`text-[13px] font-semibold ${tone(s.profit)}`}>{signed(s.profit)}</span> : <span className="text-[12.5px] text-ink3">—</span>}
                            {(s.takenOut > 0 || s.paidIn > 0) && (
                              <p className="mt-0.5 text-[11px] text-ink3">
                                {s.takenOut > 0 && `${rs(s.takenOut)} taken out`}
                                {s.capitalOut > 0 && `, ${rs(s.capitalOut)} of it from the base capital (made good first)`}
                                {s.takenOut > 0 && s.paidIn > 0 && " · "}
                                {s.paidIn > 0 && `${rs(s.paidIn)} paid in (not profit)`}
                              </p>
                            )}
                          </td>
                          <td className="tnum px-4 py-2.5 text-right text-[12.5px] whitespace-nowrap text-ink">{dueOf.get(s) ? rs(dueOf.get(s) as number) : "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <Card>
              <h2 className="text-[14px] font-semibold text-ink">Money taken out or paid in</h2>
              <p className="mt-1 mb-4 text-[12px] leading-relaxed text-ink3">
                Groww does not tell MNHA about withdrawals or deposits. Add them here, so they are never counted as a loss or as profit.
              </p>
              {moves.length > 0 && (
                <ul className="mb-4 divide-y divide-line border-y border-line">
                  {[...moves].reverse().map((m) => (
                    <li key={m.id} className="flex items-center gap-3 py-2.5">
                      <span className="tnum w-[92px] shrink-0 text-[12.5px] text-ink2">{DAY_YR.format(noon(m.date))}</span>
                      <span className={`tnum shrink-0 text-[13px] font-semibold ${m.kind === "out" ? "text-down" : "text-up"}`}>
                        {m.kind === "out" ? "Taken out" : "Paid in"} {rs(m.amount)}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-[12px] text-ink3" title={m.note}>
                        {m.note}
                      </span>
                      <form action={vivekRemoveMove}>
                        <input type="hidden" name="id" value={m.id} />
                        <input type="hidden" name="userId" value={user.id} />
                        <button type="submit" className="text-[12px] text-ink3 underline underline-offset-2 hover:text-down">
                          Remove
                        </button>
                      </form>
                    </li>
                  ))}
                </ul>
              )}
              <MoveForm userId={user.id} today={today} />
            </Card>
          </div>
        </div>
      )}
    </main>
  );
}

/** One figure in the side card, with a hairline under all but the last. */
function Fig({ label, children, last = false }: { label: string; children: React.ReactNode; last?: boolean }) {
  return (
    <div className={last ? "" : "mb-4 border-b border-line pb-4"}>
      <p className="mb-1.5 font-mono text-[10.5px] tracking-[0.08em] text-ink3 uppercase">{label}</p>
      {children}
    </div>
  );
}
