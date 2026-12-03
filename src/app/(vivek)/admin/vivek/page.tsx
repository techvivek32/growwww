import type { Metadata } from "next";
import Link from "next/link";
import { requireAdminPage } from "@/lib/access";
import { Card, Pill } from "@/components/ui";
import { listUsers } from "@/lib/users";
import { orderStatsByUser } from "@/lib/ledger";
import { kycNames } from "@/lib/kyc";
import { accountRecord, balanceRowsByUser, OUR_SHARE_PCT, stretchDues, stretchKey, stretchLabel } from "@/lib/balances";
import { listMoves } from "@/lib/moneyMoves";
import { collectionCc, listSent } from "@/lib/collectionMail";
import SendMailButton from "./SendMailButton";
import RefreshButton from "./RefreshButton";

export const metadata: Metadata = { title: "Vivek · MNHA Financials" };
export const dynamic = "force-dynamic";

/**
 * The owner's own page (/admin/vivek, opened by its address, not from the menu): every user in short,
 * filtered into those whose Groww account has traded through MNHA and those whose has not.
 *
 * A page of its own: it sits outside the (admin) route group, so it has none of the console's header
 * or sidebar (the owner asked for nothing but the list). Its URL is still under /admin, so the proxy
 * lets only the admin login in, and requireAdminPage() below checks again.
 *
 * "Traded" means Groww accepted at least one order MNHA sent into that account (the user's own, the
 * admin's, or the strategy's), from MNHA's order log. It is the same test as the dashboard's "Placed ≥1
 * order" step, over every user; the funnel also needs a signed agreement and a connected Groww, so its
 * number can be lower. A rejected order is not a trade. An "unknown" one (the send did not complete, so
 * Groww may or may not have it) is not counted either, but is shown, so the owner can check it in Groww.
 * Fills and money live at Groww.
 *
 * Under the list, "Today collection": what to collect from each user, which is 40% of their profit
 * above the base capital (the owner's rule, 30 Nov 2026), by day, by month or in all. The profit is
 * worked out in lib/balanceDays; each user's own page shows how.
 */

type Show = "all" | "traded" | "not-traded";
type View = "daily" | "monthly" | "all";

/** Our share of the profit above the base capital. */
const OUR_PCT = OUR_SHARE_PCT;

const IST = "Asia/Kolkata";
const DAY = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "2-digit", timeZone: IST });
const DAY_TIME = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: IST });

const FILTERS: { key: Show; label: string }[] = [
  { key: "all", label: "All" },
  { key: "traded", label: "Traded" },
  { key: "not-traded", label: "Not traded" },
];
const VIEWS: { key: View; label: string }[] = [
  { key: "daily", label: "Daily" },
  { key: "monthly", label: "Monthly" },
  { key: "all", label: "All" },
];
/** The page's address with both choices kept. */
const href = (show: Show, view: View) => {
  const q = new URLSearchParams();
  if (show !== "all") q.set("show", show);
  if (view !== "daily") q.set("c", view);
  const s = q.toString();
  return s ? `/admin/vivek?${s}` : "/admin/vivek";
};

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);
const rs = (n: number) => `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const signed = (n: number) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${rs(Math.abs(n))}`;
const tone = (n: number) => (n > 0 ? "text-up" : n < 0 ? "text-down" : "text-ink2");
const round2 = (n: number) => Math.round(n * 100) / 100;
const noon = (iso: string) => new Date(`${iso}T12:00:00+05:30`);
const MONTH = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: "Asia/Kolkata" });
const SENT_AT = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });

interface CollectRow {
  key: string;
  /** The day(s) or the month; empty in the "all" view. */
  label: string;
  userId: string;
  email: string;
  profit: number | null;
  share: number;
  /** false: part of it is not settled by Groww yet, or a position is still open. */
  settled: boolean;
  base?: number;
  worth?: number;
  /** For the order: the last day, or the month. */
  sortKey: string;
  /** Daily rows: when a payment request for this row last went (formatted), or null. */
  sentAt?: string | null;
  /** Money taken out in it, and the part of that from the base capital (made good before we share). */
  takenOut?: number;
  capitalOut?: number;
}

