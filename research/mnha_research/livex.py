"""Live PAPER trading of the strategy chosen for 2026 by the 1-lakh search (no auction, no overnight):

  09:20  score every liquid F&O stock with the ENS3 score: the session z-score average of three walk-forward
         gradient-boosting models (features F_STAGE2 / F_STAGE2+F_EXTRA / F_STAGE2+first-bar volume), and
         short the 1 lowest with the whole Rs 5L — unless the session is a REGIME SKIP day (at least 2 of:
         NIFTY gap in the top 20% of earlier sessions, first-bar breadth in the top 20%, Monday).
  bar i  MARKET STOP: cover at the bar's close once the average stock is up 0.5% since the 09:20 close.
  10:15  FLIP: if the median stock is up more than 0.25% since the open, cover the short at the 10:15 close
         and buy the day's top gainer (price >= Rs 50) with Rs 5L, held to 15:15.
  15:15  square off.

NO ORDER IS EVER SENT FROM HERE. This module reads Groww market data and writes its own tables (prefix livex_).
The website's live-trading executor reads the day's decisions (`today_state`, served at /live/today) and places
the real orders itself, in the accounts its admin has made eligible.
It reuses live.py's data plumbing and reproduces exp/search's engine for this variant (checked by `parity`).
"""

from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from . import config, daytrade as dtm, db, lab, live
from .costs import trade_costs
from .series import load_frame
from .sessions import ist_day, ist_minute
from .validation import day_to_date

BOOK = 500_000.0
SEED = config.SEED
MSTOP = 0.005
FLIP_BAR = 11  # closes 10:15
FLIP_THR = 0.0025
FLIP_MIN_PX = 50.0
EXIT_BAR = lab.NB - 1
MSTOP_LAST_BAR = EXIT_BAR - 1  # 70, the 15:10 close: the last bar the market stop is checked at (15:15 is the square-off)
MSTOP_WINDOW_S = (3.0, 60.0)  # a bar's close is checked live between 3 and 60 seconds after it
B_VOL = ["fb_v_daily", "fb_dv_rank", "fb_dv_vs_liq", "r_fb_v_daily"]
F_EXT = lab.F_STAGE2 + lab.F_EXTRA
F_FBV = lab.F_STAGE2 + B_VOL
SCHEMA = """
CREATE TABLE IF NOT EXISTS livex_days (
  day INTEGER PRIMARY KEY, status TEXT NOT NULL, model_year INTEGER, decided_at REAL, flip_at REAL, settled_at REAL,
  skip INTEGER, flags TEXT, n_rows INTEGER, pick TEXT, pick_px REAL, pick_ltp REAL, flip INTEGER, flip_symbol TEXT, flip_px REAL,
  info TEXT
);
CREATE TABLE IF NOT EXISTS livex_rows (day INTEGER NOT NULL, symbol TEXT NOT NULL, score REAL, z_base REAL, z_ext REAL, z_fbv REAL,
  px_0920 REAL, PRIMARY KEY (day, symbol));
CREATE TABLE IF NOT EXISTS livex_marks (day INTEGER NOT NULL, at REAL NOT NULL, minute INTEGER NOT NULL, phase TEXT NOT NULL,
  pick TEXT, pick_entry REAL, pick_ltp REAL, pick_qty REAL, pick_pnl REAL, mkt_move REAL, flip_symbol TEXT, flip_entry REAL, flip_ltp REAL,
  flip_qty REAL, flip_pnl REAL, running_net REAL, n_quotes INTEGER, PRIMARY KEY (day, minute));
CREATE TABLE IF NOT EXISTS livex_trades (day INTEGER NOT NULL, leg TEXT NOT NULL, symbol TEXT NOT NULL, side INTEGER NOT NULL,
  qty REAL NOT NULL, entry REAL NOT NULL, exit REAL NOT NULL, entry_bar INTEGER NOT NULL, exit_bar INTEGER NOT NULL, why INTEGER NOT NULL,
  gross REAL NOT NULL, costs REAL NOT NULL, net REAL NOT NULL, PRIMARY KEY (day, leg, symbol));
CREATE TABLE IF NOT EXISTS livex_events (day INTEGER NOT NULL, kind TEXT NOT NULL, at REAL NOT NULL, bar INTEGER, value REAL, info TEXT,
  PRIMARY KEY (day, kind));
"""
WHY = {0: "time", 1: "₹5,000 stop", 2: "₹5,000 target", 5: "market stop", 6: "flip cover", 7: "admin"}
# The owner's ₹ stop (3 Dec 2026): a leg ₹5,000 down is closed. After the 09:20 short is stopped, the NEXT-ranked stock
# (the second-lowest score) is shorted once, at the stop bar's close, with the same stop. Lab exp/rupee_stop:
# Book A-lite +6.68%/month with no stop, +5.06% with this, worst day −₹42.8k → −₹12.4k. Paper only; the website's
# real-money executor does not follow it. Days before RSTOP_FROM keep their settled pricing.
RSTOP_RS = 5_000.0
RSTOP_FROM = (dt.date(2026, 12, 4) - dt.date(1970, 1, 1)).days
RSTOP_REENTRIES = 1
# The owner's ₹ profit target (4 Dec 2026, "if a trade's profit reaches ₹5,000, book it"): every leg (the 09:20 short,
# the re-entry, the flip's long) is closed once it is ₹5,000 in profit. Paper only, like the ₹ stop. Not backtested
# before it was added. Days before TARGET_FROM keep their settled pricing.
TARGET_RS = 5_000.0
TARGET_FROM = (dt.date(2026, 12, 7) - dt.date(1970, 1, 1)).days
# The owner's day-loss lock (10 Dec 2026, "booka ma bhii aa krii nakh add"): once the day's REALISED paper loss (Book A's
# closed legs plus the manual and list books' closed trades) reaches ₹10,000, no new position opens that day. Book A's
# 10:15 flip still covers the short but buys nothing; a manual trade or an admin reversal into a long is refused. Open
# positions keep their own exits. It is the drawdown-circuit-breaker skill's 2% daily rule on ₹5L. Lab exp/skills_test,
# Book A 2022-01..2026-04: +₹34k over 4.3 years, the same max drawdown (neutral for Book A); on the real record it would
# have refused the 8 Dec DATAPATTNS trade (−₹13,512) after TECHM's −₹12,979. Days before DAY_LOCK_FROM are unchanged.
DAY_LOCK_RS = 10_000.0
DAY_LOCK_FROM = (dt.date(2026, 12, 11) - dt.date(1970, 1, 1)).days
# The paper rules in force per day: data/learn/champion.json lists rule sets with the day each takes effect (7-8 Dec 2026
# a self-learning engine set them; on 8 Dec the owner removed it and pinned November's Book A from 9 Dec: no Rs stop,
# target or re-entry; market stop 0.5%; flip 0.25%; regime skip). Every function that applies a rule to a day asks
# params_for(day), so settled days keep the rules they were traded under; with no file the rules are the constants above.
LEARN_FILE = config.DATA / "learn" / "champion.json"
_PCACHE: dict = {"mtime": None, "hist": []}


def base_params(day: int) -> dict:
    return {"stop_rs": RSTOP_RS if day >= RSTOP_FROM else 0.0, "reentries": RSTOP_REENTRIES,
            "target_rs": TARGET_RS if day >= TARGET_FROM else 0.0, "mstop": MSTOP, "flip_thr": FLIP_THR, "regime": True, "guard": None,
            "day_lock_rs": DAY_LOCK_RS if day >= DAY_LOCK_FROM else 0.0}


def params_for(day: int) -> dict:
    """The paper rules in force on `day`: the constants, overridden by every learned rule set that took effect by then."""
    p = base_params(day)
    try:
        mt = LEARN_FILE.stat().st_mtime
    except OSError:
        return p
    if _PCACHE["mtime"] != mt:
        try:
            _PCACHE.update(mtime=mt, hist=sorted(json.loads(LEARN_FILE.read_text()).get("history", []), key=lambda h: h["from"]))
        except (OSError, ValueError):
            return p
    for h in _PCACHE["hist"]:
        if (dt.date.fromisoformat(h["from"]) - dt.date(1970, 1, 1)).days <= day:
            p.update({k: v for k, v in (h.get("params") or {}).items() if k in p})
    return p


JUMP_MAX = 0.20  # a one-day close move above this in the window: an unadjusted bonus / split or a bad print
JUMP_WINDOW = 60


def data_suspects(p, day: int, window: int = JUMP_WINDOW, jump: float = JUMP_MAX) -> set[str]:
    """Stocks whose daily closes before `day` show a one-day move above `jump` within `window` sessions. Their gap,
    volatility, range and streak inputs are then wrong (TECHM, 8 Dec 2026: a 1:1 bonus never adjusted, then one
    unadjusted bar, read as -49% / +96% / -48%), so Book A leaves them out of the day's ranking."""
    t = int(np.searchsorted(p.days, day))  # rows before `day`
    C = p.C[max(0, t - window - 1):t]
    if len(C) < 2:
        return set()
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.abs(C[1:] / C[:-1] - 1)
    bad = np.nanmax(np.where(np.isfinite(r), r, 0.0), axis=0) > jump
    return {p.symbols[j] for j in np.nonzero(bad)[0]}


def apply_params(flags: dict, df: pd.DataFrame | None, pp: dict) -> dict:
    """The day's skip decision under the rules in force on that day (the regime skip, unless that day's rules switch it off)."""
    flags = dict(flags)
    if not pp.get("regime", True):
        flags["regime_off"] = True
        flags["skip"] = False
    return flags
log = live.log


def _db():
    con = live._db()
    con.executescript(SCHEMA)
    if "legs" not in {c[1] for c in con.execute("PRAGMA table_info(livex_marks)")}:
        try:  # each mark's legs (JSON): what the live card shows, realised and open
            con.execute("ALTER TABLE livex_marks ADD COLUMN legs TEXT")
            con.commit()
        except sqlite3.OperationalError:
            pass  # another process added it first
    return con


# ------------------------------------------------------------ models
def model_path(year: int):
    return config.MODELS / f"livex_{year}.joblib"


def _fit(X, y, ok):
    return HistGradientBoostingRegressor(**dtm.HGB2, early_stopping=False, random_state=SEED).fit(X[ok], y[ok])


def fbv_features(L: lab.Lab) -> pd.DataFrame:
    """The features agent's first-bar volume columns, exactly as exp/features/strategy.first_bar_features."""
    df = L.df
    sym = df.symbol.to_numpy()
    v0, c0 = L.v[:, 0].astype(np.float64), L.c[:, 0].astype(np.float64)
    vs = L.v.sum(1).astype(np.float64)
    vs_prev = pd.Series(vs).groupby(sym).transform(lambda x: x.shift(1).rolling(20, min_periods=5).mean()).to_numpy()
    out = pd.DataFrame(index=df.index)
    with np.errstate(divide="ignore", invalid="ignore"):
        out["fb_v_daily"] = v0 / vs_prev
    out["fb_dv_rank"] = pd.Series(v0 * c0).groupby(df.day.to_numpy()).rank(pct=True).to_numpy()
    out["fb_dv_vs_liq"] = out["fb_dv_rank"] - df.p_liq.to_numpy()
    out["r_fb_v_daily"] = out.groupby(df.day.to_numpy())["fb_v_daily"].rank(pct=True)
    return out.replace([np.inf, -np.inf], np.nan).astype(np.float32)


def train(year: int | None = None, if_missing: bool = False) -> dict:
    """Freeze the three ENS3 models for `year`, each fitted on every panel session before 1 January `year`.
    `if_missing`: keep a year already frozen (the forward test must not change models mid-year)."""
    Y = year or day_to_date(live.today_ist()).year
    if if_missing and model_path(Y).exists():
        return {"year": Y, "status": "already frozen", "path": str(model_path(Y))}
    t0 = time.time()
    L = lab.load(final=True)
    y = lab.demean(L, lab.ret(L, 0, lab.NB - 1))
    ok = (L.year < Y) & np.isfinite(y)
    fb = fbv_features(L)
    models = {"base": _fit(lab.matrix(L, lab.F_STAGE2), y, ok), "ext": _fit(lab.matrix(L, F_EXT), y, ok),
              "fbv": _fit(np.column_stack([lab.matrix(L, lab.F_STAGE2), fb[B_VOL].to_numpy(dtype=np.float32)]), y, ok)}
    # regime thresholds: the 80th percentile of n_gap and m_first_up over sessions before the year (expanding, >= 60)
    sess = L.df.groupby("day").agg(n_gap=("n_gap", "first"), up=("m_first_up", "first")).sort_index()
    base_models = live.load_models(Y)  # stage 1 (daytrade) model, same as live.py
    meta = {"year": Y, "trained_at": time.time(), "rows": int(ok.sum()), "panel_last_day": day_to_date(int(L.df.day.max())).isoformat()}
    joblib.dump({"models": models, "stage1": base_models["stage1"], "sessions": sess, "meta": meta}, model_path(Y))
    log(f"livex models for {Y}: {ok.sum()} rows ({time.time() - t0:.0f}s)")
    return meta


