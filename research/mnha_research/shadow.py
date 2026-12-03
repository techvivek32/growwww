"""SHADOW 09:20 decision snapshot (the owner's roadmap, Phase 1a): what Book A would decide LIVE, and what it could get.
NO ORDER, NO PAPER POSITION, NO WRITE TO THE LIVEX TABLES (the real-money executor's feed stays silent).

Each weekday (timer mnha-shadow, 09:10 IST):
  - builds the pre-open context (livex.prepare_ctx), waits for the 09:15-09:20 bar, and fetches the first bars live,
    exactly as livex.decide does;
  - scores the candidates and records the ranking, Book A's pick and its regime flags;
  - right after, takes a live quote of the top 10, with the full 5-level book. A short would sell at the bid, so the
    realistic entry is the bid, against the 09:20 close the backtest and the forward test assume. depth_impact walks the
    visible bids for a ₹5L short and gives its average fill, its cost against the mid in bps, and whether the visible
    depth even covers it.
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


def depth_impact(q: dict, value: float = 500_000.0, side: int = -1) -> dict:
    """What a market order of `value` rupees would fill at, walking the visible book: a short sells into the bids, a
    buy lifts the asks. Returns the filled share of the order, the average price, and its cost against the mid in bps.
    The visible book shows at most 5 levels; an order larger than them is marked, not extrapolated."""
    dep = q.get("depth") or {}
    bids = [(float(x.get("price") or 0), int(x.get("quantity") or 0)) for x in dep.get("buy") or []]
    asks = [(float(x.get("price") or 0), int(x.get("quantity") or 0)) for x in dep.get("sell") or []]
    levels = [lv for lv in (bids if side < 0 else asks) if lv[0] > 0 and lv[1] > 0]
    if not bids or not asks or not bids[0][0] or not asks[0][0] or not levels:
        return {"order_rs": value, "visible": False}
    mid = (bids[0][0] + asks[0][0]) / 2
    qty = int(value // mid)
    need, got, paid = qty, 0, 0.0
    for px, n in levels:
        take = min(need, n)
        got += take
        paid += take * px
        need -= take
        if need <= 0:
            break
    avg = paid / got if got else None
    return {"order_rs": value, "order_qty": qty, "visible": True, "filled_qty": got, "filled_pct": round(100 * got / qty, 1) if qty else None,
            "avg_px": round(avg, 4) if avg else None, "mid": round(mid, 4),
            "cost_vs_mid_bps": round((mid - avg) / mid * 1e4 * (1 if side < 0 else -1), 2) if avg else None,
            "beyond_visible_depth": need > 0}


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
        for r in top.itertuples():  # the top 10: the pick, the re-entry candidate and the ones behind them
            try:
                q = g.get("/v1/live-data/quote", {"exchange": "NSE", "segment": "CASH", "trading_symbol": r.symbol})
                quotes[r.symbol] = {**quote_fill(q, float(r.px_0920)), "short_5L": depth_impact(q, 500_000.0, -1),
                                    "depth": q.get("depth"), "volume": q.get("volume")}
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


SURVEY_VALUES = (100_000.0, 250_000.0, 500_000.0)


def survey(wait: bool = True) -> dict:
    """09:21 each weekday (timer mnha-survey): the visible 5-level book of every F&O stock, its spread, and the estimated
    fill of ₹1L / ₹2.5L / ₹5L market orders both ways. These are ESTIMATES from one moment's visible book: the book
    changes within seconds, hidden and new orders can fill more or less, and latency moves the price. They are not
    guaranteed executions. Writes data/shadow/survey-<date>.json."""
    from .daylists import universe

    now = time.time()
    date = day_to_date(live.today_ist(now))
    if date.weekday() >= 5:
        return {"day": date.isoformat(), "status": "weekend"}
    path = DIR / f"survey-{date.isoformat()}.json"
    if path.exists():
        return {"day": date.isoformat(), "status": "already recorded"}
    while wait and live.minute_ist() < 9 * 60 + 21.5:
        time.sleep(2)
    g = Groww()
    rows, errors = {}, 0
    for sym in universe():
        try:
            q = g.get("/v1/live-data/quote", {"exchange": "NSE", "segment": "CASH", "trading_symbol": sym})
        except Exception:  # noqa: BLE001
            errors += 1
            continue
        f = quote_fill(q, q.get("last_price") or 0)
        rows[sym] = {"at": _ist(time.time())[11:19], "ltp": f["ltp"], "bid": f["bid"], "ask": f["ask"], "spread_bps": f["spread_bps"],
                     "volume": q.get("volume"),
                     "short": {str(int(v)): depth_impact(q, v, -1) for v in SURVEY_VALUES},
                     "buy": {str(int(v)): depth_impact(q, v, 1) for v in SURVEY_VALUES}}
    rec = {"date": date.isoformat(), "stocks": len(rows), "errors": errors, "rows": rows,
           "note": "estimated from the visible book at one moment; not a guaranteed execution"}
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, default=str))
    tmp.replace(path)
    return {"date": rec["date"], "stocks": len(rows), "errors": errors}


def survey_report() -> dict:
    """Every survey day together, per order size and side: spread, the share of orders the visible book covers in full,
    the estimated fill's slippage against the mid (bps) and its average price, with the survey's timestamps. ESTIMATES
    from the visible book at one moment, not guaranteed executions. Writes data/shadow/survey_report.json."""
    files = sorted(DIR.glob("survey-*.json")) if DIR.exists() else []
    recs = []
    for f in files:
        r = json.loads(f.read_text())
        for sym, x in r["rows"].items():
            for side in ("short", "buy"):
                for size, im in (x.get(side) or {}).items():
                    recs.append({"date": r["date"], "at": x.get("at"), "symbol": sym, "side": side, "order_rs": int(size), "spread_bps": x.get("spread_bps"),
                                 "visible": bool(im.get("visible")), "covered": bool(im.get("visible")) and not im.get("beyond_visible_depth"),
                                 "filled_pct": im.get("filled_pct"), "avg_px": im.get("avg_px"), "mid": im.get("mid"), "slippage_bps": im.get("cost_vs_mid_bps")})
    import pandas as pd

    out: dict = {"note": "ESTIMATES from the visible 5-level book at one moment (09:21 IST); the book changes within seconds, hidden and new orders "
                         "can fill more or less, and latency moves the price. Not guaranteed executions.",
                 "days": len(files), "first": files[0].stem[7:] if files else None, "last": files[-1].stem[7:] if files else None}
    if not recs:
        return out
    df = pd.DataFrame(recs)
    out["timestamps"] = {"earliest": df["at"].min(), "latest": df["at"].max()}
    vis = df[df.visible]
    out["by_size"] = {}
    for (side, size), g in vis.groupby(["side", "order_rs"]):
        sl = g.slippage_bps.dropna()
        out["by_size"][f"{side} ₹{size:,}"] = {
            "quotes": int(len(g)), "visible_book_pct": round(100 * len(g) / max(1, len(df[(df.side == side) & (df.order_rs == size)])), 1),
            "fully_covered_by_visible_depth_pct": round(100 * float(g.covered.mean()), 1), "median_filled_pct": float(g.filled_pct.median()),
            "slippage_vs_mid_bps": {"median": round(float(sl.median()), 2), "mean": round(float(sl.mean()), 2), "p90": round(float(sl.quantile(0.9)), 2)} if len(sl) else None,
            "spread_bps": {"median": round(float(g.spread_bps.median()), 2), "p90": round(float(g.spread_bps.quantile(0.9)), 2)}}
    per = vis[(vis.side == "short") & (vis.order_rs == 500_000)].groupby("symbol").agg(days=("date", "nunique"), spread_bps=("spread_bps", "median"),
                                                                                        slippage_bps=("slippage_bps", "median"), covered_pct=("covered", "mean"))
    out["per_stock_short_5L"] = {k: {"days": int(r.days), "spread_bps": round(float(r.spread_bps), 2) if r.spread_bps == r.spread_bps else None,
                                     "slippage_bps": round(float(r.slippage_bps), 2) if r.slippage_bps == r.slippage_bps else None,
                                     "covered_pct": round(100 * float(r.covered_pct), 1)} for k, r in per.iterrows()}
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / "survey_report.json").write_text(json.dumps(out, indent=1, default=str))
    return out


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
        im = q.get("short_5L") or {}
        rows.append({"date": s["date"], "live_pick": s["pick"], "replay_pick": (fw or {}).get("book_a", {}).get("pick"),
                     "same_pick": None if fw is None else s["pick"] == fw["book_a"]["pick"],
                     "gap_vs_0920_bps": q.get("gap_vs_0920_bps"), "spread_bps": q.get("spread_bps"),
                     "impact_5L_bps": im.get("cost_vs_mid_bps"), "beyond_visible_depth": im.get("beyond_visible_depth")})
    both = [r for r in rows if r["same_pick"] is not None]
    gaps = [r["gap_vs_0920_bps"] for r in rows if r["gap_vs_0920_bps"] is not None]
    imps = [r["impact_5L_bps"] for r in rows if r.get("impact_5L_bps") is not None]
    out = {"days": len(rows), "compared_with_replay": len(both), "same_pick_pct": round(100 * sum(r["same_pick"] for r in both) / len(both), 1) if both else None,
           "entry_gap_bps": {"mean": round(float(np.mean(gaps)), 2), "median": round(float(np.median(gaps)), 2)} if gaps else None,
           "impact_5L_bps": {"mean": round(float(np.mean(imps)), 2), "median": round(float(np.median(imps)), 2)} if imps else None,
           "beyond_visible_depth_days": sum(1 for r in rows if r.get("beyond_visible_depth")),
           "modelled_slippage_bps": "max(3, half a tick)", "rows": rows}
    tmp = DIR / "report.json"
    DIR.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(out, indent=1, default=str))
    return out
