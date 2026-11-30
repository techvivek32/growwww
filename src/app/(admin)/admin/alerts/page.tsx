import type { Metadata } from "next";
import Link from "next/link";
import { requireAdminPage } from "@/lib/access";
import { PageHead, Card, Pill } from "@/components/ui";
import { listAlerts, tradeAlertsStatus, WATCH_LEVELS, type TradeAlert } from "@/lib/tradeAlerts";
import { getSettings } from "@/lib/liveTrading/store";
import { topGainersToday, type TopGainersDay, type TopGainerScan } from "@/lib/research";

export const metadata: Metadata = { title: "Stock alerts · Admin · MNHA Financials" };
export const dynamic = "force-dynamic";

const time = (ms: number) =>
  new Date(ms + 19_800_000).toISOString().slice(11, 19);

const pct = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x).toFixed(2)}%`;
const inr = (x: number) => `${x < 0 ? "−" : ""}₹${Math.abs(Math.round(x)).toLocaleString("en-IN")}`;

function ScanTable({ title, sc }: { title: string; sc: TopGainerScan }) {
  const rows = [...sc.gainers.map((r) => ({ ...r, side: "gainer" })), ...sc.losers.map((r) => ({ ...r, side: "loser" }))];
  return (
    <div className="min-w-0">
      <div className="mb-1.5 text-[12px] font-semibold text-ink2">
        {title} · {sc.at} · {sc.fresh} of {sc.quoted} priced today
      </div>
      <table className="w-full text-[12.5px]">
        <thead>
          <tr className="text-left text-ink3">
            <th className="py-1 font-medium">Stock</th>
            <th className="py-1 text-right font-medium">Gap</th>
            <th className="py-1 text-right font-medium">At scan</th>
            <th className="py-1 text-right font-medium">Price</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.side}-${r.symbol}`} className="border-t border-line">
              <td className="py-1 font-semibold text-ink">{r.symbol}</td>
              <td className={`tnum py-1 text-right ${r.gap_pct >= 0 ? "text-up" : "text-down"}`}>{pct(r.gap_pct)}</td>
              <td className={`tnum py-1 text-right ${r.now_pct >= 0 ? "text-up" : "text-down"}`}>{pct(r.now_pct)}</td>
              <td className="tnum py-1 text-right text-ink2">₹{r.price.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TopGainersCard({ tg }: { tg: TopGainersDay }) {
  const pre = tg.scans?.pre_open;
  const open = tg.scans?.open;
  const rp = tg.report;
  return (
    <Card className="mb-4">
      <div className="mb-1 text-[13.5px] font-semibold text-ink">Today&apos;s top gainers and losers (F&amp;O stocks)</div>
      <p className="mb-3 text-[12px] leading-relaxed text-ink3">
        {tg.verdict ?? "Information only: no trade is placed from this list."} Gap = the open (or, before 09:15, the auction price) against yesterday&apos;s close.
      </p>
      {tg.status && <p className="mb-3 text-[12.5px] text-ink2">{tg.status}</p>}
      <div className="grid gap-5 sm:grid-cols-2">
        {pre && <ScanTable title="Before the open" sc={pre} />}
        {open && <ScanTable title="At the open" sc={open} />}
      </div>
      {rp && (
        <div className="mt-4 border-t border-line pt-3">
          <div className="mb-1.5 text-[12px] font-semibold text-ink2">
            After-close report · {rp.at} · trades placed: {rp.trades_placed}
          </div>
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className="text-left text-ink3">
                <th className="py-1 font-medium">Rule (₹1 lakh a name, to 15:15, after charges)</th>
                <th className="py-1 text-right font-medium">Today, on paper</th>
                <th className="py-1 text-right font-medium">{rp.to_date ? `Since ${rp.to_date.since} (${rp.to_date.days} d)` : "To date"}</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(rp.rules).map(([k, v]) => {
                const td = rp.to_date?.rules[k];
                return (
                  <tr key={k} className="border-t border-line">
                    <td className="py-1 text-ink2">{v.rule}</td>
                    <td className={`tnum py-1 text-right ${v.net_rs >= 0 ? "text-up" : "text-down"}`}>{v.trades ? inr(v.net_rs) : "—"}</td>
                    <td className={`tnum py-1 text-right ${td && td.net_rs >= 0 ? "text-up" : "text-down"}`}>{td ? inr(td.net_rs) : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

const dayTitle = (iso: string) =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

export default async function Page() {
  await requireAdminPage();
  const [alerts, settings, tg] = await Promise.all([listAlerts(400), getSettings(), topGainersToday()]);
  const status = tradeAlertsStatus();
  const byDay = new Map<string, TradeAlert[]>();
  for (const a of alerts) byDay.set(a.date, [...(byDay.get(a.date) ?? []), a]);

  return (
    <div className="mx-auto max-w-4xl">
      <PageHead
        title="Stock alerts"
        sub={`Book A's signals (09:20 sell, market stop, 10:15 flip, 15:15 square-off), today's F&O top gainers and losers (09:09, 09:16, the after-close report) and watchlist moves of ${WATCH_LEVELS.join(", ")}% from yesterday's close, during the live market. Each one also reaches your notifications and phone. Alerts only: nothing on this page trades.`}
        right={
          <Pill tone={settings.mode === "live" ? "warn" : "neutral"}>
            Automatic trading {settings.mode === "live" ? "LIVE" : "OFF"}
          </Pill>
        }
      />
      {settings.mode === "live" && (
        <p className="mb-4 text-[12.5px] text-ink2">
          Automatic trading is still on, so Book A also trades by itself. For alerts only, turn it off on{" "}
          <Link href="/admin/live" className="font-semibold text-ink underline underline-offset-2">Live trading</Link>.
        </p>
      )}
      {tg && tg.date && (tg.scans || tg.report) && <TopGainersCard tg={tg} />}
      {status.lastError && <p className="mb-4 text-[12.5px] text-down">The alert loop&apos;s last check failed: {status.lastError}</p>}
      {alerts.length === 0 ? (
        <Card>
          <p className="text-[13px] text-ink2">No alerts yet. They start at 09:20 on the next trading day.</p>
        </Card>
      ) : (
        [...byDay.entries()].map(([day, xs]) => (
          <Card key={day} className="mb-4" pad={false}>
            <div className="border-b border-line px-5 py-3 text-[13px] font-semibold text-ink">{dayTitle(day)}</div>
            <ul>
              {xs.map((a) => (
                <li key={a.id} className="flex gap-4 border-b border-line px-5 py-3 last:border-0">
                  <span className="tnum w-[64px] shrink-0 pt-0.5 text-[12px] text-ink3">{time(a.at)}</span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Pill tone={a.tone}>{a.kind === "bookA" ? "Book A" : a.kind === "gainers" ? "Top gainers" : "Watchlist"}</Pill>
                      <span className="text-[13.5px] font-semibold text-ink">{a.title}</span>
                    </div>
                    <p className="mt-1 text-[12.5px] leading-relaxed text-ink2">{a.body}</p>
                  </div>
                </li>
              ))}
            </ul>
          </Card>
        ))
      )}
    </div>
  );
}