/** What to collect from each user, in the chosen view. Read and worked out once, at request time. */
async function collection(users: { id: string; email: string }[], view: View): Promise<CollectRow[]> {
  const now = Date.now();
  const [byUser, moves, sent] = await Promise.all([balanceRowsByUser(), listMoves(), listSent()]);
  const lastSent = new Map<string, number>();
  for (const m of sent) lastSent.set(m.key, Math.max(lastSent.get(m.key) ?? 0, m.at));
  const out: CollectRow[] = [];
  for (const u of users) {
    const rows = byUser.get(u.id);
    if (!rows?.length) continue;
    const rec = accountRecord(rows, moves.filter((m) => m.userId === u.id), now);
    if (!rec.base) continue;
    // A loss, or money taken out of the base capital, is first made good; only what goes above it is
    // shared. Money taken out of profit already shared is not a loss (lib/balanceDays).
    const dues = stretchDues(rec.stretches, OUR_PCT);
    if (view === "all") {
      out.push({
        key: u.id,
        label: "",
        userId: u.id,
        email: u.email,
        profit: rec.profit,
        share: round2(dues.reduce((t, d) => t + d, 0)),
        settled: !rec.openNow && Boolean(rec.latest?.settled),
        base: rec.base.worth,
        worth: rec.latest?.worth,
        sortKey: "",
        takenOut: rec.takenOut,
        capitalOut: round2(rec.stretches.reduce((t, s) => t + s.capitalOut, 0)),
      });
    } else if (view === "daily") {
      for (const [i, s] of rec.stretches.entries()) {
        const key = stretchKey(u.id, s);
        const at = lastSent.get(key);
        out.push({
          key,
          label: stretchLabel(s),
          userId: u.id,
          email: u.email,
          profit: s.profit,
          share: dues[i],
          settled: Boolean(s.end?.settled),
          sortKey: s.to,
          sentAt: at ? SENT_AT.format(new Date(at)) : null,
          takenOut: s.takenOut,
          capitalOut: s.capitalOut,
        });
      }
    } else {
      const months = new Map<string, { profit: number; due: number; settled: boolean; any: boolean; takenOut: number; capitalOut: number }>();
      for (const [i, s] of rec.stretches.entries()) {
        const m = s.to.slice(0, 7);
        const cur = months.get(m) ?? { profit: 0, due: 0, settled: true, any: false, takenOut: 0, capitalOut: 0 };
        cur.due = round2(cur.due + dues[i]);
        cur.takenOut = round2(cur.takenOut + s.takenOut);
        cur.capitalOut = round2(cur.capitalOut + s.capitalOut);
        if (s.profit !== null) {
          cur.profit = round2(cur.profit + s.profit);
          cur.any = true;
        }
        cur.settled = cur.settled && Boolean(s.end?.settled);
        months.set(m, cur);
      }
      for (const [m, v] of months) {
        const profit = v.any ? v.profit : null;
        out.push({ key: `${u.id}:${m}`, label: MONTH.format(noon(`${m}-15`)), userId: u.id, email: u.email, profit, share: v.due, settled: v.settled, sortKey: m, takenOut: v.takenOut, capitalOut: v.capitalOut });
      }
    }
  }
  return out.sort((a, b) => (view === "all" ? b.share - a.share : a.sortKey < b.sortKey ? 1 : a.sortKey > b.sortKey ? -1 : 0) || a.email.localeCompare(b.email));
}

