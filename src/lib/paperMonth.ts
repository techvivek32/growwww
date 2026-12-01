import type { AllBooks, ManualTrade } from "@/lib/research";

/**
 * The paper books' figures for ONE calendar month (IST). The owner's request, 1 Dec 2026: "a new month has started:
 * leave out last month's figures and count from today, on the dashboard and everywhere".
 * Nothing is deleted. Every session and trade stays on record, and "All time" is still one click away. The headline
 * figures simply count the selected month, which is the current one by default.
 *
 * The rules are the research box's own (livex.all_books), restricted to the month's sessions:
 * - net and the per-book split count every closed trade of the month;
 * - sessions, winning days, the worst day and the largest fall count only finished days (today joins once Book A has
 *   settled it);
 * - the largest fall is measured from the month's own running peak, starting at ₹0 on its first day.
 */

export interface MonthBooks {
  /** YYYY-MM, or "all". */
  month: string;
  net_rs: number;
  book_a_rs: number;
  active_rs: number;
  manual_rs: number;
  sessions: number;
  today_open_day: boolean;
  active_trades: number;
  manual_trades: number;
  open_trades: number;
  win_rate: number | null;
  worst_day_rs: number | null;
  max_fall_rs: number | null;
  days: AllBooks["days"];
}

/** The IST month (YYYY-MM) of an instant. */
export function istMonth(ms: number = Date.now()): string {
  return new Date(ms + 19_800_000).toISOString().slice(0, 7);
}

/** The IST date (YYYY-MM-DD) of an instant. */
export function istDay(ms: number = Date.now()): string {
  return new Date(ms + 19_800_000).toISOString().slice(0, 10);
}

/** "December 2026" (or "All time"). */
export function monthLabel(m: string): string {
  if (m === "all") return "All time";
  return new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${m}-15T12:00:00Z`));
}

/** A valid ?m= value: YYYY-MM up to the current month, or "all"; anything else is the current month. */
export function pickMonth(asked: string | undefined, nowMs: number = Date.now()): string {
  const cur = istMonth(nowMs);
  if (asked === "all") return "all";
  return asked && /^\d{4}-(0[1-9]|1[0-2])$/.test(asked) && asked <= cur ? asked : cur;
}

const r2 = (x: number) => Math.round(x * 100) / 100;

/** The month's figures from the research box's all-books record and the paper trades (month "all": every day). */
export function monthBooks(ab: AllBooks, manual: ManualTrade[] | undefined, month: string, nowMs: number = Date.now()): MonthBooks {
  const today = istDay(nowMs);
  const inMonth = (iso: string) => month === "all" || iso.startsWith(month);
  const days = ab.days.filter((d) => inMonth(d.day));
  const openToday = !!ab.today_open_day && inMonth(today);
  const fin = days.filter((d) => !(openToday && d.day === today));
  let eq = 0;
  let peak = 0;
  let fall = 0;
  for (const d of fin) {
    eq += d.total;
    peak = Math.max(peak, eq);
    fall = Math.max(fall, peak - eq);
  }
  const closed = (manual ?? []).filter((m) => m.status === "closed" && m.net != null && inMonth(m.day));
  const sum = (k: "total" | "book_a" | "active" | "manual") => r2(days.reduce((t, d) => t + d[k], 0));
  return {
    month,
    net_rs: sum("total"),
    book_a_rs: sum("book_a"),
    active_rs: sum("active"),
    manual_rs: sum("manual"),
    sessions: fin.length,
    today_open_day: openToday && days.some((d) => d.day === today),
    active_trades: closed.filter((m) => m.book === "active").length,
    manual_trades: closed.filter((m) => m.book !== "active").length,
    open_trades: (manual ?? []).filter((m) => m.status === "open").length,
    win_rate: fin.length ? Math.round((fin.filter((d) => d.total > 0).length / fin.length) * 1000) / 1000 : null,
    worst_day_rs: fin.length ? r2(Math.min(...fin.map((d) => d.total))) : null,
    max_fall_rs: fin.length ? r2(fall) : null,
    days,
  };
}

/** The months that have any paper session or trade, newest first, the current month always included. */
export function monthsWithData(ab: AllBooks | undefined, extraIsoDays: string[], nowMs: number = Date.now()): string[] {
  const set = new Set<string>([istMonth(nowMs), ...(ab?.days ?? []).map((d) => d.day.slice(0, 7)), ...extraIsoDays.map((d) => d.slice(0, 7))]);
  return [...set].sort().reverse();
}
