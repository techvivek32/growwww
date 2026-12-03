"""FORWARD TEST (observation only: no order, no paper position): Book A only when NIFTY is in a down-trend.

The rules are FROZEN in research/forward/BOOKA_TREND_FORWARD_TEST.md (approved by the owner on 3 Dec 2026). The version of
every record is the sha256 of that file, of this module, and of the 2026 model file.

Each weekday at 08:45 IST (timer mnha-forward), every completed session since the start that is not yet recorded is
replayed from STORED data. The 08:10 live-prepare has ingested the previous session's bars by then. Days are processed in
order, and one that fails stops the run, so equity stays in day order; the next morning retries. Writes, under
data/forward/:
  days/<date>.json   every session's full record (eligible or not, the pick, the legs, the risk events, the original Book A)
  legs.csv           every simulated leg
  state.json         equity, peak, the week's P&L, a suspension, the last day done
  report.json / report.md   the cumulative report
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, lab, live
from . import daytrade as dtm
from . import livex
from .costs import trade_costs
from .series import load_frame
from .sessions import ist_day
from .validation import day_to_date

DIR = config.DATA / "forward"
START = (dt.date(2026, 12, 4) - dt.date(1970, 1, 1)).days
MODEL_YEAR = 2026
CAPITAL = 500_000.0
SIZE = 500_000.0
STOP_RS = 5_000.0
DAY_LIMIT, WEEK_LIMIT, DD_LIMIT, MAX_LEGS = 7_500.0, 15_000.0, 0.08, 3
FLIP_BAR, EXIT_BAR, MSTOP, FLIP_THR = livex.FLIP_BAR, livex.EXIT_BAR, livex.MSTOP, livex.FLIP_THR
WHY = {0: "15:15", 1: "₹5,000 stop", 5: "market stop", 6: "10:15 cover"}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else "missing"


def version() -> dict:
    rules = Path(__file__).resolve().parents[1] / "forward" / "BOOKA_TREND_FORWARD_TEST.md"
    return {"rules": _sha(rules), "code": _sha(Path(__file__).resolve()), "models": _sha(livex.model_path(MODEL_YEAR))}


def slip(px: float, day: int) -> float:
    return max(lab.SLIP_BPS / 1e4, 0.5 * float(lab.tick_size(np.array([px]), np.array([day]))[0]) / px)


def bar_time(b: int) -> str:
    m = 555 + 5 * (b + 1)
    return f"{m // 60:02d}:{m % 60:02d}"


# ------------------------------------------------------------------ 1. eligibility
def nifty_trend(day: int, closes: pd.Series | None = None) -> dict:
    """close(D−1) < EMA20(D−1) and EMA9(D−1) < EMA20(D−1), from NIFTY's daily closes before `day`."""
    if closes is None:
        f = load_frame("NIFTY", 1440)
        closes = f.assign(d=ist_day(f.time.to_numpy(dtype=np.int64))).groupby("d").close.last()
    s = closes[closes.index < day]
    if len(s) < 40:
        return {"eligible": False, "why": "not enough NIFTY history"}
    e9 = float(s.ewm(span=9, adjust=False).mean().iloc[-1])
    e20 = float(s.ewm(span=20, adjust=False).mean().iloc[-1])
    c = float(s.iloc[-1])
    r20 = float(s.iloc[-1] / s.iloc[-21] - 1) if len(s) > 21 else None
    vol20 = float(s.pct_change().iloc[-20:].std(ddof=1)) if len(s) > 21 else None
    return {"eligible": bool(c < e20 and e9 < e20), "nifty_prev_close": round(c, 2), "ema9": round(e9, 2), "ema20": round(e20, 2),
            "nifty_r20": None if r20 is None else round(r20, 5), "nifty_vol20": None if vol20 is None else round(vol20, 5)}


