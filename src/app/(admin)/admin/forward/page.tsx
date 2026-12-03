import type { Metadata } from "next";
import { requireAdminPage } from "@/lib/access";
import { Card, CardHead, Pill, StatTile } from "@/components/ui";
import { forwardReport } from "@/lib/research";

export const metadata: Metadata = { title: "Forward test · Admin · MNHA Financials" };
export const dynamic = "force-dynamic";

const inr = (v: number | undefined | null) => (v == null ? "—" : `${v < 0 ? "−" : ""}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`);
const th = "px-3 py-2 text-left font-mono text-[10.5px] tracking-[0.08em] text-ink3 uppercase";
const td = "px-3 py-2 text-[12.5px] text-ink align-top";

/**
 * The owner's approved forward test (3 Dec 2026): Book A only when NIFTY is in a down-trend, frozen rules in
 * research/forward/BOOKA_TREND_FORWARD_TEST.md. Observation only — no order, no paper position. Updated each weekday at 08:45.
 */
export default async function Page() {
  await requireAdminPage();
  const rep = await forwardReport();
  const s = rep?.summary;
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div>
        <p className="font-mono text-[10.5px] tracking-[0.08em] text-ink3 uppercase">Admin · Research</p>
        <h1 className="pub-display mt-1 text-[28px] leading-tight text-ink">Forward test: Book A in NIFTY down-trends</h1>
        <p className="mt-1 max-w-[80ch] text-[13px] leading-snug text-ink3">
          Frozen rules, observation only: nothing trades, on paper or for real. A session is eligible only when NIFTY&apos;s previous close is below its 20-day
          EMA and the 9-day EMA is below the 20-day. Book A then shorts its 09:20 pick (₹5 lakh, ₹5,000 stop, one re-entry, the market stop, a cover at 10:15
          on a strong market, 15:15), with the ₹7,500 day / ₹15,000 week / 8% drawdown limits. Each weekday at 08:45 the previous session is replayed and recorded.
          At least 6 months and 100 completed trades before any decision.
        </p>
      </div>
      {!rep || !s ? (
        <Card>
          <CardHead title="No forward sessions yet" sub="The first session observed is Friday 4 Dec 2026; it is recorded on the next weekday morning at 08:45." />
        </Card>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <StatTile label="Sessions observed" value={String(s.sessions)} sub={`${s.eligible_days} eligible · ${s.traded_days} traded · ${s.observation_months ?? 0} month(s)`} />
            <StatTile label="Completed trades" value={String(s.legs)} sub="need ≥ 100 and ≥ 6 months" />
            <StatTile label="Net after costs" value={inr(s.net_rs)} sub={s.legs ? `win ${s.win_rate_pct}% · expectancy ${inr(s.expectancy_rs)}` : "no trade yet"} tone={(s.net_rs ?? 0) > 0 ? "up" : (s.net_rs ?? 0) < 0 ? "down" : "neutral"} />
            <StatTile label="Profit factor" value={s.profit_factor == null ? "—" : String(s.profit_factor)} sub={s.profit_factor_ci95 ? `95%: ${s.profit_factor_ci95[0]}–${s.profit_factor_ci95[1]}` : "need > 1.30"} />
            <StatTile label="Max drawdown" value={s.max_drawdown_pct == null ? "—" : `${s.max_drawdown_pct}%`} sub={`within 8% · worst day ${inr(s.worst_day_rs)}`} />
          </div>
          <Card>
            <CardHead title="Approval criteria (all must pass at the end)" sub={`${rep.decision} · frozen version ${rep.version.rules} / ${rep.version.code} / ${rep.version.models} · updated ${rep.updated}`} />
            <ul className="grid gap-1.5 text-[12.5px] sm:grid-cols-2">
              {Object.entries(rep.checks).map(([k, v]) => (
                <li key={k} className="flex items-center gap-2">
                  <Pill tone={v ? "up" : "neutral"}>{v ? "PASS" : "not yet"}</Pill>
                  <span className="text-ink2">{k}</span>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-[12.5px] text-ink3">
              {s.legs
                ? `Expectancy 95% interval ${inr(s.expectancy_ci95_rs?.[0])} to ${inr(s.expectancy_ci95_rs?.[1])}, t = ${s.t_stat ?? "—"} · at 2× slippage ${inr(s.net_2x_slippage_rs)}, 3× ${inr(s.net_3x_slippage_rs)} · charges ${inr(s.charges_rs)}, slippage ${inr(s.slippage_rs)} · average MAE ${inr(s.avg_mae_rs)}, MFE ${inr(s.avg_mfe_rs)}. `
                : ""}
              Original Book A over the same sessions: {inr(s.original_book_a_net_rs)} (on eligible days only {inr(s.original_book_a_net_on_eligible_days_rs)}).
            </p>
          </Card>
          <Card pad={false}>
            <div className="p-4 pb-0 sm:p-5 sm:pb-0">
              <CardHead title="Every session" sub="Eligible or not, what the frozen rules did, and what original Book A did on the same day." />
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-t border-line">
                <thead>
                  <tr className="border-b border-line">
                    <th className={th}>Day</th>
                    <th className={th}>Eligible</th>
                    <th className={th}>What happened</th>
                    <th className={th}>Trades</th>
                    <th className={`${th} text-right`}>Net</th>
                    <th className={`${th} text-right`}>Drawdown</th>
                    <th className={`${th} text-right`}>Original Book A</th>
                  </tr>
                </thead>
                <tbody>
                  {[...rep.days].reverse().map((d) => (
                    <tr key={d.date} className="border-b border-line last:border-0">
                      <td className={td}>{d.date}</td>
                      <td className={td}><Pill tone={d.eligible ? "warn" : "neutral"}>{d.eligible ? "yes" : "no"}</Pill></td>
                      <td className={`${td} text-ink2`}>{d.status}{d.risk_events.length ? ` · ${d.risk_events.join(" · ")}` : ""}</td>
                      <td className={`${td} text-ink2`}>
                        {d.legs.length === 0
                          ? `pick ${d.pick} (not traded)`
                          : d.legs.map((l) => `SHORT ${l.symbol} ${l.entry.toFixed(2)} (${l.entry_time}) → ${l.exit.toFixed(2)} (${l.exit_time}, ${l.why}) net ${inr(l.net)} · charges ${inr(l.charges_rs)} · slippage ${inr(l.slippage_rs)} · MAE ${inr(l.mae_rs)} · MFE ${inr(l.mfe_rs)}`).join(" · ")}
                      </td>
                      <td className={`${td} tnum text-right font-semibold ${d.net > 0 ? "text-up" : d.net < 0 ? "text-down" : "text-ink3"}`}>{d.legs.length ? inr(d.net) : "—"}</td>
                      <td className={`${td} tnum text-right`}>{d.drawdown_pct}%</td>
                      <td className={`${td} tnum text-right text-ink2`}>{inr(d.original_net)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
