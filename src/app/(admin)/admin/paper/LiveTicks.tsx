"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

interface Tick {
  book: string;
  leg: string;
  side: number;
  symbol: string;
  entry: number;
  qty: number;
  ltp: number | null;
  running_pnl: number | null;
  /** manual and active trades only: which of the symbol's trades this is */
  entry_time?: string | null;
}
interface Ticks {
  ok: boolean;
  at?: number;
  phase?: string;
  nifty?: number | null;
  items?: Tick[];
  running_total?: number;
  error?: string;
}

const inr = (v: number) => `${v < 0 ? "−" : "+"}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`;
const ist = (t: number) => new Date(t * 1000).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

/** Closes one open paper position at the live price, after a confirm; the strip drops the row on its next poll. */
function ExitButton({ it, onDone }: { it: Tick; onDone: (text: string, ok: boolean) => void }) {
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  async function exit() {
    const now = it.ltp == null ? "the live price" : `about ₹${it.ltp.toFixed(2)}${it.running_pnl == null ? "" : ` (${inr(it.running_pnl)} before charges)`}`;
    const after = it.book === "Book A" ? "\n\nBook A then takes no more trades today." : "";
    if (!window.confirm(`Exit ${it.side > 0 ? "BUY" : "SELL"} ${it.qty} ${it.symbol} now at ${now}?${after}\n\nPaper trade only: no real order is sent.`)) return;
    setState("busy");
    try {
      const [path, body] = it.book === "Book A"
        ? ["/api/admin/paper/book-a", { symbol: it.symbol }]
        : ["/api/admin/paper/manual", { action: "exit", symbol: it.symbol, entry_time: it.entry_time ?? undefined }];
      const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = (await r.json()) as { ok?: boolean; error?: string; trade?: { exit?: number; net?: number } };
      if (!r.ok || !j.ok) throw new Error(j.error ?? `failed (${r.status})`);
      setState("done");
      onDone(`${it.symbol} closed${j.trade?.exit == null ? "" : ` at ₹${j.trade.exit.toFixed(2)}`}${j.trade?.net == null ? "" : `: ${inr(j.trade.net)} after charges`}.`, true);
    } catch (e) {
      setState("idle");
      onDone(`${it.symbol} was not closed: ${e instanceof Error ? e.message : String(e)}`, false);
    }
  }
  return (
    <button type="button" onClick={exit} disabled={state !== "idle"} aria-label={`Exit ${it.symbol}`} className="rounded-md border border-down/50 bg-down/10 px-3 py-1.5 text-[12px] font-semibold text-down hover:bg-down/20 disabled:opacity-50">
      {state === "busy" ? "Exiting…" : state === "done" ? "Closed" : "Exit"}
    </button>
  );
}

/**
 * The live strip: every open paper position (Book A, Book B, manual) at the
 * live price, polled every second while the tab is visible, each with the
 * admin's Exit button. The rest of the page re-renders every 10 s so closed
 * trades and the tables catch up too.
 */
export default function LiveTicks({ every = 1000, pageEvery = 10000 }: { every?: number; pageEvery?: number }) {
  const router = useRouter();
  const [t, setT] = useState<Ticks | null>(null);
  const [stale, setStale] = useState(false);
  const [note, setNote] = useState<{ text: string; ok: boolean } | null>(null);
  const busy = useRef(false);
  useEffect(() => {
    let alive = true;
    const poll = async () => {
      if (busy.current || document.visibilityState !== "visible") return;
      busy.current = true;
      try {
        const r = await fetch("/api/admin/paper/ticks", { cache: "no-store" });
        const j = (await r.json()) as Ticks;
        if (alive) {
          setT(j);
          setStale(!j.ok);
        }
      } catch {
        if (alive) setStale(true);
      } finally {
        busy.current = false;
      }
    };
    void poll();
    const a = setInterval(poll, every);
    const b = setInterval(() => {
      if (document.visibilityState === "visible") router.refresh();
    }, pageEvery);
    return () => {
      alive = false;
      clearInterval(a);
      clearInterval(b);
    };
  }, [router, every, pageEvery]);
  const onDone = (text: string, ok: boolean) => {
    setNote({ text, ok });
    router.refresh();
  };
  // Book B is left off the strip at the admin's request (it still runs as a paper book; its legs are in the day logs)
  const items = (t?.items ?? []).filter((it) => it.book !== "Book B");
  // each book apart, with its own running figure: Book A, Active (auto), Manual (admin) — never one combined number
  const ORDER = ["Book A", "Active", "Manual"];
  const books = ORDER.filter((b) => items.some((it) => it.book === b)).concat([...new Set(items.map((it) => it.book))].filter((b) => !ORDER.includes(b)));
  return (
    <div className="rounded-xl border border-line bg-paper2 px-4 py-3">
      <span className="font-mono text-[10.5px] tracking-[0.08em] text-ink3 uppercase">
        <span className={`mr-1 inline-block h-1.5 w-1.5 rounded-full align-middle ${stale ? "bg-warn" : "bg-up"}`} />
        live · every {Math.round(every / 1000)} s{t?.at ? ` · ${ist(t.at)} IST` : ""}{t?.nifty ? ` · NIFTY ${t.nifty.toLocaleString("en-IN")}` : ""}{t?.phase ? ` · Book A: ${t.phase}` : ""}
      </span>
      {t?.error && <p className="mt-1 text-[12px] text-down">{t.error}</p>}
      {items.length === 0 ? (
        <p className="mt-1 text-[12.5px] text-ink3">No open paper position right now.</p>
      ) : (
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {books.map((b) => {
            const xs = items.filter((it) => it.book === b);
            const sub = xs.reduce((a, it) => a + (it.running_pnl ?? 0), 0);
            const label = b === "Active" ? "Active (auto)" : b === "Manual" ? "Manual (admin)" : b;
            return (
              <div key={b} className="rounded-md bg-paper px-3 py-2">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[12.5px] font-semibold text-ink">{label}</span>
                  <span className={`tnum text-[14px] font-semibold ${sub >= 0 ? "text-up" : "text-down"}`}>
                    {inr(sub)} <span className="text-[11px] font-normal text-ink3">running</span>
                  </span>
                </div>
                <ul className="mt-1 space-y-0.5">
                  {xs.map((it) => (
                    <li key={`${it.book}-${it.symbol}-${it.leg}-${it.entry_time ?? ""}`} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[12.5px]">
                      <span>
                        <span className={`font-semibold ${it.side > 0 ? "text-up" : "text-down"}`}>{it.side > 0 ? "BUY" : "SELL"}</span> {it.qty} {it.symbol}
                        <span className="text-ink3"> @ {it.entry.toFixed(2)}</span>
                      </span>
                      <span className="ml-auto flex items-center gap-3">
                        <span className="tnum text-right">
                          <span className="text-ink2">{it.ltp == null ? "—" : it.ltp.toFixed(2)}</span>{" "}
                          <span className={`font-semibold ${(it.running_pnl ?? 0) >= 0 ? "text-up" : "text-down"}`}>{it.running_pnl == null ? "—" : inr(it.running_pnl)}</span>
                        </span>
                        <ExitButton it={it} onDone={onDone} />
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
      {note && <p role="status" className={`mt-2 text-[12.5px] font-semibold ${note.ok ? "text-ink" : "text-down"}`}>{note.text}</p>}
      <p className="mt-2 text-[11px] text-ink3">Each book is a separate ₹5 lakh paper book; running figures are before charges. Exit closes the paper trade at the live price; it never sends a real order.</p>
    </div>
  );
}
