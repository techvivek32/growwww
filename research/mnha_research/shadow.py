"""SHADOW 09:20 decision snapshot (the owner's roadmap, Phase 1a): what Book A would decide LIVE, and what it could get.
NO ORDER, NO PAPER POSITION, NO WRITE TO THE LIVEX TABLES (the real-money executor's feed stays silent).

Each weekday (timer mnha-shadow, 09:10 IST):
  - builds the pre-open context (livex.prepare_ctx), waits for the 09:15-09:20 bar, and fetches the first bars live,
    exactly as livex.decide does;
  - scores the candidates and records the ranking, Book A's pick and its regime flags;
  - right after, takes a live quote of the top 3 (best bid / ask, LTP, last trade time). A short would sell at the bid,
    so the realistic entry is the bid, against the 09:20 close the backtest and the forward test assume.
Writes data/shadow/<date>.json. `report()` compares each day with the frozen forward test's replay of it (read-only):
  - how often the live pick differs from the replay's pick;
  - the real entry gap (the bid at 09:20 against the 09:20 close, in bps) against the modelled slippage.
This measures the forward test's known limitation without touching it: the frozen test's code and version are unchanged.
"""

from __future__ import annotations

import json
import time

import numpy as np

from . import config, live, livex
from .groww import Groww
from .validation import day_to_date

DIR = config.DATA / "shadow"


def _ist(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(at + config.IST_OFFSET_S))


def quote_fill(q: dict, ref: float) -> dict:
    """A short's realistic fill from a quote: the best bid, and its gap to the 09:20 close `ref` in bps (positive =
    worse than the close for a short)."""
    dep = q.get("depth") or {}
    bid = (dep.get("buy") or [{}])[0].get("price")
    ask = (dep.get("sell") or [{}])[0].get("price")
    ltp = q.get("last_price")
    fill = bid or ltp
    return {"bid": bid, "ask": ask, "ltp": ltp, "spread_bps": round((ask - bid) / ((ask + bid) / 2) * 1e4, 2) if bid and ask and ask > bid else None,
            "short_fill": fill, "gap_vs_0920_bps": round((ref - fill) / ref * 1e4, 2) if fill and ref else None,
            "last_trade_time": q.get("last_trade_time")}


def snapshot(wait: bool = True) -> dict:
    now = time.time()
    day = live.today_ist(now)
    date = day_to_date(day)
    if date.weekday() >= 5:
        return {"day": date.isoformat(), "status": "weekend"}
    out_path = DIR / f"{date.isoformat()}.json"
    if out_path.exists():
        return {"day": date.isoformat(), "status": "already recorded"}
    ctx = livex.prepare_ctx(day)
    models, d, syms, hab = ctx["models"], ctx["d"], ctx["syms"], ctx["hab"]
    while wait and live.minute_ist() < 9 * 60 + 20 + 2 / 60:
        time.sleep(1)
    bars, ready_at = {}, None
    for _ in range(40):
        got = live.fetch_today(syms + [config.BENCHMARK, "NIFTY"], date)
        bars = {s: fb for s, df_ in got.items() if (fb := live.first_bar(df_, day)) is not None}
        if len(bars) >= 0.8 * len(syms):
            ready_at = time.time()
            break
        if live.minute_ist() > 9 * 60 + 35 or not wait:
            break
        time.sleep(5)
    rec: dict = {"date": date.isoformat(), "candidates": len(syms), "bars": len(bars)}
    if ready_at is None:
        rec["status"] = "no session (holiday?)"
    else:
        bench = bars.pop(config.BENCHMARK, None)
        nf = livex.nifty_first(day, bars.pop("NIFTY", None))
        df = livex.full_features(d, day, bars, bench["o"] if bench else np.nan, hab, nf, models, panel_vs=ctx["panel_vs"])
        flags = livex.regime_flags(models, day, nf[1], float(df.m_first_up.iloc[0]))
        df = df.sort_values("score", kind="stable")
        top = df.head(10)
        g = Groww()
        quotes = {}
        for r in top.head(3).itertuples():
            try:
                quotes[r.symbol] = quote_fill(g.get("/v1/live-data/quote", {"exchange": "NSE", "segment": "CASH", "trading_symbol": r.symbol}), float(r.px_0920))
            except Exception as e:  # noqa: BLE001
                quotes[r.symbol] = {"error": str(e)[:160]}
        rec.update({"status": "decided", "decided_at": _ist(ready_at)[11:19], "quoted_at": _ist(time.time())[11:19], "rows": int(len(df)),
                    "pick": str(df.symbol.iloc[0]), "regime_flags": {k: (bool(v) if isinstance(v, (bool, np.bool_)) else v) for k, v in flags.items()},
                    "ranked": [{"symbol": r.symbol, "score": round(float(r.score), 4), "px_0920": float(r.px_0920)} for r in top.itertuples()],
                    "quotes": quotes})
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=1, default=str))
    tmp.replace(out_path)
    with open(DIR / "shadow.log", "a") as f:
        f.write(f"[{_ist(time.time())} IST] {date}: {rec['status']} pick {rec.get('pick')} quotes {json.dumps(rec.get('quotes', {}))[:300]}\n")
    return rec


def report() -> dict:
    """Live (shadow) against the frozen forward test's replay, for the days both have."""
    rows = []
    for p in sorted(DIR.glob("*.json")) if DIR.exists() else []:
        s = json.loads(p.read_text())
        if s.get("status") != "decided":
            continue
        f = config.DATA / "forward" / "days" / p.name
        fw = json.loads(f.read_text()) if f.exists() else None
        q = (s.get("quotes") or {}).get(s["pick"]) or {}
        rows.append({"date": s["date"], "live_pick": s["pick"], "replay_pick": (fw or {}).get("book_a", {}).get("pick"),
                     "same_pick": None if fw is None else s["pick"] == fw["book_a"]["pick"],
                     "gap_vs_0920_bps": q.get("gap_vs_0920_bps"), "spread_bps": q.get("spread_bps")})
    both = [r for r in rows if r["same_pick"] is not None]
    gaps = [r["gap_vs_0920_bps"] for r in rows if r["gap_vs_0920_bps"] is not None]
    out = {"days": len(rows), "compared_with_replay": len(both), "same_pick_pct": round(100 * sum(r["same_pick"] for r in both) / len(both), 1) if both else None,
           "entry_gap_bps": {"mean": round(float(np.mean(gaps)), 2), "median": round(float(np.median(gaps)), 2)} if gaps else None,
           "modelled_slippage_bps": "max(3, half a tick)", "rows": rows}
    tmp = DIR / "report.json"
    DIR.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(out, indent=1, default=str))
    return out