def load_models(year: int) -> dict:
    p = model_path(year)
    if not p.exists():
        raise FileNotFoundError(f"no livex models for {year} — run `python -m mnha_research livex-train`")
    return joblib.load(p)


# ------------------------------------------------------------ features known at 09:20
def habits(symbols: list[str], before_day: int) -> pd.DataFrame:
    """The stock's intraday habits from its sessions before `before_day` (lab.build's prev-session features), plus the
    last-20-session mean of first-bar volume and of whole-day volume."""
    rows = []
    for s in symbols:
        x = load_frame(s, 5)
        if x is None or x.empty:
            continue
        t = x["time"].to_numpy(dtype=np.int64)
        d, m = ist_day(t), ist_minute(t)
        keep = d < before_day
        x, d, m = x[keep], d[keep], m[keep]
        if not len(x):
            continue
        b = (m - config.SESSION_OPEN) // 5
        h, l, c, v = (x[k].to_numpy(dtype=np.float64) for k in ("high", "low", "close", "volume"))
        o = x["open"].to_numpy(dtype=np.float64)
        days_u, start = np.unique(d, return_index=True)
        ends = np.append(start[1:], len(d))
        rec = []
        for dd, s0, s1 in zip(days_u[-60:], start[-60:], ends[-60:]):
            bb = b[s0:s1]
            if bb[0] != 0:
                continue
            cc, vv = c[s0:s1], v[s0:s1]
            tp = (h[s0:s1] + l[s0:s1] + cc) / 3
            def at(k):
                mm = np.nonzero(bb <= k)[0]
                return cc[mm[-1]] if len(mm) else np.nan
            vw = float((tp * vv).sum() / vv.sum()) if vv.sum() > 0 else np.nan
            rec.append((int(dd), o[s0], cc[0], at(lab.bar_of("10:15")), at(lab.bar_of("14:25")), at(lab.NB - 1), cc[-1], vw, vv[0], vv.sum()))
        if len(rec) < 3:
            continue
        sm = pd.DataFrame(rec, columns=["day", "o915", "c920", "c1015", "c1425", "c1515", "c_last", "vwap", "v_first", "v_day"]).set_index("day").sort_index()
        gap = sm.o915 / sm.c_last.shift(1) - 1
        oc = sm.c1515 / sm.c920 - 1
        f = {"symbol": s,
             "im5": oc.rolling(5, min_periods=3).mean().iloc[-1], "im20": oc.rolling(20, min_periods=10).mean().iloc[-1],
             "rev20": (-np.sign(gap) * oc).rolling(20, min_periods=10).mean().iloc[-1],
             "on5": gap.rolling(5, min_periods=3).mean().iloc[-1], "on20": gap.rolling(20, min_periods=10).mean().iloc[-1],
             "pd_last_hour": sm.c_last.iloc[-1] / sm.c1425.iloc[-1] - 1, "pd_vwap": sm.c_last.iloc[-1] / sm.vwap.iloc[-1] - 1,
             "pd_first_hour": sm.c1015.iloc[-1] / sm.o915.iloc[-1] - 1,
             "v_first_mean20": sm.v_first.rolling(20, min_periods=10).mean().iloc[-1],
             "v_day_mean20": sm.v_day.rolling(20, min_periods=5).mean().iloc[-1]}
        rows.append(f)
    return pd.DataFrame(rows).set_index("symbol")


def nifty_first(day: int, bars_nifty: dict | None) -> tuple[float, float]:
    """(n_first, n_gap) from NIFTY's first 5-minute bar and its previous session's last close."""
    if bars_nifty is None:
        return np.nan, np.nan
    x = load_frame("NIFTY", 5)
    d = ist_day(x["time"].to_numpy(dtype=np.int64))
    prev = x["close"].to_numpy()[d < day]
    n_gap = bars_nifty["o"] / prev[-1] - 1 if len(prev) else np.nan
    return bars_nifty["c"] / bars_nifty["o"] - 1, n_gap


def expiry_days(day: int) -> float:
    """Trading days until the month's stock-derivative expiry (last Tuesday from 2025-09, last Thursday before), counted
    as weekdays after `day`, as lab._expiry_days counts sessions (holidays make this one day too high; NaN after expiry)."""
    x = day_to_date(day)
    wd = 1 if x >= dt.date(2025, 9, 1) else 3
    last = dt.date(x.year + (x.month == 12), x.month % 12 + 1, 1) - dt.timedelta(days=1)
    while last.weekday() != wd:
        last -= dt.timedelta(days=1)
    if x > last:
        return np.nan
    return float(np.busday_count(x, last))  # weekdays in (x, last]


def panel_volume_baseline(day: int) -> dict[str, float]:
    """Per symbol, the mean whole-session volume (bars 09:15..15:10) of its last 20 panel rows before `day`
    (the features agent's fb_v_daily denominator). The panel must be built up to the previous session."""
    L = lab.load(final=True)
    keep = L.df.day.to_numpy() < day
    vs = pd.Series(L.v[keep].sum(1).astype(np.float64), index=L.df.symbol.to_numpy()[keep])
    return vs.groupby(level=0).apply(lambda x: x.iloc[-20:].mean() if len(x) >= 5 else np.nan).to_dict()


def full_features(d: dict, day: int, bars: dict[str, dict], bench_open: float, hab: pd.DataFrame, nf: tuple[float, float],
                  models: dict, opens: dict | None = None, panel_vs: dict | None = None) -> pd.DataFrame:
    """live.features (F_STAGE2 columns) plus F_EXTRA and B_VOL, then the three model scores and ENS3."""
    panel_vs = panel_vs if panel_vs is not None else panel_volume_baseline(day)
    vhist = hab["v_first_mean20"].to_dict()
    df = live.features(d, day, bars, bench_open, vhist, {"stage1": models["stage1"], "stage2": models["models"]["base"]}, opens=opens)
    if df.empty:
        return df
    fb = pd.DataFrame([bars[s] for s in df.symbol], index=df.index)
    dayn = np.array([day])
    with np.errstate(divide="ignore", invalid="ignore"):
        rng = fb.h - fb.l
        df["first_loc"] = np.where(rng > 0, (fb.c - fb.l) / rng, 0.5)
        for k in ("im5", "im20", "rev20", "on5", "on20", "pd_last_hour", "pd_vwap", "pd_first_hour"):
            df[k] = df.symbol.map(hab[k]).astype(float)
        df["n_first"], df["n_gap"] = nf
        df["m_first_med"] = df.first_ret.median()
        df["m_first_up"] = (df.first_ret > 0).mean()
        df["m_first_disp"] = df.first_ret.std()
        df["to_expiry"] = expiry_days(day)
        df["dom"] = day_to_date(day).day
        for k in ("im5", "im20", "rev20", "on5", "on20", "pd_last_hour", "pd_vwap", "pd_first_hour", "first_loc"):
            df[f"r_{k}"] = df[k].rank(pct=True)
        df["fb_v_daily"] = fb.v.to_numpy() / df.symbol.map(panel_vs).to_numpy()
        df["fb_dv_rank"] = (fb.v * fb.c).rank(pct=True)
        df["fb_dv_vs_liq"] = df["fb_dv_rank"] - df["p_liq"]
        df["r_fb_v_daily"] = df["fb_v_daily"].rank(pct=True)
    M = models["models"]
    z = {}
    for name, cols in (("base", lab.F_STAGE2), ("ext", F_EXT), ("fbv", F_FBV)):
        s = M[name].predict(df[cols].to_numpy(dtype=np.float32))
        z[name] = (s - s.mean()) / s.std()
        df[f"z_{name}"] = z[name]
    df["score"] = np.mean([z["base"], z["ext"], z["fbv"]], axis=0)
    return df


def regime_flags(models: dict, day: int, n_gap: float, m_first_up: float) -> dict:
    sess = models["sessions"]
    hist = sess[sess.index < day]
    out = {"n_gap_top20": False, "breadth_top20": False, "monday": day_to_date(day).weekday() == 0}
    if len(hist) >= 60:
        out["n_gap_top20"] = bool(np.isfinite(n_gap) and n_gap > hist.n_gap.quantile(0.8))
        out["breadth_top20"] = bool(m_first_up > hist.up.quantile(0.8))
    out["skip"] = sum(bool(v) for k, v in out.items() if k != "skip") >= 2
    return out


# ------------------------------------------------------------ 09:20
def prepare_ctx(day: int | None = None) -> dict:
    """Everything the 09:20 decision needs that is known BEFORE the open: models, the daily panel up to the previous
    session, the candidate list, the stocks' intraday habits and the volume baseline. The session loop computes it
    at 09:12 so the 09:20 decision itself takes seconds."""
    day = day if day is not None else live.today_ist()
    date = day_to_date(day)
    models = load_models(date.year)
    d = dtm.load()
    if d["p"].days[-1] >= day:  # today's (partial) daily bar is already stored: decide from the bars before it
        p0 = d["p"]
        k = p0.days < day
        d = {**d, "p": type(p0)(p0.days[k], p0.symbols, p0.O[k], p0.H[k], p0.L[k], p0.C[k], p0.V[k], p0.bench_o[k], p0.bench_c[k], p0.actions),
             "deliv": d["deliv"][k], "oi": {kk: v[k] for kk, v in d["oi"].items()}}
    last = int(d["p"].days[-1])
    want = live.last_session_day()
    if last != want:
        raise RuntimeError(f"daily bars end {day_to_date(last)} but the last session was {day_to_date(want)} — run live-prepare")
    syms = live.candidates(d, day)
    hab = habits(syms, day)
    panel_vs = panel_volume_baseline(day)
    log(f"livex context {date}: {len(syms)} candidates, habits for {len(hab)}, volume baseline for {len(panel_vs)}")
    return {"day": day, "models": models, "d": d, "syms": syms, "hab": hab, "panel_vs": panel_vs}


def decide(wait: bool = True, ctx: dict | None = None) -> dict:
    now = time.time()
    day = live.today_ist(now)
    date = day_to_date(day)
    con = _db()
    if con.execute("SELECT 1 FROM livex_days WHERE day=? AND status IN ('decided','flipped','settled')", (day,)).fetchone():
        return {"day": date.isoformat(), "status": "already decided"}
    if date.weekday() >= 5:
        return {"day": date.isoformat(), "status": "weekend"}
    late = live.minute_ist(now) > 9 * 60 + 35
    if ctx is None or ctx.get("day") != day:
        ctx = prepare_ctx(day)
    models, d, syms, hab = ctx["models"], ctx["d"], ctx["syms"], ctx["hab"]
    log(f"livex decide {date}: waiting for the 09:15 bar")
    while wait and not late and live.minute_ist() < 9 * 60 + 20 + 2 / 60:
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
    if ready_at is None:
        if not wait and live.minute_ist() <= 9 * 60 + 35:
            # The session loop calls again shortly: a slow feed at 09:20 must not write the whole
            # day off while there is still time to decide (a holiday is recognised at 09:35).
            return {"day": date.isoformat(), "status": "waiting for bars", "bars": len(bars)}
        with con:
            if not con.in_transaction:
                con.execute("BEGIN IMMEDIATE")  # the check and the write under one lock
            if con.execute("SELECT 1 FROM livex_days WHERE day=? AND status IN ('decided','flipped','settled')", (day,)).fetchone():
                return {"day": date.isoformat(), "status": "already decided"}
            con.execute("INSERT OR REPLACE INTO livex_days(day, status, info) VALUES(?,?,?)", (day, "no_session", json.dumps({"bars": len(bars)})))
        return {"day": date.isoformat(), "status": "no session (holiday?)"}
    bench = bars.pop(config.BENCHMARK, None)
    nf = nifty_first(day, bars.pop("NIFTY", None))
    df = full_features(d, day, bars, bench["o"] if bench else np.nan, hab, nf, models, panel_vs=ctx["panel_vs"])
    sus = data_suspects(d["p"], day) & set(df.symbol)
    if sus:  # untrustworthy price history: out of the ranking (and so of the re-entry and the flip candidates)
        df = df[~df.symbol.isin(sus)].reset_index(drop=True)
    if len(df) < live.MIN_ROWS:
        raise RuntimeError(f"only {len(df)} scorable rows")
    flags = apply_params(regime_flags(models, day, nf[1], float(df.m_first_up.iloc[0])), df, params_for(day))
    if sus:
        flags["data_suspect"] = sorted(sus)
    pick = df.sort_values("score", kind="stable").iloc[0]
    lt, lt_at = {}, None
    if not late:
        try:
            lt, lt_at = live.ltp([pick.symbol])
        except Exception as e:  # noqa: BLE001
            log(f"ltp failed: {e}")
    with con:
        # The first decision of the day stands: never overwrite one another run made meanwhile.
        if not con.in_transaction:
            con.execute("BEGIN IMMEDIATE")  # the check and the writes under one lock
        if con.execute("SELECT 1 FROM livex_days WHERE day=? AND status IN ('decided','flipped','settled')", (day,)).fetchone():
            return {"day": date.isoformat(), "status": "already decided"}
        con.execute("DELETE FROM livex_rows WHERE day=?", (day,))
        con.executemany("INSERT INTO livex_rows VALUES(?,?,?,?,?,?,?)",
                        [(day, r.symbol, float(r.score), float(r.z_base), float(r.z_ext), float(r.z_fbv), float(r.px_0920)) for r in df.itertuples()])
        con.execute("INSERT OR REPLACE INTO livex_days(day, status, model_year, decided_at, skip, flags, n_rows, pick, pick_px, pick_ltp, info) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (day, "decided", models["meta"]["year"], time.time(), int(flags["skip"]), json.dumps(flags), len(df), pick.symbol,
                     float(pick.px_0920), lt.get(pick.symbol), json.dumps({"bars": len(bars), "late": late, "ltp_at": lt_at})))
    out = {"day": date.isoformat(), "status": "decided" + (" (late replay)" if late else ""), "rows": len(df), "regime": flags,
           "action": ("SKIP today (regime)" if flags["skip"] else
                      f"SHORT {pick.symbol} @ {pick.px_0920:.2f} (full book), market stop {params_for(day)['mstop']:.1%}, flip check 10:15"),
           "pick": {"symbol": pick.symbol, "score": round(float(pick.score), 4), "px_0920": float(pick.px_0920), "ltp": lt.get(pick.symbol)},
           "bottom5": [{"symbol": r.symbol, "score": round(float(r.score), 4)} for r in df.sort_values("score").head(5).itertuples()]}
    log(json.dumps(out))
    return out