# ------------------------------------------------------------------ 2. Book A's decision (livex.replay's steps)
def context(day: int, models: dict) -> dict:
    """The day's candidates ranked by Book A's score (lowest first), their bar paths, the regime flags, as livex.replay."""
    d = dtm.load()
    p = d["p"]
    keep = p.days < day
    t = int(np.searchsorted(p.days, day))
    if t >= len(p.days) or p.days[t] != day:
        raise RuntimeError(f"no daily bar stored for {day_to_date(day)}")
    opens_full = {s: float(p.O[t, j]) for j, s in enumerate(p.symbols) if np.isfinite(p.O[t, j])}
    bench_open = float(p.bench_o[t])
    d = {**d, "p": type(p)(p.days[keep], p.symbols, p.O[keep], p.H[keep], p.L[keep], p.C[keep], p.V[keep], p.bench_o[keep], p.bench_c[keep], p.actions),
         "deliv": d["deliv"][keep], "oi": {k: v[keep] for k, v in d["oi"].items()}}
    syms = live.candidates(d, day)
    hab = livex.habits(syms, day)
    bars, P = {}, {}
    for s in syms + ["NIFTY"]:
        x = load_frame(s, 5)
        if x is None or not len(x):
            continue
        fb = live.first_bar(x, day)
        if fb is not None:
            bars[s] = fb
        if s != "NIFTY":
            a = live.paths(x, day)
            if a is not None:
                P[s] = a
    nf = livex.nifty_first(day, bars.pop("NIFTY", None))
    opens = {s: v for s, v in opens_full.items() if s in bars}
    df = livex.full_features(d, day, bars, bench_open, hab, nf, models, opens=opens)
    flags = livex.regime_flags(models, day, nf[1], float(df.m_first_up.iloc[0]))
    df = df.sort_values("score", kind="stable")
    P = {s: a for s, a in P.items() if s in set(df.symbol)}
    if len(P) < live.MIN_ROWS:
        raise RuntimeError(f"only {len(P)} full sessions of bars for {day_to_date(day)}")
    return {"ranked": [s for s in df.symbol if s in P], "df": df, "P": P, "flags": flags}


# ------------------------------------------------------------------ 3. the frozen trade
def mae_mfe(a: np.ndarray, side: int, e: float, eb: int, xb: int, qty: int) -> tuple[float, float]:
    """₹ maximum adverse and favourable excursion between the bar after entry and the exit bar."""
    if xb <= eb:
        return 0.0, 0.0
    hi, lo = float(a[1, eb + 1:xb + 1].max()), float(a[2, eb + 1:xb + 1].min())
    adverse = (hi - e) if side < 0 else (e - lo)
    favour = (e - lo) if side < 0 else (hi - e)
    return round(max(adverse, 0.0) * qty, 2), round(max(favour, 0.0) * qty, 2)


def leg(day: int, a: np.ndarray, sym: str, side: int, raw_in: float, eb: int, xb: int, mkt: np.ndarray, mstop: float, name: str) -> dict:
    s0 = slip(raw_in, day)
    e = raw_in * (1 + side * s0)
    qty = math.floor(SIZE / e)
    stop = livex.rstop_frac(e, STOP_RS)
    x, xbar, why = live._walk_live(a[0], a[1], a[2], a[3], side, e, eb, xb, stop, s0, mkt, mstop)
    if xbar == xb and why == 0 and xb == FLIP_BAR:
        why = 6
    raw_out = x / (1 - side * s0)  # the price before the exit's slippage
    gross_raw = (raw_out - raw_in) * qty * side
    slip_rs = (abs(e - raw_in) + abs(x - raw_out)) * qty
    costs = float(trade_costs(np.array([qty * e]), np.array([qty * x]), np.array([side]), np.array([day]), True)[0])
    mae, mfe = mae_mfe(a, side, e, eb, xbar, qty)
    return {"leg": name, "symbol": sym, "side": side, "qty": qty, "entry": round(e, 4), "entry_bar": eb, "entry_time": bar_time(eb),
            "exit": round(x, 4), "exit_bar": int(xbar), "exit_time": bar_time(int(xbar)), "why": WHY.get(int(why), str(why)),
            "gross_raw": round(gross_raw, 2), "slippage_rs": round(slip_rs, 2), "charges_rs": round(costs, 2),
            "net": round(gross_raw - slip_rs - costs, 2), "mae_rs": mae, "mfe_rs": mfe}


