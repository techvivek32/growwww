import type { Metadata } from "next";
import type { ReactNode } from "react";
import { requireAdminPage } from "@/lib/access";
import { Card, PageHead, Pill } from "@/components/ui";
import AutoRefresh from "@/components/AutoRefresh";
import { checkAccounts, tradeMoney, type AccountCheck } from "@/lib/liveTrading/accounts";
import { ACTION_LABEL, getDay, getSettings, ordersOfDay, type DayNote, type LiveOrder } from "@/lib/liveTrading/store";
import { executorStatus } from "@/lib/liveTrading/executor";
import { istNow } from "@/lib/liveTrading/util";
import { listUsers } from "@/lib/users";
import { OWNER_ID } from "@/lib/auth";
import { liveCancelOrder, liveRefresh } from "./actions";
import { AccountList, LivePositions, ModeForm, OrderFlow, type AccountOption, type AccountRow } from "./LiveForms";

export const metadata: Metadata = { title: "Live trading · Admin · MNHA Financials" };
export const dynamic = "force-dynamic";

const IST = "Asia/Kolkata";
const HM = new Intl.DateTimeFormat("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: IST });
const HMS = new Intl.DateTimeFormat("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false, timeZone: IST });
const n = (v: number) => v.toLocaleString("en-IN");
const eyebrow = "font-mono text-[10.5px] tracking-[0.08em] text-ink3 uppercase";
const btnLine = "h-8 border border-line2 px-2.5 text-[12px] font-medium text-ink2 transition-colors hover:bg-surfaceh hover:text-ink";

type Tone = "up" | "down" | "warn" | "neutral";

function Section({ title, sub, right, children }: { title: string; sub?: ReactNode; right?: ReactNode; children: ReactNode }) {
  return (
    <Card pad={false}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0">
          <h2 className="pub-display text-[22px] leading-tight text-ink">{title}</h2>
          {sub && <p className="mt-1 max-w-3xl text-[12.5px] leading-relaxed text-ink3">{sub}</p>}
        </div>
        {right}
      </div>
      {children}
    </Card>
  );
}

/** A tool kept folded away until it is needed. */
function Fold({ title, sub, children }: { title: string; sub: string; children: ReactNode }) {
  return (
    <Card pad={false}>
      <details className="group">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4 hover:bg-surfaceh">
          <span className="min-w-0">
            <span className="pub-display block text-[20px] leading-tight text-ink">{title}</span>
            <span className="mt-0.5 block text-[12.5px] text-ink3">{sub}</span>
          </span>
          <span className="shrink-0 text-[18px] text-ink3 transition-transform group-open:rotate-45">+</span>
        </summary>
        <div className="border-t border-line px-5 py-4">{children}</div>
      </details>
    </Card>
  );
}

export default async function LiveTradingPage({ searchParams }: { searchParams: Promise<{ erase?: string }> }) {
  await requireAdminPage();
  const now = istNow();
  const settings = await getSettings();
  const [day, orders, read, users, sp] = await Promise.all([
    getDay(now.day, now.date),
    ordersOfDay(now.day),
    // A page never waits long on Groww: past 4 s the last reading stands in (see checkAccounts).
    checkAccounts(settings, { maxAgeMs: 60_000, budgetMs: 4_000 }).catch(() => null),
    listUsers(),
    searchParams,
  ]);
  const checks: AccountCheck[] = read ?? [];
  const exec = executorStatus();
  // Notes name accounts only by id ({{acct:<id>}}), never by email: named here, when shown.
  const labels = new Map<string, string>([[OWNER_ID, "House account"], ...users.map((u) => [u.id, u.email] as [string, string])]);
  const named = (text: string) => text.replace(/\{\{acct:([^}]+)\}\}/g, (_m, id: string) => labels.get(id) ?? "an erased account");
  const options: AccountOption[] = checks.map((c) => ({ id: c.id, label: c.label, group: c.group, free: c.funds?.free ?? null }));
  const tradingOff = process.env.TRADING_ENABLED === "false";
  const unsure = orders.filter((o) => o.state === "unknown" || o.state === "sending");
  const on = settings.mode === "live";
  const selected = read ? checks.filter((c) => !c.excluded).length : settings.selected.length;
  // Once the day's accounts are fixed (09:20), a tick changes the days after: say so where it matters.
  const inToday = (id: string) => day.accounts?.includes(id) ?? false;
  const rows: AccountRow[] = checks.map((c) => {
    const trading = !day.done.close && inToday(c.id);
    return {
      id: c.id,
      label: labels.get(c.id) ?? c.label,
      selected: !c.excluded,
      // While it trades, its free cash is partly held as margin: the figure fixed at 09:20 is what it trades with.
      money: trading ? (day.money?.[c.id] ?? null) : c.funds ? tradeMoney(c.funds) : null,
      notReady: trading && c.group === "low" ? null : c.notReady,
      trading,
      today:
        day.accounts === null || day.done.close
          ? null
          : trading && c.excluded
            ? "It was in today's trades: nothing new is opened there, and what is open is still closed by 15:15."
            : !trading && !c.excluded
              ? "Not in today's trades (fixed at 09:20): it starts with the next 09:20."
              : null,
    };
  });
  const ready = read ? rows.filter((r) => r.selected && (r.trading || !r.notReady)).length : selected;
  const alerts = day.notes.filter((x) => x.tone === "error" || x.tone === "warn");

  const problems: { text: string; tone: "down" | "warn" }[] = [];
  if (sp.erase === "held") problems.push({ tone: "down", text: "That account was NOT deleted: MNHA has a position or order open in it today. Close it with Exit below, or delete it after 15:35." });
  if (tradingOff) problems.push({ tone: "down", text: "Orders are switched off on this server (TRADING_ENABLED=false): nothing real can be sent." });
  if (!exec.started) problems.push({ tone: "down", text: "Automatic trading is not running on the server — restart the website." });
  if (exec.stalled) problems.push({ tone: "down", text: `Automatic trading is stuck (last run ${exec.lastTickAt ? HMS.format(new Date(exec.lastTickAt)) : "never"}) — restart the website, then check orders and positions.` });
  if (exec.research && !exec.research.ok) problems.push({ tone: "warn", text: `The research engine did not answer at ${HMS.format(new Date(exec.research.at))}: steps wait for it (the 15:15 close does not).` });
  if (unsure.length) problems.push({ tone: "warn", text: `${unsure.length} order${unsure.length === 1 ? "" : "s"} being checked with Groww — nothing is sent twice.` });
  if (problems.length && exec.lastError) problems.push({ tone: "warn", text: `Last error: ${exec.lastError}` });

  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <AutoRefresh seconds={20} />
      <PageHead
        title="Live trading"
        sub="Book A's trades, placed for real in the accounts you select."
        right={<Pill tone={on ? "up" : "neutral"}>{on ? "ON" : "OFF"}</Pill>}
      />

      {(problems.length > 0 || alerts.length > 0) && (
        <Card>
          {problems.length > 0 && (
            <ul className="space-y-1.5 text-[13px]">
              {problems.map((p, i) => (
                <li key={i} className={p.tone === "down" ? "text-down" : "text-warn"}>
                  {p.text}
                </li>
              ))}
            </ul>
          )}
          {alerts.length > 0 && (
            <div className={`max-h-52 overflow-y-auto ${problems.length ? "mt-3 border-t border-line pt-3" : ""}`}>
              <Notes notes={alerts} named={named} />
            </div>
          )}
        </Card>
      )}

      {/* 1. The switch */}
      <Card>
        <ModeForm on={on} selected={selected} ready={ready} />
      </Card>

      {/* 2. Which accounts it trades in */}
      <Section
        title="Accounts"
        sub={
          <>
            <strong className="text-ink">
              {read ? `${checks.length} connected · ` : ""}
              {selected} selected{read && selected > 0 ? ` · ${ready} ready` : ""}
            </strong>
            {" — "}tick the accounts that get the automatic trades. Each one trades with its own free cash, read again just before 09:20.
          </>
        }
        right={
          <form action={liveRefresh}>
            <button type="submit" className={btnLine}>
              Refresh
            </button>
          </form>
        }
      >
        {rows.length ? (
          <AccountList rows={rows} on={on} />
        ) : (
          <p className="px-5 py-6 text-[13px] text-ink3">{read ? "No account has Groww connected." : "The accounts could not be read just now. Press Refresh."}</p>
        )}
      </Section>

      {/* 3. Open positions, live */}
      <Section
        title="Open positions"
        sub="Every connected account, read from Groww every 2 seconds. Exit closes the real trade. An account whose 09:20 short you exit before 10:15 gets no 10:15 buy, the same as on paper."
      >
        <div className="px-5 py-4">
          <LivePositions />
        </div>
      </Section>

      {/* 4. Today's orders, with the day's log folded under them */}
      <Section title="Today's orders">
        <OrdersTable orders={orders} labels={labels} />
        {day.notes.length > 0 && (
          <details className="border-t border-line px-5 py-3">
            <summary className="cursor-pointer text-[12.5px] text-ink3 hover:text-ink">What the system did today ({day.notes.length})</summary>
            <div className="mt-2 max-h-72 overflow-y-auto">
              <Notes notes={day.notes} named={named} />
            </div>
          </details>
        )}
      </Section>

      {/* 5. A manual order, folded away */}
      <Fold title="Send an order yourself" sub="Buy or sell one share in the accounts you choose — preview first, then send.">
        <OrderFlow accounts={options} />
      </Fold>
    </div>
  );
}