# ------------------------------------------------------------ 10:15 and settlement
def _paths_today(day: int, symbols: list[str]) -> dict[str, np.ndarray]:
    got = live.fetch_today(symbols, day_to_date(day))
    P = {s: a for s, df_ in got.items() if (a := live.paths(df_, day)) is not None}
    if len(P) < max(1, len(symbols) // 2):  # the backtesting endpoint lags on recent past days: use the range endpoint
        got = live.fetch_range_day(symbols, day)
        P = {s: a for s, df_ in got.items() if (a := live.paths(df_, day)) is not None}
    return P


def _partial_paths(day: int, symbols: list[str], upto_bar: int) -> dict[str, np.ndarray]:
    """Bars 0..upto_bar of today (no completeness requirement beyond those bars)."""
    got = live.fetch_today(symbols, day_to_date(day))
    out = {}
    for s, df_ in got.items():
        t = df_["time"].to_numpy(dtype=np.int64)
        sel = ist_day(t) == day
        b = (ist_minute(t[sel]) - config.SESSION_OPEN) // 5
        if not ((b >= 0) & (b <= upto_bar)).sum() >= upto_bar - 1:
            continue
        if not (b == upto_bar).any():
            continue  # the decision bar itself has not arrived: never decide on a carried-forward close
        arr = np.full((5, upto_bar + 1), np.nan)
        k = (b >= 0) & (b <= upto_bar)
        for i, col in enumerate(("open", "high", "low", "close", "volume")):
            arr[i, b[k]] = df_[col].to_numpy(dtype=float)[sel][k]
        for q in range(1, upto_bar + 1):
            if np.isnan(arr[3, q]):
                arr[0:4, q] = arr[3, q - 1]
                arr[4, q] = 0.0
        if np.isfinite(arr[3]).all():
            out[s] = arr
    return out


def flip_decision(P: dict[str, np.ndarray], thr: float | None = FLIP_THR) -> tuple[bool, str | None, float]:
    """(flip?, top gainer, median move since the open) at the close of FLIP_BAR, over the session's rows.
    thr None: the flip is off (a learned rule)."""
    since = {s: a[3, FLIP_BAR] / a[0, 0] - 1 for s, a in P.items()}
    med = float(np.median(list(since.values())))
    if thr is None or med <= thr:
        return False, None, med
    cand = {s: v for s, v in since.items() if P[s][3, 0] >= FLIP_MIN_PX}
    top = max(cand, key=cand.get) if cand else None
    return True, top, med


def flip() -> dict:
    """At 10:16: record the flip decision from bars 0..11 (the strategy's second decision time)."""
    day = live.today_ist()
    con = _db()
    r = con.execute("SELECT status, skip, pick FROM livex_days WHERE day=?", (day,)).fetchone()
    if not r or r[0] != "decided":
        return {"status": f"nothing to do ({r[0] if r else 'not decided'})"}
    rows = [x[0] for x in con.execute("SELECT symbol FROM livex_rows WHERE day=?", (day,))]
    while live.minute_ist() < 10 * 60 + 15 + 0.5:
        time.sleep(2)
    P = _partial_paths(day, rows, FLIP_BAR)
    if len(P) < max(live.MIN_ROWS, 0.8 * len(rows)):
        # Record nothing on thin data: the session retries a flip() that raises.
        raise RuntimeError(f"only {len(P)} of {len(rows)} names have the 10:10-10:15 bar")
    do, top, med = flip_decision(P, params_for(day)["flip_thr"])
    px = float(P[top][3, FLIP_BAR]) if do and top else None
    lock = None
    if do and top and not r[1] and params_for(day)["day_lock_rs"]:
        # The day-loss lock: the short is covered at this close first, then the buy is a new position. Locked -> the flip
        # is recorded with no symbol: the short is still covered (settle, the live card, the executor), nothing is bought.
        try:
            lock = day_lock_state(day, con, cover={s_: float(P[s_][3, FLIP_BAR]) for s_ in P}, upto_hms=_hms(time.time()))
        except Exception as e:  # noqa: BLE001  fails closed (the skill's rule): cover, buy nothing, never stall the flip
            lock = {"locked": True, "realised_rs": None, "limit_rs": params_for(day)["day_lock_rs"], "error": str(e)[:200]}
        if lock["locked"]:
            lock["not_bought"] = top
            top, px = None, None
    with con:
        # The first flip decision stands: another run never overwrites it.
        cur = con.execute("UPDATE livex_days SET status='flipped', flip_at=?, flip=?, flip_symbol=?, flip_px=? WHERE day=? AND status='decided'",
                          (time.time(), int(do), top, px, day))
        if cur.rowcount and do and not r[1] and r[2] in P:  # the short's cover price, for the live card
            con.execute("INSERT OR IGNORE INTO livex_events(day, kind, at, bar, value, info) VALUES(?,?,?,?,?,?)",
                        (day, "flip_cover", time.time(), FLIP_BAR, float(P[r[2]][3, FLIP_BAR]), json.dumps({"pick": r[2], "long": top})))
        re_ev = con.execute("SELECT info FROM livex_events WHERE day=? AND kind='reentry'", (day,)).fetchone()
        re_sym = (json.loads(re_ev[0] or "{}").get("symbol") if re_ev else None)
        if cur.rowcount and do and not r[1] and re_sym in P:  # the re-entry short is covered at 10:15 too
            con.execute("INSERT OR IGNORE INTO livex_events(day, kind, at, bar, value, info) VALUES(?,?,?,?,?,?)",
                        (day, "reentry_flip_cover", time.time(), FLIP_BAR, float(P[re_sym][3, FLIP_BAR]), json.dumps({"symbol": re_sym})))
        if cur.rowcount and lock and lock["locked"]:
            con.execute("INSERT OR IGNORE INTO livex_events(day, kind, at, bar, value, info) VALUES(?,?,?,?,?,?)",
                        (day, "day_lock", time.time(), FLIP_BAR, lock["realised_rs"], json.dumps(lock)))
    if cur.rowcount == 0:
        rec = con.execute("SELECT flip FROM livex_days WHERE day=?", (day,)).fetchone()
        return {"day": day_to_date(day).isoformat(), "status": "already flipped", "flip": bool(rec and rec[0])}
    out = {"day": day_to_date(day).isoformat(), "median_since_open": round(med, 5), "flip": do,
           "action": (f"COVER the short, BUY {top} @ {px:.2f} (full book) till 15:15" if do and top and not r[1] else
                      (f"COVER the short; day-loss lock (" + (f"realised ₹{lock['realised_rs']:,.0f}" if lock.get("realised_rs") is not None
                                                                else f"could not be checked: {lock.get('error')}")
                       + f", limit ₹{lock['limit_rs']:,.0f}): {lock['not_bought']} NOT bought" if lock and lock["locked"] else
                       ("regime skip day" if r[1] else ("COVER the short (no top gainer to buy)" if do else "no flip: hold the short"))))}
    if lock:
        out["day_lock"] = lock
    log(json.dumps(out))
    return out


def rstop_frac(e: float, rstop_rs: float) -> float:
    """The ₹ stop as a fraction of the entry for a ₹5L leg entered at e (0 = no stop)."""
    q = math.floor(BOOK / e) if e > 0 else 0
    return rstop_rs / (q * e) if rstop_rs and q > 0 else 0.0


def price_day(day: int, pick: str, skip: bool, P: dict[str, np.ndarray], flip_rec: tuple | None = None, slip_bps: float = lab.SLIP_BPS,
              admin: tuple | None = None, rstop_rs: float = 0.0, next_pick: str | None = None, target_rs: float = 0.0,
              mstop: float = MSTOP) -> list[dict]:
    """The day's legs priced exactly like exp/search/engine.day_pnl for this variant. `admin` = (bar, price) when the
    admin reversed the short into a long of the same stock by hand (livex_events 'admin_reverse'): the short is covered
    at that price in that bar (unless the market stop got there first) and a long runs from there to 15:15."""
    out = []
    if skip or pick not in P:
        return out
    R = np.stack([P[s][3] / P[s][3, 0] - 1 for s in P])
    mkt = R.mean(axis=0)
    do, top, _med = flip_rec if flip_rec is not None else flip_decision(P)
    if admin is not None:
        do, top = True, pick
    xb = (admin[0] if admin is not None else FLIP_BAR) if do else EXIT_BAR
    a = P[pick]
    slip = max(slip_bps / 1e4, 0.5 * float(lab.tick_size(np.array([a[3, 0]]), np.array([day]))[0]) / float(a[3, 0]))
    e = a[3, 0] * (1 - slip)
    q = math.floor(BOOK / e)
    x, xbar, why = live._walk_live(a[0], a[1], a[2], a[3], -1, e, 0, xb, rstop_frac(e, rstop_rs) if admin is None else 0.0, slip, mkt, mstop,
                                   target=rstop_frac(e, target_rs) if admin is None else 0.0)
    if xbar == xb and why == 0 and do:
        why = 6
    if admin is not None and xbar == xb and why == 6:
        x, why = admin[1] * (1 + slip), 7  # covered at the admin's price, not the bar close
    def leg(name, sym, side, q, e, x, eb, xbar, why):
        gross = (x - e) * q * side
        costs = float(trade_costs(np.array([q * e]), np.array([q * x]), np.array([side]), np.array([day]), True)[0])
        return {"leg": name, "symbol": sym, "side": side, "qty": q, "entry": float(e), "exit": float(x), "entry_bar": eb, "exit_bar": int(xbar),
                "why": int(why), "gross": float(gross), "costs": costs, "net": float(gross - costs)}
    out.append(leg("short", pick, -1, q, e, x, 0, xbar, why))
    if admin is None and rstop_rs and why == 1 and RSTOP_REENTRIES and next_pick in P and xbar < xb:
        # the ₹ stop closed the short: the next-ranked stock is shorted at that bar's close, same stops, to the same end
        g = P[next_pick]
        s3 = max(slip_bps / 1e4, 0.5 * float(lab.tick_size(np.array([g[3, xbar]]), np.array([day]))[0]) / float(g[3, xbar]))
        e3 = g[3, xbar] * (1 - s3)
        q3 = math.floor(BOOK / e3)
        x3, xb3, why3 = live._walk_live(g[0], g[1], g[2], g[3], -1, e3, xbar, xb, rstop_frac(e3, rstop_rs), s3, mkt, mstop,
                                        target=rstop_frac(e3, target_rs))
        if xb3 == xb and why3 == 0 and do:
            why3 = 6
        out.append(leg("reentry_short", next_pick, -1, q3, e3, x3, xbar, xb3, why3))
    if admin is not None:
        if why == 7 and (len(admin) < 3 or admin[2] == "reverse"):  # the long only exists on a reversal of a still-open short
            g = P[pick]
            s2 = max(slip_bps / 1e4, 0.5 * float(lab.tick_size(np.array([admin[1]]), np.array([day]))[0]) / admin[1])
            e2 = admin[1] * (1 + s2)
            q2 = math.floor(BOOK / e2)
            x2, xb2 = g[3, EXIT_BAR] * (1 - s2), EXIT_BAR
            if len(admin) > 3 and admin[3] is not None:  # the admin sold the long early: (bar, price)
                x2, xb2 = admin[3][1] * (1 - s2), admin[3][0]
            out.append(leg("admin_long", pick, 1, q2, e2, x2, admin[0], xb2, 7 if xb2 != EXIT_BAR else 0))
        return out
    if do and top and top in P:
        g = P[top]
        s2 = max(slip_bps / 1e4, 0.5 * float(lab.tick_size(np.array([g[3, FLIP_BAR]]), np.array([day]))[0]) / float(g[3, FLIP_BAR]))
        e2 = g[3, FLIP_BAR] * (1 + s2)
        q2 = math.floor(BOOK / e2)
        if rstop_rs or target_rs:  # the flip's long has the ₹ stop and target too (no market stop: the market is strong by definition)
            x2, xb2, why2 = live._walk_live(g[0], g[1], g[2], g[3], 1, e2, FLIP_BAR, EXIT_BAR, rstop_frac(e2, rstop_rs), s2, mkt, 0.0,
                                            target=rstop_frac(e2, target_rs))
        else:
            x2, xb2, why2 = g[3, EXIT_BAR] * (1 - s2), EXIT_BAR, 0
        out.append(leg("flip_long", top, 1, q2, e2, x2, FLIP_BAR, xb2, why2))
    return out


# 25 Nov 2026: a 2% reversal rule was built at the admin's request and withdrawn the same day (the admin asked for Book A
# to run exactly as tested). The admin_reverse / admin_close_long records below stay so that day settles correctly.


def _reshort(con, day: int) -> tuple | None:
    """(bar, price) of the admin's re-short today, or None; closed by an 'admin_close_reshort' event."""
    ev = con.execute("SELECT bar, value FROM livex_events WHERE day=? AND kind='admin_reshort'", (day,)).fetchone()
    if not ev or con.execute("SELECT 1 FROM livex_events WHERE day=? AND kind='admin_close_reshort'", (day,)).fetchone():
        return None
    return int(ev[0]), float(ev[1])


def admin_reshort() -> dict:
    raise RuntimeError("retired: Book A runs as tested (the admin's re-short was used once, on 25 Nov)")


def _admin_reshort_retired() -> dict:
    """The admin's order: after the short was covered by hand (reversal / cover), short the pick AGAIN now at the live
    price, to 15:15 with the market stop. Recorded as an event; settle() prices the leg from it."""
    now = time.time()
    day, minute = live.today_ist(now), live.minute_ist(now)
    con = _db()
    r = con.execute("SELECT status, skip, pick FROM livex_days WHERE day=?", (day,)).fetchone()
    if not r or r[0] not in ("decided", "flipped") or r[1] or not r[2]:
        raise RuntimeError("no covered Book A short to re-open today")
    if not con.execute("SELECT 1 FROM livex_events WHERE day=? AND kind='admin_reverse'", (day,)).fetchone():
        raise RuntimeError("the short was not covered by hand today")
    if con.execute("SELECT 1 FROM livex_events WHERE day=? AND kind='admin_reshort'", (day,)).fetchone():
        raise RuntimeError("already re-shorted today")
    pick = r[2]
    q = _ltp_many([pick])
    if pick not in q:
        raise RuntimeError(f"no live price for {pick}")
    px = q[pick]
    bar = int(min(max((minute - (9 * 60 + 20)) // 5 + 1, 1), EXIT_BAR - 1))
    with con:
        con.execute("INSERT OR REPLACE INTO livex_events VALUES(?,?,?,?,?,?)",
                    (day, "admin_reshort", now, bar, px, json.dumps({"symbol": pick, "time": f"{int(minute) // 60:02d}:{int(minute) % 60:02d}"})))
        pass  # events only: the day row is the rule's (see admin_reverse)
    out = {"day": day_to_date(day).isoformat(), "symbol": pick, "price": px, "bar": bar, "action": "short re-opened (paper, admin's order)"}
    log(json.dumps({"admin_reshort": out}))
    return out


def admin_close_reshort() -> dict:
    now = time.time()
    day, minute = live.today_ist(now), live.minute_ist(now)
    con = _db()
    rs = _reshort(con, day)
    if rs is None:
        raise RuntimeError("no open re-short today")
    pick = con.execute("SELECT pick FROM livex_days WHERE day=?", (day,)).fetchone()[0]
    q = _ltp_many([pick])
    if pick not in q:
        raise RuntimeError(f"no live price for {pick}")
    px = q[pick]
    bar = int(min(max((minute - (9 * 60 + 20)) // 5 + 1, 1), EXIT_BAR))
    with con:
        con.execute("INSERT OR REPLACE INTO livex_events VALUES(?,?,?,?,?,?)",
                    (day, "admin_close_reshort", now, bar, px, json.dumps({"symbol": pick, "time": f"{int(minute) // 60:02d}:{int(minute) % 60:02d}"})))
    out = {"day": day_to_date(day).isoformat(), "symbol": pick, "price": px, "bar": bar, "action": "re-short covered (paper, admin's order)"}
    log(json.dumps({"admin_close_reshort": out}))
    return out


def admin_close_long() -> dict:
    """The admin's order: sell the long that an admin/rule reversal opened, now, at the live price. Recorded as an event;
    settle() prices the leg's exit from it."""
    now = time.time()
    day, minute = live.today_ist(now), live.minute_ist(now)
    con = _db()
    r = con.execute("SELECT status, skip, pick FROM livex_days WHERE day=?", (day,)).fetchone()
    ev = con.execute("SELECT info FROM livex_events WHERE day=? AND kind='admin_reverse'", (day,)).fetchone()
    mode = (json.loads(ev[0] or "{}").get("mode") or "reverse") if ev else None
    if not r or r[1] or not r[2] or mode != "reverse":
        raise RuntimeError("no open reversal long today")
    if con.execute("SELECT 1 FROM livex_events WHERE day=? AND kind='admin_close_long'", (day,)).fetchone():
        raise RuntimeError("the long is already closed")
    sym = r[2]  # the reversal long is in the 09:20 pick
    q = _ltp_many([sym])
    if sym not in q:
        raise RuntimeError(f"no live price for {sym}")
    px = q[sym]
    bar = int(min(max((minute - (9 * 60 + 20)) // 5 + 1, 1), EXIT_BAR))
    with con:
        con.execute("INSERT OR REPLACE INTO livex_events VALUES(?,?,?,?,?,?)",
                    (day, "admin_close_long", now, bar, px, json.dumps({"symbol": sym, "time": f"{int(minute) // 60:02d}:{int(minute) % 60:02d}"})))
        pass  # events only: the day row is the rule's (see admin_reverse)
    out = {"day": day_to_date(day).isoformat(), "symbol": sym, "price": px, "bar": bar, "action": "reversal long sold (paper, admin's order)"}
    log(json.dumps({"admin_close_long": out}))
    return out


def admin_reverse(mode: str = "reverse", who: str = "admin") -> dict:
    """The admin's order, by hand: cover Book A's open short NOW at the live price and, with mode "reverse", go long
    the same stock to 15:15 (mode "cover": stay flat). Recorded as an event; settle() prices the day from it.
    Outside the tested rule; the journal says so."""
    mode = "cover" if str(mode).lower().startswith("c") else "reverse"
    now = time.time()
    day, minute = live.today_ist(now), live.minute_ist(now)
    con = _db()
    r = con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol FROM livex_days WHERE day=?", (day,)).fetchone()
    if not r or r[0] not in ("decided", "flipped") or r[1]:
        raise RuntimeError(f"no open Book A short today ({r[0] if r else 'not decided'})")
    if r[0] == "flipped" and r[4]:
        raise RuntimeError("the short is already covered (10:15 flip)")
    if con.execute("SELECT 1 FROM livex_events WHERE day=? AND kind='admin_reverse'", (day,)).fetchone():
        raise RuntimeError("already reversed today")
    pick = r[2]
    q = _ltp_many([pick])
    if pick not in q:
        raise RuntimeError(f"no live price for {pick}")
    px = q[pick]
    if mode == "reverse":  # the long is a new position: the day-loss lock applies (a plain cover is always allowed)
        lk = day_lock_state(day, con, cover={pick: px}, upto_hms=_hms(now))
        if lk["locked"]:
            raise RuntimeError(f"day-loss lock: today's realised paper loss would be ₹{-lk['realised_rs']:,.0f} "
                               f"(limit ₹{lk['limit_rs']:,.0f}); no new long today. Use --mode cover to just cover the short.")
    bar = int(min(max((minute - (9 * 60 + 20)) // 5 + 1, 1), EXIT_BAR - 1))  # the 5-minute bar now in progress
    with con:
        # OR IGNORE: of two clicks at once the first one's price stands
        cur = con.execute("INSERT OR IGNORE INTO livex_events VALUES(?,?,?,?,?,?)",
                          (day, "admin_reverse", now, bar, px, json.dumps({"symbol": pick, "mode": mode, "who": who, "time": f"{int(minute) // 60:02d}:{int(minute) % 60:02d}"})))
        # The event alone records it: _legs_today() and settle() read it. The day row stays the rule's own, because
        # the website's real-money executor reads it (today_state): a paper override must never move a real order,
        # silence the market-stop heartbeat, or corrupt the row's JSON info.
    out = {"day": day_to_date(day).isoformat(), "symbol": pick, "price": px, "bar": bar, "mode": mode,
           "action": "short covered, long opened (paper, admin's order)" if mode == "reverse" else "short covered (paper, admin's order)"}
    if cur.rowcount == 0:
        raise RuntimeError("already reversed today")
    out["who"] = who
    log(json.dumps({"admin_reverse": out}))
    return out


def admin_close_flip() -> dict:
    """The admin's order, by hand: sell the 10:15 flip's long NOW at the live price. Recorded as an event, like
    admin_reverse: the day row stays the rule's own; _legs_today() and settle() price the leg's exit from the event."""
    now = time.time()
    day, minute = live.today_ist(now), live.minute_ist(now)
    con = _db()
    r = con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (day,)).fetchone()
    L = next((x for x in _legs_today(con, day, tuple(r)) if x["leg"] == "flip_long" and not x["closed"]), None) if r else None
    if L is None:
        raise RuntimeError("no open flip long today")
    sym = L["symbol"]
    px = _pos(_ltp_many([sym]).get(sym))
    if px is None:
        raise RuntimeError(f"no live price for {sym}")
    bar = int(min(max((minute - (9 * 60 + 20)) // 5 + 1, FLIP_BAR + 1), EXIT_BAR))  # the 5-minute bar now in progress
    with con:
        cur = con.execute("INSERT OR IGNORE INTO livex_events VALUES(?,?,?,?,?,?)",
                          (day, "admin_close_flip", now, bar, px, json.dumps({"symbol": sym, "time": f"{int(minute) // 60:02d}:{int(minute) % 60:02d}"})))
    if cur.rowcount == 0:
        raise RuntimeError("the long is already closed")
    out = {"day": day_to_date(day).isoformat(), "symbol": sym, "price": px, "bar": bar, "action": "flip long sold (paper, admin's order)"}
    log(json.dumps({"admin_close_flip": out}))
    return out


def admin_exit(symbol: str) -> dict:
    """The Exit button on the paper page: close Book A's open leg in `symbol` NOW at the live price, whichever leg it is (the
    09:20 short, the 10:15 flip's long). Book A takes nothing more that day: a short closed before 10:15 gets no flip.
    Paper only, events only: today_state(), which the real-money executor reads, never carries it."""
    symbol = symbol.upper().strip()
    now = time.time()
    day, minute = live.today_ist(now), live.minute_ist(now)
    if not 9 * 60 + 20 <= minute < 15 * 60 + 15:
        raise RuntimeError("Book A can be closed by hand only from 09:20 to 15:15 IST")
    con = _db()
    r = con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (day,)).fetchone()
    L = next((x for x in _legs_today(con, day, tuple(r)) if x["symbol"] == symbol and not x["closed"]), None) if r else None
    if L is None:
        raise RuntimeError(f"{symbol or 'that stock'} is not open in Book A")
    close = {"short": lambda: admin_reverse("cover"), "flip_long": admin_close_flip, "admin_long": admin_close_long}.get(L["leg"])
    if close is None:
        raise RuntimeError(f"{L['label']} cannot be closed by hand")
    out = close()
    x = float(out["price"]) * (1 + L["slip"] * -L["side"])
    return {"symbol": symbol, "leg": L["leg"], "side": L["side"], "qty": L["qty"], "entry": round(L["entry"], 2), "price": out["price"],
            "exit": round(x, 2), "net": round(_leg_net(day, L, x), 2)}


def _flip_sold_by_admin(day: int, L: dict, bar: int, px: float, P: dict[str, np.ndarray]) -> dict:
    """settle(): the flip's long as price_day() priced it, sold instead at the admin's price in the admin's bar (unless a
    stop had already closed it in an earlier bar). Kept out of price_day(), which the frozen forward test calls."""
    if L["exit_bar"] < bar:
        return L
    e0 = float(P[L["symbol"]][3, FLIP_BAR])
    slip = max(lab.SLIP_BPS / 1e4, 0.5 * float(lab.tick_size(np.array([e0]), np.array([day]))[0]) / e0)
    x, q, e = px * (1 - slip), L["qty"], L["entry"]
    gross = (x - e) * q
    costs = float(trade_costs(np.array([q * e]), np.array([q * x]), np.array([1]), np.array([day]), True)[0])
    return {**L, "exit": float(x), "exit_bar": int(bar), "why": 7, "gross": float(gross), "costs": costs, "net": float(gross - costs)}


def settle(day: int | None = None) -> dict:
    day = day if day is not None else live.today_ist()
    con = _db()
    r = con.execute("SELECT status, skip, pick, flip, flip_symbol FROM livex_days WHERE day=?", (day,)).fetchone()
    if not r or r[0] not in ("decided", "flipped", "settled"):
        return {"status": f"nothing to settle ({r[0] if r else 'not decided'})"}
    if day == live.today_ist() and live.minute_ist() < 15 * 60 + 16:
        raise RuntimeError("settle after 15:16 IST")
    rows = [x[0] for x in con.execute("SELECT symbol FROM livex_rows WHERE day=?", (day,))]
    P = _paths_today(day, rows)
    if len(P) < live.MIN_ROWS:
        raise RuntimeError(f"only {len(P)} full sessions of bars")
    need = [] if r[1] or not r[2] else [r[2]] + ([r[4]] if r[3] and r[4] else [])
    miss = [s_ for s_ in need if s_ not in P]
    if miss:  # one symbol's fetch failed: try it alone, and never book the day without the legs' own bars
        P.update(_paths_today(day, miss))
        miss = [s_ for s_ in need if s_ not in P]
        if miss:
            raise RuntimeError(f"no bars for {', '.join(miss)}: not settled yet")
    # The recorded 10:15 decision once flip() ran: also when re-settling a settled day, which
    # must reproduce the result rather than work the flip out again. When flip() never ran
    # (the session was down at 10:15) it is decided here from bars 0..FLIP_BAR, once, and
    # stored, so re-settles, replay_b and the reports all see the same decision.
    store_flip = None
    if r[3] is not None:
        flip_rec = (bool(r[3]), r[4], np.nan)
    else:
        pp0 = params_for(day)
        do, top, _med = flip_decision(P, pp0["flip_thr"])
        if do and top and not r[1] and r[2] in P and pp0["day_lock_rs"]:
            # the day-loss lock as flip() applies it: Book A's legs closed by the 10:15 cover, plus the other books' by 10:15
            cut = price_day(day, r[2], False, P, (True, None, np.nan), rstop_rs=pp0["stop_rs"], target_rs=pp0["target_rs"], mstop=pp0["mstop"])
            try:
                other = _other_books_realised(day, "10:15:00")
            except Exception as e:  # noqa: BLE001  fails closed, as flip()
                log(f"day-loss lock: the other books could not be read ({e}); no flip buy")
                other = -math.inf
            if sum(L_["net"] for L_ in cut if L_["exit_bar"] <= FLIP_BAR) + other <= -pp0["day_lock_rs"]:
                top = None
        flip_rec = (do, top, np.nan)
        store_flip = (int(do), top, float(P[top][3, FLIP_BAR]) if do and top else None)
    ev = con.execute("SELECT bar, value, info FROM livex_events WHERE day=? AND kind='admin_reverse'", (day,)).fetchone()
    admin = None
    if ev:
        mode = (json.loads(ev[2] or "{}").get("mode") or "reverse") if ev[2] else "reverse"
        cl = con.execute("SELECT bar, value FROM livex_events WHERE day=? AND kind='admin_close_long'", (day,)).fetchone()
        admin = (int(ev[0]), float(ev[1]), mode, (int(cl[0]), float(cl[1])) if cl else None)
    pp = params_for(day)
    rs_on = pp["stop_rs"] > 0
    nxt = None
    if rs_on and pp["reentries"]:
        ev_re = con.execute("SELECT info FROM livex_events WHERE day=? AND kind='reentry'", (day,)).fetchone()
        nxt = (json.loads(ev_re[0] or "{}").get("symbol") if ev_re else None) or next_pick(con, day, r[2], P)
    legs = price_day(day, r[2], bool(r[1]), P, flip_rec, admin=admin, rstop_rs=pp["stop_rs"], next_pick=nxt,
                     target_rs=pp["target_rs"], mstop=pp["mstop"])
    cf = con.execute("SELECT bar, value FROM livex_events WHERE day=? AND kind='admin_close_flip'", (day,)).fetchone()
    if cf:
        legs = [_flip_sold_by_admin(day, L_, int(cf[0]), float(cf[1]), P) if L_["leg"] == "flip_long" else L_ for L_ in legs]
    rs = con.execute("SELECT bar, value FROM livex_events WHERE day=? AND kind='admin_reshort'", (day,)).fetchone()
    if rs and r[2] in P:
        a = P[r[2]]
        b3, p3 = int(rs[0]), float(rs[1])
        s3 = max(lab.SLIP_BPS / 1e4, 0.5 * float(lab.tick_size(np.array([p3]), np.array([day]))[0]) / p3)
        e3 = p3 * (1 - s3)
        q3 = math.floor(BOOK / e3)
        R = np.stack([P[s_][3] / P[s_][3, 0] - 1 for s_ in P])
        mkt = R.mean(axis=0) - (R.mean(axis=0)[b3] if b3 < len(R.mean(axis=0)) else 0.0)
        x3, xb3, why3 = live._walk_live(a[0], a[1], a[2], a[3], -1, e3, b3, EXIT_BAR, 0.0, s3, mkt, MSTOP)
        cl = con.execute("SELECT bar, value FROM livex_events WHERE day=? AND kind='admin_close_reshort'", (day,)).fetchone()
        if cl and int(cl[0]) <= xb3:
            x3, xb3, why3 = float(cl[1]) * (1 + s3), int(cl[0]), 7
        gross3 = (x3 - e3) * q3 * -1
        costs3 = float(trade_costs(np.array([q3 * e3]), np.array([q3 * x3]), np.array([-1]), np.array([day]), True)[0])
        legs.append({"leg": "admin_short", "symbol": r[2], "side": -1, "qty": q3, "entry": float(e3), "exit": float(x3), "entry_bar": b3, "exit_bar": int(xb3),
                     "why": int(why3), "gross": float(gross3), "costs": costs3, "net": float(gross3 - costs3)})
    with con:
        if store_flip is not None:
            con.execute("UPDATE livex_days SET flip=?, flip_symbol=?, flip_px=? WHERE day=? AND flip IS NULL", (*store_flip, day))
        con.execute("DELETE FROM livex_trades WHERE day=?", (day,))
        con.executemany("INSERT INTO livex_trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        [(day, L_["leg"], L_["symbol"], L_["side"], L_["qty"], L_["entry"], L_["exit"], L_["entry_bar"], L_["exit_bar"], L_["why"],
                          L_["gross"], L_["costs"], L_["net"]) for L_ in legs])
        con.execute("UPDATE livex_days SET status='settled', settled_at=? WHERE day=?", (time.time(), day))
    net = sum(L_["net"] for L_ in legs)
    out = {"day": day_to_date(day).isoformat(), "skip": bool(r[1]), "net_rs": round(net, 2), "net_pct": round(net / BOOK * 100, 3),
           "legs": [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in L_.items()} | {"exit_reason": WHY.get(L_["why"], L_["why"])} for L_ in legs]}
    log(json.dumps(out))
    return out


def _ltp_many(symbols: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for i in range(0, len(symbols), 40):
        try:
            q, _at = live.ltp(symbols[i:i + 40])
            out.update(q)
        except Exception as e:  # noqa: BLE001
            log(f"ltp chunk failed: {e}")
    return out


def _pos(x) -> float | None:
    """A usable price: a positive number, else None."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _mark_px(con, day: int, at: float) -> float | None:
    """The pick's live price from the session's own marks (every 30 s): the last at or before `at`, else the first after."""
    r = con.execute("SELECT pick_ltp FROM livex_marks WHERE day=? AND at<=? AND pick_ltp>0 ORDER BY at DESC LIMIT 1", (day, at)).fetchone()
    if r is None:
        r = con.execute("SELECT pick_ltp FROM livex_marks WHERE day=? AND at>? AND pick_ltp>0 ORDER BY at LIMIT 1", (day, at)).fetchone()
    return float(r[0]) if r else None


LEG_LABEL = {"short": "Short (09:20 pick)", "flip_long": "Flip long (10:15)", "admin_long": "Admin long", "admin_short": "Admin short",
             "reentry_short": "Re-entry short (after the ₹5,000 stop)"}


def next_pick(con, day: int, pick: str, P: dict | None = None) -> str | None:
    """The re-entry stock: the lowest score after the 09:20 pick (with bars, when P is given)."""
    for (sym,) in con.execute("SELECT symbol FROM livex_rows WHERE day=? AND score IS NOT NULL ORDER BY score", (day,)):
        if sym != pick and (P is None or sym in P):
            return sym
    return None


def _legs_today(con, day: int, r, minute: float | None = None) -> list[dict]:
    """Book A's legs so far today from the recorded decision and events (no bars): entry, qty, side, and, once closed,
    the exit price and by what. Shared by mark() and ticks(), so the live card and the live strip agree; the official
    figures still come from the bars at settle (which follows the same order of events)."""
    status, skip, pick, pick_px, flip_on, flip_sym, flip_px = r
    if skip or not pick or not pick_px or status not in ("decided", "flipped"):
        return []
    ev = {k: (at, bar, val, inf) for k, at, bar, val, inf in con.execute("SELECT kind, at, bar, value, info FROM livex_events WHERE day=?", (day,))}
    pp = params_for(day)
    STOP_HOW, TARGET_HOW = f"₹{pp['stop_rs']:,.0f} stop", f"₹{pp['target_rs']:,.0f} target"

    def info(kind: str) -> dict:
        try:
            return json.loads(ev[kind][3] or "{}") if kind in ev else {}
        except Exception:  # noqa: BLE001
            return {}

    def slip(px: float) -> float:
        return max(lab.SLIP_BPS / 1e4, 0.5 * float(lab.tick_size(np.array([px]), np.array([day]))[0]) / px)

    def leg(name, sym, side, px):
        sl = slip(px)
        e = px * (1 + sl * side)  # a short fills a touch below the quote, a long a touch above
        return {"leg": name, "label": LEG_LABEL[name], "symbol": sym, "side": side, "entry": e, "qty": math.floor(BOOK / e), "slip": sl,
                "exit": None, "closed": False, "how": None}

    def close(L, px, how):
        L.update(closed=True, how=how, exit=None if px is None else float(px) * (1 + L["slip"] * -L["side"]))

    legs = []
    short = leg("short", pick, -1, float(pick_px))
    admin = "admin_reverse" in ev
    # Which event covered the short is decided as price_day walks the bars, not by the events' wall-clock order: the
    # market stop counts only on a bar BEFORE the bar the short is otherwise closed in (the admin's bar on a reversal,
    # which also overrides the rule's flip; FLIP_BAR on a flip day).
    ms = ev.get("mstop")
    ms_bar = None if ms is None or ms[1] is None else int(ms[1])
    ms_px = _pos(info("mstop").get("pick_ltp")) if ms else None
    if ms is not None and ms_px is None:  # no quote stored with the stop: the nearest live mark of the pick
        ms_px = _mark_px(con, day, ms[0])
    # The owner's ₹5,000 stop (rupee_stop_check): checked before the market stop in a bar, and before the flip at FLIP_BAR.
    # The ₹5,000 target (from TARGET_FROM) closes a leg the same way; the live check records at most one of the two.
    rs, rs_how = ev.get("rstop"), STOP_HOW
    if rs is None and ev.get("target") is not None:
        rs, rs_how = ev.get("target"), TARGET_HOW
    rs_bar = None if rs is None or rs[1] is None else int(rs[1])
    rs_first = rs_bar is not None and (ms_bar is None or rs_bar <= ms_bar) and not (status == "flipped" and flip_on and rs_bar > FLIP_BAR)
    if admin:
        a_bar = ev["admin_reverse"][1]
        if rs_first and a_bar is not None and rs_bar < int(a_bar):
            close(short, _pos(rs[2]), rs_how)
        elif ms_bar is not None and a_bar is not None and ms_bar < int(a_bar):
            close(short, ms_px, "market stop")
        else:
            close(short, _pos(ev["admin_reverse"][2]), "admin")
    elif rs_first:
        close(short, _pos(rs[2]), rs_how)
    elif status == "flipped" and flip_on:
        if ms_bar is not None and ms_bar < FLIP_BAR:
            close(short, ms_px, "market stop")
        else:
            fc = ev.get("flip_cover")
            px = _pos(fc[2]) if fc else None
            if fc is not None and px is None:
                px = _mark_px(con, day, fc[0])
            close(short, px, "10:15 flip")  # flipped before cover prices were kept: closed, price unknown
    elif ms is not None:
        close(short, ms_px, "market stop")
    legs.append(short)
    re_ = ev.get("reentry")
    if re_ is not None and short["how"] == STOP_HOW and info("reentry").get("symbol") and _pos(re_[2]) and re_[1] is not None:
        rb = int(re_[1])
        L = leg("reentry_short", info("reentry")["symbol"], -1, float(re_[2]))
        L["entry_bar"] = rb
        cands = []
        r2 = ev.get("rstop2")
        if r2 is not None and r2[1] is not None:
            cands.append((int(r2[1]), 0, STOP_HOW, _pos(r2[2])))
        t2 = ev.get("target2")
        if t2 is not None and t2[1] is not None:
            cands.append((int(t2[1]), 0, TARGET_HOW, _pos(t2[2])))
        if ms_bar is not None and ms_bar >= rb and not (status == "flipped" and flip_on and ms_bar >= FLIP_BAR):
            cands.append((max(ms_bar, rb + 1), 1, "market stop", _pos(info("mstop").get("reentry_ltp"))))
        if status == "flipped" and flip_on and rb < FLIP_BAR:
            rc = ev.get("reentry_flip_cover")
            cands.append((FLIP_BAR, 2, "10:15 flip", _pos(rc[2]) if rc else None))
        if cands:
            _b, _p, how, px2 = min(cands, key=lambda c: (c[0], c[1]))
            close(L, px2, how)
        legs.append(L)
    if admin:
        # as at settle: the admin's long exists only if the admin, not the market stop, covered the short
        if (info("admin_reverse").get("mode") or "reverse") == "reverse" and short["how"] == "admin" and _pos(ev["admin_reverse"][2]):
            L = leg("admin_long", pick, 1, float(ev["admin_reverse"][2]))
            if "admin_close_long" in ev:
                close(L, ev["admin_close_long"][2], "admin")
            legs.append(L)
    elif flip_on and flip_sym and flip_px:
        L = leg("flip_long", flip_sym, 1, float(flip_px))
        rl, tl = ev.get("rstop_long"), ev.get("target_long")
        if rl is not None:
            close(L, _pos(rl[2]), STOP_HOW)
        elif tl is not None:
            close(L, _pos(tl[2]), TARGET_HOW)
        elif "admin_close_flip" in ev:
            close(L, _pos(ev["admin_close_flip"][2]), "admin")
        legs.append(L)
    if "admin_reshort" in ev and _pos(ev["admin_reshort"][2]):  # retired (25 Nov only); kept so that day still reads right
        L = leg("admin_short", pick, -1, float(ev["admin_reshort"][2]))
        if "admin_close_reshort" in ev:
            close(L, ev["admin_close_reshort"][2], "admin")
        legs.append(L)
    return legs


def _leg_net(day: int, L: dict, exit_px: float) -> float:
    """A live leg's net (lab costs) closed at exit_px, which already carries the fill's slippage."""
    q, e = L["qty"], L["entry"]
    costs = float(trade_costs(np.array([q * e]), np.array([q * exit_px]), np.array([L["side"]]), np.array([day]), True)[0])
    return L["side"] * (exit_px - e) * q - costs


def _other_books_realised(day: int, upto_hms: str | None = None) -> float:
    """The day's closed manual / list paper trades (data/manual_trades.json): their net, those closed by upto_hms if given."""
    from . import manual  # here, not at the top: manual is a small module the API and the watcher load on their own

    date = day_to_date(day).isoformat()
    return float(sum(float(r.get("net") or 0.0) for r in manual._load()
                     if r.get("day") == date and r.get("status") == "closed" and (upto_hms is None or str(r.get("exit_time") or "") <= upto_hms)))


def day_lock_state(day: int | None = None, con=None, cover: dict | None = None, upto_hms: str | None = None) -> dict:
    """The owner's day-loss lock (DAY_LOCK_RS): the day's realised paper P&L so far, Book A and the other books, and whether
    new positions are refused. `cover`: {symbol: price} at which Book A's still-open shorts are being covered right now
    (the 10:15 flip, an admin reversal): realised before the new position would open, so they count."""
    day = live.today_ist() if day is None else day
    lim = float(params_for(day).get("day_lock_rs") or 0.0)
    con = con or _db()
    book_a = 0.0
    r = con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (day,)).fetchone()
    if r and r[0] == "settled":
        book_a = float(con.execute("SELECT COALESCE(SUM(net), 0) FROM livex_trades WHERE day=?", (day,)).fetchone()[0])
    elif r:
        for L in _legs_today(con, day, tuple(r)):
            if L["closed"] and L["exit"] is not None:
                book_a += _leg_net(day, L, L["exit"])
            elif not L["closed"] and L["side"] < 0 and cover and cover.get(L["symbol"]):
                book_a += _leg_net(day, L, float(cover[L["symbol"]]) * (1 + L["slip"]))
    other = _other_books_realised(day, upto_hms)
    realised = book_a + other
    return {"day": day_to_date(day).isoformat(), "limit_rs": lim, "realised_rs": round(realised, 2), "book_a_rs": round(book_a, 2),
            "other_books_rs": round(other, 2), "locked": bool(lim > 0 and realised <= -lim)}


def mark() -> dict:
    """Every 30 s during the session: Book A's legs today at Groww's live prices (LTP), realised ones at their cover
    price, the average stock's move since 09:20 (the market stop watches 0.5%). Informational: the day's official result
    is still `settle`, priced from the 5-minute bars."""
    now = time.time()
    day, minute = live.today_ist(now), int(live.minute_ist(now))
    if not (9 * 60 + 22 <= minute <= 15 * 60 + 20):
        return {"status": "outside 09:22-15:20 IST"}
    con = _db()
    r = con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (day,)).fetchone()
    if not r or r[0] not in ("decided", "flipped"):
        return {"status": f"no open paper position ({r[0] if r else 'not decided'})"}
    status, skip, pick = r[0], r[1], r[2]
    rows = [x[0] for x in con.execute("SELECT symbol FROM livex_rows WHERE day=?", (day,))]
    px0 = dict(con.execute("SELECT symbol, px_0920 FROM livex_rows WHERE day=?", (day,)).fetchall())
    legs = _legs_today(con, day, tuple(r))
    q = _ltp_many(sorted(set(rows) | {L["symbol"] for L in legs}))
    moves = [q[s_] / px0[s_] - 1 for s_ in rows if s_ in q and px0.get(s_)]
    mkt = float(np.mean(moves)) if moves else np.nan
    squared = minute >= 15 * 60 + 15
    for L in legs:
        L["ltp"] = q.get(L["symbol"])
        if not L["closed"] and squared and L["ltp"] is not None:  # square-off: closed at the 15:15 price, settled from the bars
            L.update(closed=True, how="15:15 square-off", exit=L["ltp"] * (1 + L["slip"] * -L["side"]))
        px = L["exit"] if L["closed"] else L["ltp"]
        L["pnl"] = None if px is None else round(L["side"] * (px - L["entry"]) * L["qty"], 2)
    realised = sum(L["pnl"] or 0.0 for L in legs if L["closed"])
    unrealised = sum(L["pnl"] or 0.0 for L in legs if not L["closed"])
    running = realised + unrealised
    short_open = next((L for L in legs if L["side"] < 0 and not L["closed"]), None)  # the open short (09:20 pick or re-short)
    long_leg = next((L for L in legs if L["side"] > 0), None)
    out = {"day": day_to_date(day).isoformat(), "time": f"{minute // 60:02d}:{minute % 60:02d}", "phase": "skip" if skip else status,
           "mkt_move_since_0920": round(mkt, 5), "market_stop_at": params_for(day)["mstop"], "quotes": len(q), "realised": round(realised, 2),
           "open": round(unrealised, 2), "running_net_before_costs": round(running, 2),
           "legs": [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in L.items() if k != "slip"} for L in legs]}
    with con:
        con.execute("INSERT OR REPLACE INTO livex_marks(day, at, minute, phase, pick, pick_entry, pick_ltp, pick_qty, pick_pnl, mkt_move, "
                    "flip_symbol, flip_entry, flip_ltp, flip_qty, flip_pnl, running_net, n_quotes, legs) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (day, now, minute, out["phase"], pick,
                     short_open["entry"] if short_open else (legs[0]["entry"] if legs else None), q.get(pick) if pick else None,
                     short_open["qty"] if short_open else (legs[0]["qty"] if legs else None), short_open["pnl"] if short_open else None,
                     mkt if np.isfinite(mkt) else None, long_leg["symbol"] if long_leg else None, long_leg["entry"] if long_leg else None,
                     long_leg["ltp"] if long_leg else None, long_leg["qty"] if long_leg else None, long_leg["pnl"] if long_leg else None,
                     running, len(q), json.dumps(out["legs"])))
    log(json.dumps(out))
    return out


def ticks() -> dict:
    """Every open paper position (Book A legs, Book B legs, active and manual trades) at the live price: one LTP call,
    no writes. For the paper page's per-second strip; the official figures still come from the bars at settle."""
    now = time.time()
    day, minute = live.today_ist(now), live.minute_ist(now)
    con = _db()
    items: list[dict] = []
    r = con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (day,)).fetchone()
    phase = r[0] if r else "not decided"
    if r and minute < 15 * 60 + 15:  # after the square-off nothing of Book A is open
        for L in _legs_today(con, day, tuple(r)):
            if not L["closed"]:
                items.append({"book": "Book A", "leg": L["label"], "side": L["side"], "symbol": L["symbol"], "entry": round(L["entry"], 2), "qty": L["qty"]})
    # Book B is left off the strip at the admin's request (26 Nov); it still runs as a paper book (day logs show it)
    p = config.DATA / "manual_trades.json"
    if p.exists():
        from . import manual as _manual

        for m in _manual._load():
            if m.get("status") == "open":
                items.append({"book": "Active" if m.get("book") == "active" else "Manual", "leg": m["side"], "side": -1 if m["side"] == "short" else 1,
                              "symbol": m["symbol"], "entry": m["entry"], "qty": m["qty"], "entry_time": m.get("entry_time")})
    syms = sorted({it["symbol"] for it in items} | {"NIFTY"})
    q = _ltp_many(syms)
    total = 0.0
    for it in items:
        lt = q.get(it["symbol"])
        it["ltp"] = lt
        it["running_pnl"] = None if lt is None else round(it["side"] * (lt - it["entry"]) * it["qty"], 2)
        total += it["running_pnl"] or 0.0
    return {"at": now, "day": day_to_date(day).isoformat(), "phase": phase, "nifty": q.get("NIFTY"), "items": items, "running_total": round(total, 2)}


def bar_hm(b) -> str | None:
    if b is None:
        return None
    m = 9 * 60 + 20 + 5 * int(b)
    return f"{m // 60:02d}:{m % 60:02d}"


def _hms(t) -> str | None:
    return None if t is None else time.strftime("%H:%M:%S", time.gmtime(float(t) + config.IST_OFFSET_S))


def day_log(day: int) -> dict:
    """Everything recorded for one session, in order, for the admin's day-by-day log page: the 09:20 decision, the
    regime flags, the 10:15 flip, the market-stop checks, the admin's hand, Book A's legs, Book B's legs, the active and
    manual paper trades, and the running marks. Nothing is recomputed here."""
    con = _db()
    d = con.execute("SELECT * FROM livex_days WHERE day=?", (day,)).fetchone()
    date = day_to_date(day).isoformat()
    out: dict = {"day": date, "weekday": day_to_date(day).strftime("%a"), "book_a": None, "events": [], "book_b": [], "trades": [], "marks": []}
    if d:
        d = dict(d)
        flags = {}
        try:
            flags = json.loads(d.get("flags") or "{}")
        except Exception:  # noqa: BLE001
            pass
        out["book_a"] = {"status": d["status"], "skip": bool(d.get("skip")), "flags": flags, "model_year": d.get("model_year"), "n_rows": d.get("n_rows"),
                         "decided_at": _hms(d.get("decided_at")), "pick": d.get("pick"), "pick_px": d.get("pick_px"), "flip": None if d.get("flip") is None else bool(d["flip"]),
                         "flip_symbol": d.get("flip_symbol"), "flip_px": d.get("flip_px"), "flip_at": _hms(d.get("flip_at")), "settled_at": _hms(d.get("settled_at")),
                         "info": d.get("info")}
        legs = [dict(x) for x in con.execute("SELECT * FROM livex_trades WHERE day=? ORDER BY entry_bar", (day,))]
        for L_ in legs:
            L_["entry_time"], L_["exit_time"], L_["exit_reason"] = bar_hm(L_["entry_bar"]), bar_hm(L_["exit_bar"]), WHY.get(L_["why"], str(L_["why"]))
            for k in ("entry", "exit", "gross", "costs", "net"):
                L_[k] = round(float(L_[k]), 2)
        out["book_a"]["legs"] = legs
        out["book_a"]["net"] = round(sum(L_["net"] for L_ in legs), 2) if legs else None
        for e in con.execute("SELECT kind, at, bar, value, info FROM livex_events WHERE day=? ORDER BY at", (day,)):
            info = {}
            try:
                info = json.loads(e["info"]) if e["info"] else {}
            except Exception:  # noqa: BLE001
                info = {"text": e["info"]}
            out["events"].append({"kind": e["kind"], "time": _hms(e["at"]), "bar": e["bar"], "bar_time": bar_hm(e["bar"]), "value": e["value"], "info": info})
    for r in con.execute("SELECT * FROM livex_fast WHERE day=? ORDER BY entry_at", (day,)):
        r = dict(r)
        out["book_b"].append({"book": r["book"], "leg": r["leg"], "symbol": r["symbol"], "side": r["side"], "qty": r["qty"], "entry": round(r["entry"], 2),
                              "entry_time": _hms(r["entry_at"]), "exit": None if r["exit"] is None else round(r["exit"], 2), "exit_time": _hms(r["exit_at"]),
                              "why": r["why"], "gross": r["gross"], "costs": r["costs"], "net": r["net"]})
    p = config.DATA / "manual_trades.json"
    if p.exists():
        out["trades"] = [m for m in json.loads(p.read_text()) if m.get("day") == date]
    out["marks"] = [dict(x) for x in con.execute("SELECT minute, phase, pick_ltp, pick_pnl, mkt_move, flip_ltp, flip_pnl, running_net, n_quotes FROM livex_marks WHERE day=? ORDER BY minute", (day,))]
    for m in out["marks"]:
        m["time"] = f"{m['minute'] // 60:02d}:{m['minute'] % 60:02d}"
    return out


def log_days() -> list[dict]:
    """Every session with anything recorded, newest first, with its Book A status and net: the log page's index."""
    con = _db()
    days = {int(x[0]) for x in con.execute("SELECT day FROM livex_days")}
    days |= {int(x[0]) for x in con.execute("SELECT DISTINCT day FROM livex_fast")}
    p = config.DATA / "manual_trades.json"
    if p.exists():
        for m in json.loads(p.read_text()):
            try:
                days.add((dt.date.fromisoformat(m["day"]) - dt.date(1970, 1, 1)).days)
            except Exception:  # noqa: BLE001
                pass
    net = dict(con.execute("SELECT day, SUM(net) FROM livex_trades GROUP BY day").fetchall())
    st = dict(con.execute("SELECT day, status FROM livex_days").fetchall())
    skip = dict(con.execute("SELECT day, skip FROM livex_days").fetchall())
    return [{"day": day_to_date(x).isoformat(), "weekday": day_to_date(x).strftime("%a"), "status": st.get(x), "skip": bool(skip.get(x)),
             "book_a_net": None if net.get(x) is None else round(float(net[x]), 2)} for x in sorted(days, reverse=True)]


def report() -> dict:
    con = _db()
    D = pd.read_sql_query("SELECT * FROM livex_days ORDER BY day", con)
    T = pd.read_sql_query("SELECT * FROM livex_trades", con)
    daily = T.groupby("day").net.sum().reindex(D[D.status == "settled"].day, fill_value=0.0)
    mo = daily.groupby(pd.to_datetime(daily.index, unit="D").to_period("M")).sum()
    eq = daily.cumsum()
    mk = con.execute("SELECT * FROM livex_marks WHERE day=? ORDER BY minute DESC LIMIT 1", (live.today_ist(),)).fetchone()
    marks = [dict(x) for x in con.execute("SELECT minute, running_net, mkt_move, pick_ltp FROM livex_marks WHERE day=? ORDER BY minute", (live.today_ist(),))]
    adm = {int(x[0]) for x in con.execute("SELECT DISTINCT day FROM livex_events WHERE kind='admin_reverse'")}  # the admin's hand, not the rule's flip
    S = D[D.status == "settled"]  # counts are of finished sessions; today joins them once settled
    ev_today = [{"kind": k, "at": at, "bar": bar, "value": val} for k, at, bar, val in
                con.execute("SELECT kind, at, bar, value FROM livex_events WHERE day=? ORDER BY at", (live.today_ist(),))]
    mkd = dict(mk) if mk else None
    if mkd is not None:
        try:
            mkd["legs"] = json.loads(mkd["legs"]) if mkd.get("legs") else None
        except Exception:  # noqa: BLE001
            mkd["legs"] = None
    return {"mark": mkd, "marks_today": marks,
            "sessions": {k: int(v) for k, v in D.status.value_counts().items()}, "skip_days": int(S.skip.fillna(0).sum()),
            "flip_days": int(S[(S.skip.fillna(0) == 0) & ~S.day.isin(adm)].flip.fillna(0).sum()), "admin_days": int(S.day.isin(adm).sum()),
            "events_today": ev_today,
            "net_rs": round(float(daily.sum())), "pct_of_book": round(float(daily.sum() / BOOK * 100), 2),
            "per_month_pct": {str(k): round(float(v / BOOK * 100), 2) for k, v in mo.items()},
            "day_win_rate": round(float((daily > 0).mean()), 3) if len(daily) else None, "worst_day_rs": round(float(daily.min())) if len(daily) else None,
            "max_fall_rs": round(float((eq.cummax().clip(lower=0) - eq).max())) if len(daily) else None,
            "days": [{"day": day_to_date(int(r.day)).isoformat(), "pick": r.pick, "skip": bool(r.skip), "flip": r.flip_symbol if r.flip and not r.skip else None,
                      "net": round(float(daily.get(r.day, 0.0)))} for r in D.itertuples()][-15:]}


def all_books(manual: list[dict]) -> dict:
    """Every paper book together, by session: Book A's settled days (a regime skip counts as ₹0) plus the active and
    manual paper trades that have closed, on their own day. The admin's headline; each book keeps its own record, and
    open positions are left out until they close (the live strip shows them)."""
    con = _db()
    D = pd.read_sql_query("SELECT day, status FROM livex_days ORDER BY day", con)
    T = pd.read_sql_query("SELECT day, net FROM livex_trades", con)
    a = T.groupby("day").net.sum()
    book_a = {int(d): float(a.get(d, 0.0)) for d in D[D.status == "settled"].day}
    # "active" = the automatic all-day scan book (its entries are the program's, whoever closed them);
    # "manual" = trades the admin asked for by hand
    by: dict[str, dict[int, float]] = {"active": {}, "manual": {}}
    n_by = {"active": 0, "manual": 0}
    n_open = 0
    for m in manual:
        if m.get("status") == "open":
            n_open += 1
            continue
        if m.get("status") != "closed" or m.get("net") is None:
            continue
        k = "active" if m.get("book") == "active" else "manual"
        d = (dt.date.fromisoformat(str(m["day"])) - dt.date(1970, 1, 1)).days
        by[k][d] = by[k].get(d, 0.0) + float(m["net"])
        n_by[k] += 1
    act, man = by["active"], by["manual"]
    days = sorted(set(book_a) | set(act) | set(man))
    if not days:
        return {"net_rs": 0.0, "book_a_rs": 0.0, "active_rs": 0.0, "manual_rs": 0.0, "other_rs": 0.0, "sessions": 0, "active_trades": 0,
                "manual_trades": 0, "other_trades": 0, "open_trades": n_open, "win_rate": None, "worst_day_rs": None, "max_fall_rs": None, "days": []}
    tot = pd.Series([book_a.get(d, 0.0) + act.get(d, 0.0) + man.get(d, 0.0) for d in days], index=days)
    # Net and the split count every closed trade at once; the day-level figures (sessions, winning days, worst day,
    # largest fall) only finished days: today joins them once Book A has settled it, never as a half day with Book A at 0.
    today = live.today_ist()
    fin = tot.loc[[d for d in days if d < today or d in book_a]]
    eq = fin.cumsum()
    return {"net_rs": round(float(tot.sum()), 2), "book_a_rs": round(sum(book_a.values()), 2), "active_rs": round(sum(act.values()), 2),
            "manual_rs": round(sum(man.values()), 2), "other_rs": round(sum(act.values()) + sum(man.values()), 2),
            "sessions": len(fin), "today_open_day": bool(days and days[-1] >= today and days[-1] not in book_a),
            "active_trades": n_by["active"], "manual_trades": n_by["manual"], "other_trades": n_by["active"] + n_by["manual"],
            "open_trades": n_open, "win_rate": round(float((fin > 0).mean()), 3) if len(fin) else None,
            "worst_day_rs": round(float(fin.min()), 2) if len(fin) else None,
            "max_fall_rs": round(float((eq.cummax().clip(lower=0) - eq).max()), 2) if len(fin) else None,
            "days": [{"day": day_to_date(d).isoformat(), "book_a": round(book_a.get(d, 0.0), 2), "active": round(act.get(d, 0.0), 2),
                      "manual": round(man.get(d, 0.0), 2), "other": round(act.get(d, 0.0) + man.get(d, 0.0), 2), "total": round(float(tot[d]), 2)}
                     for d in days]}


# ------------------------------------------------------------ live executor (the website's real-money mirror of book A)
def bar_close_minute(i: int) -> int:
    """IST minute at which 5-minute bar i closes (bar 0 closes 09:20, FLIP_BAR 10:15, EXIT_BAR 15:15)."""
    return config.SESSION_OPEN + 5 * (i + 1)


def mstop_bar_due(now: float | None = None) -> int | None:
    """The bar (1..MSTOP_LAST_BAR) whose close was MSTOP_WINDOW_S seconds ago, or None."""
    m = live.minute_ist(now)
    i = int((m - config.SESSION_OPEN) // 5) - 1
    if not 1 <= i <= MSTOP_LAST_BAR:
        return None
    since = (m - bar_close_minute(i)) * 60.0
    return i if MSTOP_WINDOW_S[0] <= since <= MSTOP_WINDOW_S[1] else None


def market_stop_check(now: float | None = None, con=None) -> dict:
    """Book A's market stop, live, for the website's executor: at each 5-minute close from 09:25 to 15:10, the average
    stock's move since the 09:20 close, with Groww's live prices a few seconds after the close standing in for the bar's
    close (`settle` still prices the paper record from the bars, so the two can differ by a bar now and then). Once the
    move reaches MSTOP the short is to be covered: recorded ONCE as the day's 'mstop' event in livex_events. Every
    completed check also refreshes the day's 'mstop_check' row: the watcher's heartbeat, which the executor watches so
    a dead or blind watcher never leaves a real short without its stop.
    'checked' False: not at a bar close, or too few quotes (the session loop tries again within the window)."""
    now = now if now is not None else time.time()
    i = mstop_bar_due(now)
    if i is None:
        return {"checked": False, "why": "not at a bar close"}
    day = live.today_ist(now)
    con = con if con is not None else _db()
    r = con.execute("SELECT status, skip, pick, flip FROM livex_days WHERE day=?", (day,)).fetchone()
    if not r or r[0] not in ("decided", "flipped") or r[1] or not r[2]:
        return {"checked": True, "bar": i, "why": "no open short"}
    if r[0] == "flipped" and r[3] and i > FLIP_BAR:
        return {"checked": True, "bar": i, "why": "the short was covered by the 10:15 flip"}
    if con.execute("SELECT 1 FROM livex_events WHERE day=? AND kind='mstop'", (day,)).fetchone():
        return {"checked": True, "bar": i, "why": "already stopped"}
    px0 = {s_: float(p) for s_, p in con.execute("SELECT symbol, px_0920 FROM livex_rows WHERE day=?", (day,)) if p}
    q = _ltp_many(list(px0))
    moves = [q[s_] / p - 1 for s_, p in px0.items() if q.get(s_) and q[s_] > 0]
    if not px0 or len(moves) < max(live.MIN_ROWS, 0.8 * len(px0)):
        return {"checked": False, "bar": i, "why": f"only {len(moves)} of {len(px0)} quotes"}
    mkt = float(np.mean(moves))
    ms = params_for(day)["mstop"]
    hit = ms > 0 and mkt >= ms  # a learned rule may switch the market stop off (ms 0)
    out = {"checked": True, "bar": i, "mkt": round(mkt, 5), "stop": hit}
    pick_ltp = q.get(r[2]) if q.get(r[2]) and q[r[2]] > 0 else None
    re_ev = con.execute("SELECT info FROM livex_events WHERE day=? AND kind='reentry'", (day,)).fetchone()
    re_sym = (json.loads(re_ev[0] or "{}").get("symbol") if re_ev else None)
    info = json.dumps({"quotes": len(moves), "rows": len(px0), "pick": r[2], "pick_ltp": pick_ltp,
                       **({"reentry": re_sym, "reentry_ltp": q.get(re_sym)} if re_sym else {})})
    with con:
        con.execute("INSERT OR REPLACE INTO livex_events(day, kind, at, bar, value, info) VALUES(?,?,?,?,?,?)",
                    (day, "mstop_check", time.time(), i, mkt, info))
        if hit:
            con.execute("INSERT OR IGNORE INTO livex_events(day, kind, at, bar, value, info) VALUES(?,?,?,?,?,?)",
                        (day, "mstop", time.time(), i, mkt, info))
    if hit:
        m = bar_close_minute(i)
        log(f"MARKET STOP at the {m // 60:02d}:{m % 60:02d} close: the average stock is up {mkt:.2%} since 09:20 — cover the short")
        if pick_ltp is None:  # after the commit, so the executor already sees the stop: the cover price, for the live card
            try:
                p2 = _pos(_ltp_many([r[2]]).get(r[2]))
                if p2 is not None:
                    with con:
                        con.execute("UPDATE livex_events SET info=? WHERE day=? AND kind='mstop'",
                                    (json.dumps({"quotes": len(moves), "rows": len(px0), "pick": r[2], "pick_ltp": p2}), day))
            except Exception as e:  # noqa: BLE001  the card falls back to the marks
                log(f"pick quote for the stop failed: {e}")
    return out


def rupee_stop_check(now: float | None = None, con=None) -> dict:
    """The owner's ₹5,000 stop (paper), at each 5-minute close, from the completed bars, exactly as settle() prices it.
    Each is recorded once, with the bar and the raw trigger price (or the bar's open when it gapped through):
    - 'rstop': the 09:20 short is ₹5,000 down;
    - 'reentry': the next-ranked stock is shorted at that bar's close;
    - 'rstop2': the re-entry is ₹5,000 down;
    - 'rstop_long': the flip's long is ₹5,000 down;
    - from TARGET_FROM, 'target' / 'target2' / 'target_long': the same legs ₹5,000 in profit (booked; no re-entry).
    Paper only: today_state() (the real-money executor's feed) does not report these."""
    now = now if now is not None else time.time()
    i = mstop_bar_due(now)
    if i is None:
        return {"checked": False, "why": "not at a bar close"}
    day = live.today_ist(now)
    pp = params_for(day)
    if pp["stop_rs"] <= 0 and pp["target_rs"] <= 0:
        return {"checked": True, "bar": i, "why": "no ₹ stop or target in force today"}
    con = con if con is not None else _db()
    r = con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (day,)).fetchone()
    if not r or r[0] not in ("decided", "flipped") or r[1] or not r[2]:
        return {"checked": True, "bar": i, "why": "no Book A position"}
    ev = {k: (bar, val) for k, bar, val in con.execute("SELECT kind, bar, value FROM livex_events WHERE day=?", (day,))}
    if "admin_reverse" in ev:
        return {"checked": True, "bar": i, "why": "the admin took the short over"}
    legs = {L["leg"]: L for L in _legs_today(con, day, tuple(r))}
    flip_on = r[0] == "flipped" and bool(r[4])
    ms_bar = int(ev["mstop"][0]) if "mstop" in ev and ev["mstop"][0] is not None else None
    nxt = next_pick(con, day, r[2]) if "rstop" not in ev and pp["reentries"] and pp["stop_rs"] > 0 else None
    want = sorted({L["symbol"] for L in legs.values()} | ({nxt} if nxt else set()))
    P = _partial_paths(day, want, i)
    done: list[dict] = []

    tg_on = pp["target_rs"] > 0

    def scan(L: dict, b0: int, b1: int) -> tuple[int, float, str] | None:
        """The first bar that reaches the ₹ stop ('stop') or, from TARGET_FROM, the ₹ target ('target'), in
        live._walk_live's order: a gap through the stop, a gap through the target, the stop touched, the target touched."""
        a = P.get(L["symbol"])
        if a is None:
            return None
        sd = L["side"]
        # a short: stop at entry + ₹stop / qty, target at entry − ₹target / qty (a long: the other way round)
        sp = L["entry"] - sd * pp["stop_rs"] / L["qty"] if pp["stop_rs"] > 0 else (np.inf if sd < 0 else -np.inf)
        tp = L["entry"] + sd * pp["target_rs"] / L["qty"] if tg_on else None
        for b in range(b0 + 1, min(b1, a.shape[1] - 1) + 1):
            o, hi, lo = float(a[0, b]), float(a[1, b]), float(a[2, b])
            if sd < 0:
                if o >= sp:
                    return b, o, "stop"
                if tp is not None and o <= tp:
                    return b, o, "target"
                if hi >= sp:
                    return b, float(sp), "stop"
                if tp is not None and lo <= tp:
                    return b, float(tp), "target"
            else:
                if o <= sp:
                    return b, o, "stop"
                if tp is not None and o >= tp:
                    return b, o, "target"
                if lo <= sp:
                    return b, float(sp), "stop"
                if tp is not None and hi >= tp:
                    return b, float(tp), "target"
        return None

    def record(kind: str, bar: int, px: float, what: dict) -> None:
        with con:
            con.execute("INSERT OR IGNORE INTO livex_events(day, kind, at, bar, value, info) VALUES(?,?,?,?,?,?)",
                        (day, kind, time.time(), bar, px, json.dumps(what)))
        done.append({"kind": kind, "bar": bar, "px": round(px, 2), **what})
        m = bar_close_minute(bar)
        log(f"₹{pp['target_rs' if kind.startswith('target') else 'stop_rs']:,.0f} {'TARGET' if kind.startswith('target') else 'STOP'} ({kind}) at the {m // 60:02d}:{m % 60:02d} close: {json.dumps(what)} @ {px:.2f}")

    sh = legs.get("short")
    if sh and "rstop" not in ev and "target" not in ev:
        end = min(i, FLIP_BAR if flip_on else i, ms_bar if ms_bar is not None else i)
        hit = scan(sh, 0, end)
        if hit and hit[2] == "target":
            record("target", hit[0], hit[1], {"symbol": r[2]})
        elif hit:
            b, px, _ = hit
            record("rstop", b, px, {"symbol": r[2]})
            if nxt and nxt in P and b < (FLIP_BAR if flip_on else EXIT_BAR) and P[nxt].shape[1] > b:
                record("reentry", b, float(P[nxt][3, b]), {"symbol": nxt})
    rl = legs.get("reentry_short")
    if rl and "rstop2" not in ev and "target2" not in ev and rl.get("entry_bar") is not None:
        rb = int(rl["entry_bar"])
        end = min(i, FLIP_BAR if flip_on and rb < FLIP_BAR else i, ms_bar if ms_bar is not None and ms_bar > rb else i)
        hit = scan(rl, rb, end)
        if hit:
            record("target2" if hit[2] == "target" else "rstop2", hit[0], hit[1], {"symbol": rl["symbol"]})
    fl = legs.get("flip_long")
    if fl and flip_on and not fl["closed"] and "rstop_long" not in ev and "target_long" not in ev:
        hit = scan(fl, FLIP_BAR, i)
        if hit:
            record("target_long" if hit[2] == "target" else "rstop_long", hit[0], hit[1], {"symbol": fl["symbol"]})
    return {"checked": True, "bar": i, "events": done}


def today_state(now: float | None = None) -> dict:
    """Today's book A decisions for the website's executor: the 09:20 pick, the 10:15 flip (only when decided live) and the
    market stop. Read-only: it never creates or migrates a table, so polling it every few seconds costs no write."""
    import sqlite3

    now = now if now is not None else time.time()
    day = live.today_ist(now)
    out = {"as_of": now, "day": day, "date": day_to_date(day).isoformat(), "minute": round(live.minute_ist(now), 4),
           "status": None, "skip": None, "pick": None, "pick_px": None, "decided_at": None, "late": False,
           "flip": None, "mstop": None, "mstop_check": None, "settled_at": None, "last_mark_at": None, "book": BOOK,
           "mstop_at": params_for(day)["mstop"]}
    with db.tx() as con:
        try:
            r = con.execute("SELECT status, skip, pick, pick_px, decided_at, flip_at, flip, flip_symbol, flip_px, settled_at, info "
                            "FROM livex_days WHERE day=?", (day,)).fetchone()
        except sqlite3.OperationalError:  # no livex table yet: nothing decided
            return out
        if r:
            try:
                info = json.loads(r[10]) if r[10] else {}
            except ValueError:
                info = {}
            out.update(status=r[0], skip=None if r[1] is None else bool(r[1]), pick=r[2], pick_px=r[3], decided_at=r[4],
                       late=bool(info.get("late")), settled_at=r[9])
            if r[5] is not None and r[6] is not None:  # decided live at 10:15, not worked out later by settle()
                out["flip"] = {"at": r[5], "do": bool(r[6]), "symbol": r[7], "px": r[8]}
        try:
            for kind, at, bar, value in con.execute("SELECT kind, at, bar, value FROM livex_events WHERE day=? AND kind IN ('mstop', 'mstop_check')", (day,)):
                out[kind] = {"at": at, "bar": bar, "move": value}
        except sqlite3.OperationalError:  # the events table arrives with the first session after this release
            pass
        try:
            mk = con.execute("SELECT MAX(at) FROM livex_marks WHERE day=?", (day,)).fetchone()
            out["last_mark_at"] = mk[0] if mk else None
        except sqlite3.OperationalError:
            pass
    try:  # never let the active book's records blank Book A's feed
        out["active"] = active_today(day)
    except Exception as e:  # noqa: BLE001
        out["active"] = []
        log(f"active_today failed: {e}")
    try:  # the active book's heartbeat (active.py), for the executor's fail-safe
        b = json.loads((config.DATA / "active_beat.json").read_text())
        out["active_beat"] = float(b["at"]) if b.get("day") == day_to_date(day).isoformat() else None
    except Exception:  # noqa: BLE001
        out["active_beat"] = None
    return out


def active_today(day: int) -> list[dict]:
    """The active (auto) book's trades on `day`, in order, for the website's executor to send to the accounts
    (entered_at and exited_at in epoch seconds). Read-only; an unreadable file gives an empty list.

    Every trade of the day is served, those before an admin's fresh start too: the executor matches a trade to the
    accounts' position by symbol and entry time, so a trade the fresh start closed must stay visible (closed) for the
    accounts to close it as well; the accounts take at most four a day whatever the book's own count."""
    from . import manual

    base = day * 86_400 - config.IST_OFFSET_S
    date = day_to_date(day).isoformat()

    def epoch(hms: str | None) -> float | None:
        try:
            h, m, s_ = (int(x) for x in str(hms).split(":"))
            return float(base + h * 3600 + m * 60 + s_)
        except Exception:  # noqa: BLE001
            return None

    try:
        rows = [r for r in manual._load() if r.get("book") == "active" and r.get("day") == date]
    except Exception:  # noqa: BLE001
        return []
    out = []
    for r in sorted(rows, key=lambda r: str(r.get("entry_time") or "")):
        at = epoch(r.get("entry_time"))
        if at is None or not r.get("entry"):
            continue
        if r.get("status") not in ("open", "closed") or not r.get("symbol"):
            continue
        out.append({"symbol": r["symbol"], "side": "short" if r.get("side") == "short" else "long", "status": "closed" if r.get("status") == "closed" else "open",
                    "entered_at": at, "entry": float(r["entry"]), "exited_at": epoch(r.get("exit_time")) if r.get("status") == "closed" else None,
                    "exit": r.get("exit"), "why": r.get("why")})
    return out


# ------------------------------------------------------------ parity with the backtest engine
def replay(day: int, models: dict | None = None) -> dict:
    """Run the whole day (09:20 decision, 10:15 flip, settlement) from stored data for a PAST session, as the live code
    would have, and return the legs and the net; compare with exp/search's engine for the same variant."""
    date = day_to_date(day)
    models = models or load_models(date.year)
    d = dtm.load()
    p = d["p"]
    keep = p.days < day
    t = int(np.searchsorted(p.days, day))
    assert p.days[t] == day, "no daily bar for that day"
    opens_full = {s: float(p.O[t, j]) for j, s in enumerate(p.symbols) if np.isfinite(p.O[t, j])}
    bench_open = float(p.bench_o[t])
    d = {**d, "p": type(p)(p.days[keep], p.symbols, p.O[keep], p.H[keep], p.L[keep], p.C[keep], p.V[keep], p.bench_o[keep], p.bench_c[keep], p.actions),
         "deliv": d["deliv"][keep], "oi": {k: v[keep] for k, v in d["oi"].items()}}
    syms = live.candidates(d, day)
    hab = habits(syms, day)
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
    nf = nifty_first(day, bars.pop("NIFTY", None))
    opens = {s: v for s, v in opens_full.items() if s in bars}
    df = full_features(d, day, bars, bench_open, hab, nf, models, opens=opens)
    flags = regime_flags(models, day, nf[1], float(df.m_first_up.iloc[0]))
    pick = df.sort_values("score", kind="stable").iloc[0]
    P = {s: a for s, a in P.items() if s in set(df.symbol)}
    legs = price_day(day, pick.symbol, flags["skip"], P)
    return {"day": date.isoformat(), "rows": int(len(df)), "pick": pick.symbol, "skip": flags["skip"], "flags": flags,
            "legs": [(l_["leg"], l_["symbol"], round(l_["net"], 2), WHY.get(l_["why"])) for l_ in legs], "net": round(sum(l_["net"] for l_ in legs), 2)}