def simulate(day: int, ctx: dict, state: dict) -> dict:
    """The frozen rules on an ELIGIBLE, unsuspended day: legs and the risk events."""
    P, ranked = ctx["P"], ctx["ranked"]
    R = np.stack([P[s][3] / P[s][3, 0] - 1 for s in P])
    mkt = R.mean(axis=0)
    do, _top, med = livex.flip_decision(P)
    xb = FLIP_BAR if do else EXIT_BAR
    out = {"cover_1015": bool(do), "median_since_open_1015": round(float(med), 5), "legs": [], "risk_events": []}
    pick = ranked[0]
    L1 = leg(day, P[pick], pick, -1, float(P[pick][3, 0]), 0, xb, mkt, MSTOP, "short")
    out["legs"].append(L1)
    day_pl = L1["net"]
    if L1["why"] == "₹5,000 stop" and L1["exit_bar"] < xb and len(ranked) > 1:
        nb = L1["exit_bar"]
        if mkt[nb] > 0:
            out["risk_events"].append(f"no re-entry: the average stock is up since 09:20 at {bar_time(nb)}")
        elif day_pl <= -DAY_LIMIT:
            out["risk_events"].append(f"no re-entry: the day's loss reached ₹{DAY_LIMIT:,.0f}")
        else:
            nxt = ranked[1]
            out["legs"].append(leg(day, P[nxt], nxt, -1, float(P[nxt][3, nb]), nb, xb, mkt, MSTOP, "reentry_short"))
    return out


def original(day: int, ctx: dict) -> dict:
    """Original Book A (as tested: ₹5L, no ₹ stop, flip long, no trend filter, no risk engine)."""
    legs = livex.price_day(day, ctx["ranked"][0], bool(ctx["flags"]["skip"]), ctx["P"])
    return {"skip": bool(ctx["flags"]["skip"]), "net": round(sum(L["net"] for L in legs), 2),
            "legs": [{"leg": L["leg"], "symbol": L["symbol"], "net": round(L["net"], 2), "why": livex.WHY.get(L["why"], L["why"])} for L in legs]}


# ------------------------------------------------------------------ state, records
def _load_state() -> dict:
    p = DIR / "state.json"
    if p.exists():
        return json.loads(p.read_text())
    return {"equity": CAPITAL, "peak": CAPITAL, "week": None, "week_pl": 0.0, "suspended_month": None, "last_day": None}


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    tmp.replace(path)


LEG_FIELDS = ["date", "leg", "symbol", "side", "qty", "entry", "entry_time", "exit", "exit_time", "why", "gross_raw", "slippage_rs",
              "charges_rs", "net", "mae_rs", "mfe_rs", "pick_gap920", "pick_first_relvol"]