/** Notes of the day, newest first. */
function Notes({ notes, named }: { notes: DayNote[]; named: (text: string) => string }) {
  return (
    <ul className="space-y-1 text-[12.5px]">
      {[...notes].reverse().map((x, i) => (
        <li key={i} className="flex gap-3">
          <span className="tnum shrink-0 text-ink3">{HM.format(new Date(x.at))}</span>
          <span className={x.tone === "error" ? "text-down" : x.tone === "warn" ? "text-warn" : "text-ink2"}>{named(x.text)}</span>
        </li>
      ))}
    </ul>
  );
}

/** What happened to an order, in plain words. */
function statusOf(o: LiveOrder): { text: string; tone: Tone } {
  const filled = o.filled ?? 0;
  const st = (o.status ?? "").toUpperCase();
  switch (o.state) {
    case "placed":
      if (!o.final) return { text: filled > 0 ? `Filling ${n(filled)}/${n(o.qty)}` : "Working", tone: "warn" };
      if (filled >= o.qty) return { text: "Filled", tone: "up" };
      if (filled > 0) return { text: `Part filled ${n(filled)}/${n(o.qty)}`, tone: "warn" };
      if (st.includes("REJECT") || st.includes("FAIL")) return { text: "Rejected", tone: "down" };
      if (st.includes("CANCEL")) return { text: "Cancelled", tone: "neutral" };
      return { text: "Not filled", tone: "neutral" };
    case "rejected":
      return { text: "Rejected", tone: "down" };
    case "refused":
      return { text: "Not sent", tone: "down" };
    case "not-sent":
      return { text: "Did not reach Groww", tone: "neutral" };
    case "unknown":
    case "sending":
      return { text: "Checking with Groww", tone: "warn" };
    default:
      return { text: "Practice (not sent)", tone: "neutral" };
  }
}