export default async function Page({ searchParams }: { searchParams: Promise<{ show?: string | string[]; c?: string | string[] }> }) {
  await requireAdminPage();
  const params = await searchParams;
  const asked = one(params.show);
  const show: Show = asked === "traded" || asked === "not-traded" ? asked : "all";
  const askedView = one(params.c);
  const view: View = askedView === "monthly" || askedView === "all" ? askedView : "daily";

  const [users, stats, nameFor] = await Promise.all([listUsers(), orderStatsByUser({ strict: true }), kycNames()]);
  const collect = await collection(users, view);
  const totalShare = round2(collect.reduce((t, r) => t + r.share, 0));
  const cc = collectionCc();

  const rows = users
    .map((u) => {
      const s = stats.get(u.id);
      const placed = s?.placed ?? 0;
      return {
        id: u.id,
        email: u.email,
        name: nameFor.get(u.id) ?? null,
        joined: u.createdAt,
        groww: u.hasBroker,
        placed,
        rejected: s?.rejected ?? 0,
        unknown: s?.unknown ?? 0,
        lastAt: s?.lastAt ?? null,
        traded: placed > 0,
      };
    })
    // Latest order first; users with no order after them, newest sign-up first.
    .sort((a, b) => (b.lastAt ?? 0) - (a.lastAt ?? 0) || b.joined - a.joined);

  const count: Record<Show, number> = {
    all: rows.length,
    traded: rows.filter((r) => r.traded).length,
    "not-traded": rows.filter((r) => !r.traded).length,
  };
  const shown = show === "all" ? rows : rows.filter((r) => (show === "traded" ? r.traded : !r.traded));

  return (
    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-10">
      <h1 className="pub-display mb-6 text-[34px] leading-none text-ink sm:text-[40px]">Users</h1>

      <nav aria-label="Filter users" className="mb-5 flex flex-wrap items-center gap-2">
        {FILTERS.map((f) => {
          const on = f.key === show;
          return (
            <Link
              key={f.key}
              href={href(f.key, view)}
              aria-current={on ? "page" : undefined}
              className={`inline-flex h-9 items-center border px-3.5 text-[13px] font-medium transition-colors ${
                on ? "border-brand bg-brand text-onbrand" : "border-line text-ink2 hover:bg-surfaceh hover:text-ink"
              }`}
            >
              {f.label}
              <span className={`tnum ml-2 font-mono text-[11px] ${on ? "opacity-70" : "text-ink3"}`}>{count[f.key]}</span>
            </Link>
          );
        })}
      </nav>

      <Card pad={false}>
        {shown.length === 0 ? (
          <p className="px-5 py-10 text-center text-[13.5px] text-ink3">
            {rows.length === 0 ? "No users yet." : show === "traded" ? "No user has traded yet." : "Every user has traded."}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] border-collapse text-left">
              <thead>
                <tr className="border-b border-line font-mono text-[10.5px] tracking-[0.08em] text-ink3 uppercase">
                  <th className="w-10 px-4 py-3 font-medium">#</th>
                  <th className="px-4 py-3 font-medium">User</th>
                  <th className="px-4 py-3 font-medium">Trade</th>
                  <th className="px-4 py-3 font-medium">Groww</th>
                  <th className="px-4 py-3 font-medium">Joined</th>
                  <th className="px-4 py-3 font-medium">Last order (IST)</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r, i) => {
                  const counts = [
                    r.placed > 0 && { text: `${r.placed} placed`, tone: "text-ink2", title: undefined },
                    r.rejected > 0 && { text: `${r.rejected} rejected`, tone: "text-warn", title: undefined },
                    r.unknown > 0 && {
                      text: `${r.unknown} unconfirmed`,
                      tone: "text-warn",
                      title: "The send did not complete, so Groww may or may not have these orders: check them in Groww.",
                    },
                  ].filter((c): c is { text: string; tone: string; title: string | undefined } => Boolean(c));
                  return (
                    <tr key={r.id} className="border-b border-line transition-colors last:border-0 hover:bg-surfaceh">
                      <td className="tnum px-4 py-2.5 align-top text-[12px] text-ink3">{i + 1}</td>
                      <td className="max-w-[260px] px-4 py-2.5 align-top">
                        <Link
                          href={`/admin/vivek/${encodeURIComponent(r.id)}`}
                          className="block truncate text-[13px] font-medium text-ink underline decoration-line2 underline-offset-4 hover:decoration-ink"
                          title={`${r.email}: open day-by-day P&L`}
                        >
                          {r.email}
                        </Link>
                        {r.name && <p className="truncate text-[11.5px] text-ink3" title={r.name}>{r.name}</p>}
                      </td>
                      <td className="px-4 py-2.5 align-top whitespace-nowrap">
                        {r.traded ? (
                          <Pill tone="up">
                            <span title="Groww accepted at least one order MNHA sent into this account. Accepted is not always filled: fills are in Groww.">Traded</span>
                          </Pill>
                        ) : (
                          <Pill tone="neutral">Not traded</Pill>
                        )}
                        {counts.length > 0 && (
                          <p className="tnum mt-1 text-[11.5px]">
                            {counts.map((c, k) => (
                              <span key={c.text} className={`${c.tone} ${k ? "ml-2" : ""}`} title={c.title}>
                                {c.text}
                              </span>
                            ))}
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-2.5 align-top whitespace-nowrap">
                        {r.groww ? <Pill tone="up">Connected</Pill> : <Pill tone="neutral">Not connected</Pill>}
                      </td>
                      <td className="tnum px-4 py-2.5 align-top text-[12px] whitespace-nowrap text-ink2">{DAY.format(new Date(r.joined))}</td>
                      <td className="tnum px-4 py-2.5 align-top text-[12px] whitespace-nowrap text-ink2">{r.lastAt ? DAY_TIME.format(new Date(r.lastAt)) : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <section aria-labelledby="collection" className="mt-10">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 id="collection" className="pub-display mb-1 text-[28px] leading-none text-ink sm:text-[32px]">
              Today collection
            </h2>
            <p className="text-[13px] text-ink3">
              What to collect: {OUR_PCT}% of what each account makes above its base capital. A loss, or money taken out of the base capital, is made good first; money
              taken out of profit already shared is not a loss.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Link href="/admin/vivek/bill" className="inline-flex h-9 items-center border border-line2 px-3.5 text-[13px] font-medium text-ink transition-colors hover:bg-surfaceh">
              Bill PDF
            </Link>
            <Link href="/admin/vivek/report" className="inline-flex h-9 items-center border border-line2 px-3.5 text-[13px] font-medium text-ink transition-colors hover:bg-surfaceh">
              Monthly report
            </Link>
            <RefreshButton />
          </div>
        </div>
        <nav aria-label="Collection view" className="mb-5 flex flex-wrap items-center gap-2">
          {VIEWS.map((v) => {
            const on = v.key === view;
            return (
              <Link
                key={v.key}
                href={href(show, v.key)}
                aria-current={on ? "page" : undefined}
                className={`inline-flex h-9 items-center border px-3.5 text-[13px] font-medium transition-colors ${
                  on ? "border-brand bg-brand text-onbrand" : "border-line text-ink2 hover:bg-surfaceh hover:text-ink"
                }`}
              >
                {v.label}
              </Link>
            );
          })}
        </nav>
        <Card pad={false}>
          {collect.length === 0 ? (
            <p className="px-5 py-10 text-center text-[13.5px] text-ink3">Nothing yet: no account has a balance reading to count from.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] border-collapse text-left">
                <thead>
                  <tr className="border-b border-line font-mono text-[10.5px] tracking-[0.08em] text-ink3 uppercase">
                    {view !== "all" && <th className="px-4 py-3 font-medium">{view === "daily" ? "Day" : "Month"}</th>}
                    <th className="px-4 py-3 font-medium">User</th>
                    {view === "all" && <th className="px-4 py-3 text-right font-medium">Base</th>}
                    {view === "all" && <th className="px-4 py-3 text-right font-medium">Worth now</th>}
                    <th className="px-4 py-3 text-right font-medium">{view === "all" ? "Above base" : "Profit"}</th>
                    <th className="px-4 py-3 text-right font-medium">Collect ({OUR_PCT}%)</th>
                    {view === "daily" && <th className="px-4 py-3 text-right font-medium">Mail</th>}
                  </tr>
                </thead>
                <tbody>
                  {collect.map((r) => (
                    <tr key={r.key} className="border-b border-line align-top">
                      {view !== "all" && <td className="px-4 py-2.5 text-[12.5px] whitespace-nowrap text-ink">{r.label}</td>}
                      <td className="max-w-[240px] px-4 py-2.5">
                        <Link href={`/admin/vivek/${encodeURIComponent(r.userId)}`} className="block truncate text-[13px] text-ink underline decoration-line2 underline-offset-4 hover:decoration-ink" title={r.email}>
                          {r.email}
                        </Link>
                      </td>
                      {view === "all" && <td className="tnum px-4 py-2.5 text-right text-[12.5px] whitespace-nowrap text-ink2">{r.base !== undefined ? rs(r.base) : "—"}</td>}
                      {view === "all" && <td className="tnum px-4 py-2.5 text-right text-[12.5px] whitespace-nowrap text-ink2">{r.worth !== undefined ? rs(r.worth) : "—"}</td>}
                      <td className="tnum px-4 py-2.5 text-right whitespace-nowrap">
                        {r.profit !== null ? <span className={`text-[13px] font-semibold ${tone(r.profit)}`}>{signed(r.profit)}</span> : <span className="text-[12px] text-ink3">Position open</span>}
                        {!r.settled && r.profit !== null && <p className="mt-0.5 text-[11px] text-ink3">not settled yet</p>}
                        {r.takenOut ? (
                          <p className="mt-0.5 text-[11px] text-ink3">
                            {rs(r.takenOut)} taken out{r.capitalOut ? `, ${rs(r.capitalOut)} of it from the base capital` : ""}
                          </p>
                        ) : null}
                      </td>
                      <td className="tnum px-4 py-2.5 text-right text-[13px] font-semibold whitespace-nowrap text-ink">{r.share > 0 ? rs(r.share) : "—"}</td>
                      {view === "daily" && (
                        <td className="px-4 py-2 text-right whitespace-nowrap">
                          {r.share > 0 ? (
                            <SendMailButton userId={r.userId} rowKey={r.key} email={r.email} cc={cc} amount={rs(r.share)} settled={r.settled} sentAt={r.sentAt ?? null} />
                          ) : (
                            <span className="text-[12px] text-ink3">—</span>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="bg-surfaceh">
                    <td colSpan={view === "all" ? 4 : 3} className="px-4 py-3 text-[12.5px] font-semibold text-ink">
                      Total to collect
                    </td>
                    <td className="tnum px-4 py-3 text-right text-[14px] font-semibold text-ink">{rs(totalShare)}</td>
                    {view === "daily" && <td />}
                  </tr>
                </tfoot>
              </table>
            </div>
          )}
        </Card>
      </section>
    </main>
  );
}