def run_day(day: int, state: dict, models: dict, closes: pd.Series) -> dict:
    date = day_to_date(day)
    iso = date.isocalendar()
    wk, mo = f"{iso[0]}-W{iso[1]:02d}", date.strftime("%Y-%m")
    if state["week"] != wk:
        state["week"], state["week_pl"] = wk, 0.0
    if state["suspended_month"] and state["suspended_month"] != mo:
        state["suspended_month"], state["peak"] = None, state["equity"]
    rec = {"date": date.isoformat(), "version": version(), "trend": nifty_trend(day, closes), "status": None, "legs": [], "risk_events": []}
    ctx = context(day, models)
    pick = ctx["ranked"][0]
    row = ctx["df"][ctx["df"].symbol == pick].iloc[0]
    rec["book_a"] = {"pick": pick, "score": round(float(row.score), 4), "next": ctx["ranked"][1] if len(ctx["ranked"]) > 1 else None,
                     "regime_flags": {k: (bool(v) if isinstance(v, (bool, np.bool_)) else v) for k, v in ctx["flags"].items()},
                     "pick_gap920": round(float(row.gap920), 5) if "gap920" in row and pd.notna(row.gap920) else None,
                     "pick_first_relvol": round(float(row.first_relvol), 3) if "first_relvol" in row and pd.notna(row.first_relvol) else None}
    rec["original_book_a"] = original(day, ctx)
    if not rec["trend"]["eligible"]:
        rec["status"] = "not eligible (NIFTY not in a down-trend)"
    elif ctx["flags"]["skip"]:
        rec["status"] = "eligible, skipped: Book A's own regime skip"
    elif state["suspended_month"]:
        rec["status"] = f"eligible, skipped: suspended for {state['suspended_month']} (8% below the peak)"
    elif state["week_pl"] <= -WEEK_LIMIT:
        rec["status"] = f"eligible, skipped: the week's loss reached ₹{WEEK_LIMIT:,.0f}"
    else:
        sim = simulate(day, ctx, state)
        rec.update({"status": "traded", "legs": sim["legs"], "risk_events": sim["risk_events"], "cover_1015": sim["cover_1015"]})
    net = round(sum(L["net"] for L in rec["legs"]), 2)
    state["equity"] = round(state["equity"] + net, 2)
    state["week_pl"] = round(state["week_pl"] + net, 2)
    state["peak"] = max(state["peak"], state["equity"])
    dd = 1 - state["equity"] / state["peak"]
    if dd >= DD_LIMIT and not state["suspended_month"]:
        state["suspended_month"] = mo
        rec["risk_events"].append(f"8% below the peak: suspended for the rest of {mo}")
    rec.update({"net": net, "equity": state["equity"], "peak": state["peak"], "drawdown_pct": round(dd * 100, 2)})
    state["last_day"] = day
    _write(DIR / "days" / f"{date.isoformat()}.json", rec)
    if rec["legs"]:
        p = DIR / "legs.csv"
        new = not p.exists()
        with open(p, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=LEG_FIELDS, extrasaction="ignore")
            if new:
                w.writeheader()
            for L in rec["legs"]:
                w.writerow({**L, "date": date.isoformat(), "pick_gap920": rec["book_a"]["pick_gap920"], "pick_first_relvol": rec["book_a"]["pick_first_relvol"]})
    return rec


def sessions_to_do(state: dict) -> list[int]:
    p = dtm.load()["p"]
    today = live.today_ist()
    last = state["last_day"] or (START - 1)
    return [int(d) for d in p.days if START <= d < today and d > last]


def run() -> dict:
    """Process every completed session not yet recorded, in order; then rebuild the report."""
    DIR.mkdir(parents=True, exist_ok=True)
    state = _load_state()
    todo = sessions_to_do(state)
    models = livex.load_models(MODEL_YEAR)
    f = load_frame("NIFTY", 1440)
    closes = f.assign(d=ist_day(f.time.to_numpy(dtype=np.int64))).groupby("d").close.last()
    done, error = [], None
    for d in todo:
        try:
            rec = run_day(d, state, models, closes)
            _write(DIR / "state.json", state)
            done.append({"date": rec["date"], "status": rec["status"], "net": rec["net"]})
        except Exception as e:  # noqa: BLE001  stop here; the next run retries this day first
            error = f"{day_to_date(d)}: {e}"
            break
    rep = report()
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(time.time() + config.IST_OFFSET_S))} IST] forward: {done}" + (f"; ERROR {error}" if error else "")
    with open(DIR / "forward.log", "a") as fh:
        fh.write(line + "\n")
    return {"done": done, "error": error, "summary": rep.get("summary")}