function OrdersTable({ orders, labels }: { orders: LiveOrder[]; labels: Map<string, string> }) {
  if (!orders.length) return <p className="px-5 py-6 text-center text-[13px] text-ink3">No orders today.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] border-collapse text-left">
        <thead>
          <tr className={`border-b border-line ${eyebrow}`}>
            <th className="px-4 py-3 font-medium">Time</th>
            <th className="px-4 py-3 font-medium">Account</th>
            <th className="px-4 py-3 font-medium">Order</th>
            <th className="px-4 py-3 font-medium">Status</th>
            <th className="px-4 py-3 text-right font-medium">Price ₹</th>
            <th className="px-4 py-3" />
          </tr>
        </thead>
        <tbody>
          {[...orders].reverse().map((o) => {
            const s = statusOf(o);
            const why = o.state === "rejected" || o.state === "refused" || s.tone === "down" ? o.message : null;
            return (
              <tr key={o.id} className="border-b border-line align-top last:border-0">
                <td className="tnum px-4 py-2.5 text-[12px] whitespace-nowrap text-ink2">{HM.format(new Date(o.at))}</td>
                <td className="max-w-[200px] truncate px-4 py-2.5 text-[12px] text-ink" title={labels.get(o.accountId) ?? o.accountId}>
                  {labels.get(o.accountId) ?? o.accountId}
                </td>
                <td className="px-4 py-2.5 text-[12.5px]">
                  <span className="tnum whitespace-nowrap">
                    <span className={o.side === "BUY" ? "font-semibold text-up" : "font-semibold text-down"}>{o.side}</span> {n(o.qty)} {o.symbol}
                  </span>
                  <span className="block text-[11px] text-ink3">
                    {o.source === "admin" ? "by you" : ACTION_LABEL[o.action]}
                    {o.type === "LIMIT" && o.price != null ? ` · limit ₹${o.price}` : ""}
                  </span>
                </td>
                <td className="px-4 py-2.5">
                  <Pill tone={s.tone}>{s.text}</Pill>
                  {why && <span className="mt-1 block max-w-[260px] text-[11px] text-ink3">{why}</span>}
                </td>
                <td className="tnum px-4 py-2.5 text-right text-[12px] text-ink2">{o.avg != null ? o.avg.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "—"}</td>
                <td className="px-4 py-2.5 text-right">
                  {o.mode === "live" && o.state === "placed" && !o.final && o.orderId ? (
                    <form action={liveCancelOrder}>
                      <input type="hidden" name="id" value={o.id} />
                      <button type="submit" className={btnLine} title="Ask Groww to cancel what is left of this order">
                        Cancel
                      </button>
                    </form>
                  ) : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