# ------------------------------------------------------------------ report
def _pf(x: np.ndarray) -> float | None:
    w, l_ = x[x > 0].sum(), -x[x <= 0].sum()
    return float(w / l_) if l_ > 0 else None


def report() -> dict:
    days = [json.loads(p.read_text()) for p in sorted((DIR / "days").glob("*.json"))] if (DIR / "days").exists() else []
    legs = [dict(L, date=d["date"]) for d in days for L in d["legs"]]
    x = np.array([L["net"] for L in legs], dtype=float)
    daily = pd.Series({d["date"]: d["net"] for d in days}, dtype=float)
    eq = CAPITAL + daily.cumsum()
    peak = eq.cummax().clip(lower=CAPITAL)
    s: dict = {"sessions": len(days), "eligible_days": sum(1 for d in days if d["trend"].get("eligible")),
               "traded_days": sum(1 for d in days if d["status"] == "traded"), "legs": int(len(x)),
               "first_session": days[0]["date"] if days else None, "last_session": days[-1]["date"] if days else None}
    by_status: dict = {}
    for d in days:
        by_status[d["status"]] = by_status.get(d["status"], 0) + 1
    s["by_status"] = by_status
    if len(x):
        rng = np.random.default_rng(20261204)
        boots = rng.choice(x, size=(5000, len(x)), replace=True)
        bmean = boots.mean(axis=1)
        bpf = np.array([_pf(b) or np.nan for b in boots])
        gross_raw = np.array([L["gross_raw"] for L in legs]); slip_rs = np.array([L["slippage_rs"] for L in legs]); chg = np.array([L["charges_rs"] for L in legs])
        months = pd.Series(x, index=pd.to_datetime([L["date"] for L in legs]).to_period("M")).groupby(level=0).sum()
        s.update({
            "net_rs": round(float(x.sum()), 2), "win_rate_pct": round(float((x > 0).mean()) * 100, 1), "profit_factor": None if _pf(x) is None else round(_pf(x), 3),
            "expectancy_rs": round(float(x.mean()), 2), "avg_win_rs": round(float(x[x > 0].mean()), 2) if (x > 0).any() else None,
            "avg_loss_rs": round(float(x[x <= 0].mean()), 2) if (x <= 0).any() else None,
            "max_drawdown_pct": round(float(((peak - eq) / peak).max()) * 100, 2), "worst_day_rs": round(float(daily.min()), 2),
            "expectancy_ci95_rs": [round(float(np.percentile(bmean, 2.5)), 2), round(float(np.percentile(bmean, 97.5)), 2)],
            "profit_factor_ci95": [round(float(np.nanpercentile(bpf, 2.5)), 3), round(float(np.nanpercentile(bpf, 97.5)), 3)] if np.isfinite(bpf).any() else None,
            "t_stat": round(float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))), 2) if len(x) > 1 and x.std(ddof=1) > 0 else None,
            "net_2x_slippage_rs": round(float((gross_raw - 2 * slip_rs - chg).sum()), 2), "net_3x_slippage_rs": round(float((gross_raw - 3 * slip_rs - chg).sum()), 2),
            "charges_rs": round(float(chg.sum()), 2), "slippage_rs": round(float(slip_rs.sum()), 2),
            "months_with_legs": int((months != 0).sum()), "best_month_share_pct": round(float(months.max() / x.sum()) * 100, 1) if x.sum() > 0 else None,
            "avg_mae_rs": round(float(np.mean([L["mae_rs"] for L in legs])), 2), "avg_mfe_rs": round(float(np.mean([L["mfe_rs"] for L in legs])), 2),
        })
    s["original_book_a_net_rs"] = round(sum(d["original_book_a"]["net"] for d in days), 2)
    s["original_book_a_net_on_eligible_days_rs"] = round(sum(d["original_book_a"]["net"] for d in days if d["trend"].get("eligible")), 2)
    obs_months = len({d["date"][:7] for d in days})
    s["observation_months"] = obs_months
    checks = {
        "profit factor > 1.30": bool(s.get("profit_factor") and s["profit_factor"] > 1.30),
        "expectancy > 0 and its 95% lower bound > 0": bool(s.get("expectancy_rs", 0) > 0 and s.get("expectancy_ci95_rs", [0])[0] > 0),
        "max drawdown within 8%": bool(len(x) and s["max_drawdown_pct"] <= 8.0),
        "net > 0 at 2x slippage": bool(len(x) and s["net_2x_slippage_rs"] > 0),
        "≥ 100 legs and ≥ 6 months": bool(len(x) >= 100 and obs_months >= 6),
        "≥ 6 months with legs, no month > 30% of profit": bool(len(x) and s["months_with_legs"] >= 6 and (s.get("best_month_share_pct") or 999) <= 30),
        "live execution disabled": True,
    }
    rep = {"summary": s, "checks": checks, "decision": ("PASSES all criteria" if all(checks.values()) else "NOT YET / FAILS — keep observing or reject at the end"),
           "version": version(), "updated": time.strftime("%Y-%m-%d %H:%M IST", time.gmtime(time.time() + config.IST_OFFSET_S)),
           "days": [{"date": d["date"], "eligible": d["trend"].get("eligible"), "status": d["status"], "pick": d["book_a"]["pick"], "net": d["net"],
                     "equity": d["equity"], "drawdown_pct": d["drawdown_pct"], "original_net": d["original_book_a"]["net"],
                     "legs": [{k: L[k] for k in ("leg", "symbol", "entry", "entry_time", "exit", "exit_time", "why", "gross_raw", "slippage_rs", "charges_rs", "net", "mae_rs", "mfe_rs")} for L in d["legs"]],
                     "risk_events": d["risk_events"]} for d in days]}
    _write(DIR / "report.json", rep)
    md = [f"# Forward test — Book A in NIFTY down-trends (frozen {rep['version']['rules']})", "", f"Updated {rep['updated']}. Observation only: no order.", "",
          f"Sessions {s['sessions']} · eligible {s['eligible_days']} · traded {s['traded_days']} · legs {s['legs']} (need ≥ 100 and ≥ 6 months; now {obs_months} month(s))", ""]
    if len(x):
        md += [f"Net ₹{s['net_rs']:,.0f} · win {s['win_rate_pct']}% · PF {s['profit_factor']} (95%: {s['profit_factor_ci95']}) · expectancy ₹{s['expectancy_rs']:,.0f} "
               f"(95%: ₹{s['expectancy_ci95_rs'][0]:,.0f} to ₹{s['expectancy_ci95_rs'][1]:,.0f}) · max DD {s['max_drawdown_pct']}% · worst day ₹{s['worst_day_rs']:,.0f}",
               f"At 2× slippage ₹{s['net_2x_slippage_rs']:,.0f}, 3× ₹{s['net_3x_slippage_rs']:,.0f} · charges ₹{s['charges_rs']:,.0f}, slippage ₹{s['slippage_rs']:,.0f}", ""]
    md += [f"Original Book A over the same sessions: ₹{s['original_book_a_net_rs']:,.0f} (eligible days only ₹{s['original_book_a_net_on_eligible_days_rs']:,.0f})", "",
           "Criteria: " + "; ".join(f"{k}: {'PASS' if v else 'not yet'}" for k, v in checks.items()), "", "| date | eligible | status | pick | net | equity | DD | original |", "|---|---|---|---|---|---|---|---|"]
    md += [f"| {d['date']} | {'yes' if d['eligible'] else 'no'} | {d['status']} | {d['pick']} | {d['net']:,.0f} | {d['equity']:,.0f} | {d['drawdown_pct']}% | {d['original_net']:,.0f} |" for d in rep["days"]]
    (DIR / "report.md").write_text("\n".join(md) + "\n")
    return rep
