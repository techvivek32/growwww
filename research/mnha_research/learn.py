"""Self-learning engine for Book A's PAPER trading (the owner's instruction, 7 Dec 2026: "learn every day, don't repeat
a mistake, learn rules, stocks, market and entry/exit points, for maximum profit"). Paper only: nothing here can place an
order, and the website's real-money executor never reads the learned rules.

Every weekday at 08:25 IST, after the morning data build (`python -m mnha_research learn`):
  1. Learning set: every session since 2022 replayed with Book A's three models, each year scored by models fitted only on
     earlier years (walk-forward), on the live panel (data/lab). A session is added once and never rewritten, as a live
     decision is made once.
  2. Rules: every combination of the ₹ stop, the ₹ profit target, the re-entry, the market stop, the 10:15 flip, the
     regime skip and the "mistake guards" (livex.guard_hit) is priced for every session with livex.price_day, the same
     code that settles the paper book.
  3. Learning without hindsight: each month the rules are chosen from earlier sessions only (lcb of the daily P&L), and
     judged on the month that follows; that out-of-sample record is what the learner is trusted on.
  4. Promotion gate: the learner's current choice replaces the paper rules only if, over the last ~250 sessions out of
     sample, the learning procedure beat the rules in force by a margin, with no larger drawdown in rupees, and still beat
     them with 5 bps more slippage. At most one change a week. Every decision is kept in data/learn/.
  5. Journal and mistakes: every settled paper trade is recorded with its context and what closed it; the losses are
     classed (₹ stop, market stop, 10:15 flip, held to 15:15) for the guards and later rules to learn from.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
import multiprocessing
import time
from concurrent.futures import ProcessPoolExecutor

import joblib
import numpy as np
import pandas as pd

from . import config, lab, livex
from .validation import day_to_date

DIR = config.DATA / "learn"
EPOCH = dt.date(1970, 1, 1)
START = (dt.date(2022, 1, 1) - EPOCH).days
SELECT_FROM = dt.date(2023, 1, 1)
GRID = {"stop_rs": [0.0, 3000.0, 5000.0, 7500.0, 10000.0, 15000.0, 20000.0], "target_rs": [0.0, 4000.0, 5000.0, 7500.0, 10000.0], "reentries": [0, 1],
        "mstop": [0.0, 0.004, 0.005, 0.0075], "flip_thr": [None, 0.0025, 0.005]}
SKIPS = {"regime": [True, False], "guard": [None, "close_call", "nifty_gap_up", "pick_gapped", "yday_loser", "yday_gainer",
                                            "news_good", "reco_up", "deal_buy", "sector_good"]}
# Guards built on the morning news agent's own sources (from 8 Dec 2026): selectable only once that many sessions carry them.
# news_good also has history: Business Today's pre-open stories since 2021 (data/news_agent/bt_stories.csv).
AGENT_GUARDS = {"reco_up", "deal_buy", "sector_good"}
MIN_AGENT_SESSIONS = 40
WINDOW = 250  # sessions the gate looks back over
# Capital protection (the owner's priority since 27 Nov 2026, a no-stop flip day lost Rs 15k): the learner may pick any rule
# set EXCEPT one without a Rs stop. Rule sets without a stop are still priced, for comparison, but never chosen.
REQUIRE_STOP = True
MARGIN_RS = 10_000.0
MARGIN_SHARE = 0.05
DD_TOL = 1.10
STRESS_BPS = 5.0
MIN_GAP_SESSIONS = 5
WORKERS = 3


def _d(day: int) -> str:
    return day_to_date(int(day)).isoformat()


def base_combos() -> list[dict]:
    out = []
    for st, tg, re_, ms, fl in itertools.product(*GRID.values()):
        if re_ and not st:
            continue  # a re-entry follows only a ₹ stop
        out.append({"stop_rs": st, "target_rs": tg, "reentries": re_, "mstop": ms, "flip_thr": fl})
    return out


def all_combos() -> list[dict]:
    return [{**b, "regime": rg, "guard": g} for b in base_combos() for rg, g in itertools.product(*SKIPS.values())]


def grid_key() -> str:
    return hashlib.sha256(json.dumps([GRID, SKIPS, livex.FLIP_BAR, livex.FLIP_MIN_PX, lab.SLIP_BPS, "data_guard_v1", livex.JUMP_MAX,
                                      livex.JUMP_WINDOW], default=str).encode()).hexdigest()[:12]


# ------------------------------------------------------------------ 1. the learning set
def _scores(L: lab.Lab) -> np.ndarray:
    """Book A's ENS3 score for every panel row of 2022 on: year Y by models fitted on the rows before Y (cached per year)."""
    y = lab.demean(L, lab.ret(L, 0, lab.NB - 1))
    fb = livex.fbv_features(L)
    X = {"base": lab.matrix(L, lab.F_STAGE2), "ext": lab.matrix(L, livex.F_EXT),
         "fbv": np.column_stack([lab.matrix(L, lab.F_STAGE2), fb[livex.B_VOL].to_numpy(dtype=np.float32)])}
    day = L.df.day.to_numpy()
    score = np.full(len(day), np.nan)
    for Y in sorted({int(v) for v in L.year if v >= 2022}):
        te = L.year == Y
        ok = (L.year < Y) & np.isfinite(y)
        path = DIR / f"models_{Y}.joblib"
        saved = joblib.load(path) if path.exists() else None
        if livex.model_path(Y).exists():
            M = livex.load_models(Y)["models"]  # the year the paper session trades: its own frozen models, so the replay picks alike
        elif saved is not None and saved["rows"] == int(ok.sum()):
            M = saved["models"]
        else:
            M = {k: livex._fit(X[k], y, ok) for k in X}
            joblib.dump({"models": M, "rows": int(ok.sum()), "fitted_at": time.time()}, path)
        z = []
        for k in ("base", "ext", "fbv"):
            s = pd.Series(M[k].predict(X[k][te]))
            g = s.groupby(day[te])
            z.append(((s - g.transform("mean")) / g.transform("std")).to_numpy())
        score[te] = np.mean(z, axis=0)
    return score


def _regime_skip(L: lab.Lab) -> dict[int, bool]:
    """livex.regime_flags for every session: NIFTY's gap and the first bar's breadth in the top 20% of all earlier sessions,
    Monday; two of three skip the day."""
    sess = L.df.groupby("day").agg(n_gap=("n_gap", "first"), up=("m_first_up", "first")).sort_index()
    out = {}
    for d, r in sess.iterrows():
        hist = sess[sess.index < d]
        f = [day_to_date(int(d)).weekday() == 0, False, False]
        if len(hist) >= 60:
            f[1] = bool(np.isfinite(r.n_gap) and r.n_gap > hist.n_gap.quantile(0.8))
            f[2] = bool(r.up > hist.up.quantile(0.8))
        out[int(d)] = sum(f) >= 2
    return out


_W: dict = {}  # the panel's bars, set in the parent before the workers fork (shared, not copied)


def _sim_day(task: tuple) -> tuple[int, list[float], dict]:
    """Every base rule combination's net for one session (livex.price_day), plus the day's pick and guard features."""
    day, rows, syms, score, n_gap, gap920, p_r1, newsf, slip_bps = task
    P = {s: np.stack([_W["o"][r], _W["h"][r], _W["l"][r], _W["c"][r], _W["v"][r]]).astype(np.float64) for s, r in zip(syms, rows)}
    order = np.argsort(np.where(np.isfinite(score), score, np.inf), kind="stable")
    pick, nxt = syms[order[0]], syms[order[1]]
    flips = {thr: livex.flip_decision(P, thr) for thr in GRID["flip_thr"]}
    nets = []
    for b in base_combos():
        legs = livex.price_day(day, pick, False, P, flips[b["flip_thr"]], slip_bps=slip_bps, rstop_rs=b["stop_rs"],
                               next_pick=nxt if b["reentries"] else None, target_rs=b["target_rs"], mstop=b["mstop"])
        nets.append(float(sum(L_["net"] for L_ in legs)))
    df = pd.DataFrame({"symbol": syms, "score": score, "n_gap": n_gap, "gap920": gap920, "p_r1": p_r1})
    for c in ("news_score", "reco_upside", "deal_buy", "sector_score"):
        df[c] = [newsf["stocks"].get(s, {}).get(c) for s in syms]
    feats = {"pick": pick, "next": nxt, "has_agent": bool(newsf["agent"]), **{g: bool(livex.guard_hit(g, df)) for g in SKIPS["guard"] if g}}
    return day, nets, feats


_P: dict = {}


def _daily():
    """The daily panel (adjusted closes), for the data-safety rule (livex.data_suspects), loaded once per run."""
    if "p" not in _P:
        from . import daytrade as dtm

        _P["p"] = dtm.load()["p"]
    return _P["p"]


def _tasks(L: lab.Lab, score: np.ndarray, days: list[int], slip_bps: float = lab.SLIP_BPS) -> list[tuple]:
    df = L.df
    out = []
    p = _daily()
    syms_all = df.symbol.to_numpy()
    for d in days:
        rows = np.nonzero(df.day.to_numpy() == d)[0]
        sus = livex.data_suspects(p, int(d))
        if sus:  # untrustworthy price history: out of the day's ranking, as in the live decision
            rows = rows[~np.isin(syms_all[rows], list(sus))]
        if len(rows) < 30 or int(np.isfinite(score[rows]).sum()) < 2:
            continue
        p_r1 = df.p_r1.to_numpy()[rows] if "p_r1" in df else np.full(len(rows), np.nan)
        out.append((d, rows, df.symbol.to_numpy()[rows].tolist(), score[rows], df.n_gap.to_numpy()[rows], df.gap920.to_numpy()[rows], p_r1,
                    news_features(d), slip_bps))
    return out


def _run(L: lab.Lab, tasks: list[tuple]) -> list:
    if not tasks:
        return []
    _W.update(o=L.o, h=L.h, l=L.l, c=L.c, v=L.v)
    if WORKERS <= 1 or len(tasks) < 40:
        return [_sim_day(t) for t in tasks]
    with ProcessPoolExecutor(WORKERS, mp_context=multiprocessing.get_context("fork")) as ex:
        return list(ex.map(_sim_day, tasks, chunksize=8))


def update_set(today: int) -> dict:
    """Add every completed session not yet in the learning set (append-only), all of them when the rule grid changed."""
    DIR.mkdir(parents=True, exist_ok=True)
    f = DIR / "set.npz"
    key = grid_key()
    old = dict(np.load(f, allow_pickle=True)) if f.exists() else None
    if old is not None and str(old["key"]) != key:
        old = None
    L = lab.load(final=True)
    have = set(old["days"].tolist()) if old is not None else set()
    todo = sorted(int(d) for d in np.unique(L.df.day.to_numpy()) if START <= d < today and int(d) not in have)
    if not todo:
        return {"added": 0, "sessions": len(have)}
    score = _scores(L)
    np.save(DIR / "sessions.npy", np.unique(L.df.day.to_numpy()))
    _BT.clear()
    res = _run(L, _tasks(L, score, todo))
    skip = _regime_skip(L)
    days = np.array([r[0] for r in res], dtype=np.int64)
    nets = np.array([r[1] for r in res], dtype=np.float64).reshape(len(res), len(base_combos()))
    feats = [r[2] for r in res]
    reg = np.array([skip.get(int(d), False) for d in days])
    if old is not None:
        days, nets = np.concatenate([old["days"], days]), np.vstack([old["nets"], nets])
        reg, feats = np.concatenate([old["regime_skip"], reg]), list(old["feats"]) + feats
    o = np.argsort(days, kind="stable")
    np.savez(f, key=key, days=days[o], nets=nets[o], regime_skip=reg[o], feats=np.array([feats[i] for i in o], dtype=object))
    return {"added": len(res), "sessions": len(days)}


# ------------------------------------------------------------------ news, per session (history + the agent's mornings)
_BT: dict = {}


def _bt_history() -> dict[int, dict[str, int]]:
    """{session day: {symbol: summed good/bad score}} of Business Today stories published after the previous session's 15:30
    and at or before 09:15 (lastmod), counting stories that name at most news.MAX_SYMS stocks, as news.py does."""
    if _BT:
        return _BT
    from . import news, news_agent

    rows = []
    f = news_agent.DIR / "bt_stories.csv"
    if f.exists():
        st = pd.read_csv(f)
        rows += list(zip(st.lastmod.astype(str), st.url.astype(str)))
    for g in sorted(news_agent.DIR.glob("20*.json")):  # the agent's daily pulls after the archive ends
        try:
            rows += [(h["at"], h["url"]) for h in json.loads(g.read_text()).get("headlines", []) if h.get("source") == "bt_preopen" and h.get("at")]
        except (OSError, ValueError, KeyError):
            pass
    by: dict[int, dict[str, int]] = {}
    sessions = sorted(int(d) for d in np.load(DIR / "sessions.npy")) if (DIR / "sessions.npy").exists() else []
    for lm, url in dict.fromkeys(rows):
        if "/story/" not in url:
            continue
        slug = news.slug_of(url)
        syms = news.link(slug)
        if not syms or len(syms) > news.MAX_SYMS:
            continue
        t = dt.datetime.fromisoformat(lm[:19])
        d0 = (t.date() - EPOCH).days + (1 if t.time() > dt.time(15, 30) else 0)  # after the close: the next session's news
        i = int(np.searchsorted(sessions, d0)) if sessions else None
        if i is None or i >= len(sessions):
            continue
        day = sessions[i]
        if day == (t.date() - EPOCH).days and t.time() > dt.time(9, 15):
            continue  # published during the session: not pre-open news
        sc = news.score(slug) if hasattr(news, "score") else 0
        for sym in syms:
            by.setdefault(day, {})[sym] = by.get(day, {}).get(sym, 0) + sc
    _BT.update(by)
    return _BT


def news_features(day: int) -> dict:
    """The morning's per-stock news features for one session: Business Today history for news_score, plus the agent's file."""
    from . import news_agent

    stocks = {s: {"news_score": v} for s, v in _bt_history().get(int(day), {}).items()}
    agent = news_agent.today_features(_d(day))
    for s, v in agent.items():  # on a morning the agent ran, its score (Business Today + moneycontrol news) is the one used
        stocks[s] = {"news_score": v.get("news_score") or 0, **{k: v.get(k) for k in ("reco_upside", "deal_buy", "sector_score")}}
    return {"stocks": stocks, "agent": bool(agent)}


# ------------------------------------------------------------------ 2-4. learning without hindsight, and the gate
def matrix(S: dict) -> np.ndarray:
    """(sessions, all combos) daily net: a base combo's net unless the combo's regime skip or guard blocks the day."""
    combos = all_combos()
    bidx = {json.dumps({k: c[k] for k in GRID}, sort_keys=True): i for i, c in enumerate(base_combos())}
    out = np.zeros((len(S["days"]), len(combos)))
    for j, c in enumerate(combos):
        x = S["nets"][:, bidx[json.dumps({k: c[k] for k in GRID}, sort_keys=True)]].copy()
        blocked = (S["regime_skip"] if c["regime"] else np.zeros(len(x), bool)).copy()
        if c["guard"]:
            blocked |= np.array([bool(f.get(c["guard"])) for f in S["feats"]])
        x[blocked] = 0.0
        out[:, j] = x
    return out


def lcb(x: np.ndarray) -> np.ndarray:
    n = x.shape[0]
    return x.mean(axis=0) - 2 * x.std(axis=0) / np.sqrt(max(n, 1))


_AGENT_SESSIONS = {"n": 0}


def selectable() -> np.ndarray:
    agent_ok = _AGENT_SESSIONS["n"] >= MIN_AGENT_SESSIONS
    return np.array([((c["stop_rs"] > 0) or not REQUIRE_STOP) and (agent_ok or c["guard"] not in AGENT_GUARDS) for c in all_combos()])


def _best(x: np.ndarray) -> int:
    v = lcb(x)
    if x.shape[1] == len(all_combos()):  # the real grid (a toy matrix in a test has no rule sets to filter)
        v[~selectable()] = -np.inf
    return int(np.argmax(v))


def walk_forward(days: np.ndarray, N: np.ndarray) -> tuple[np.ndarray, list[tuple[str, int]]]:
    """The learner's out-of-sample daily P&L: each month's rules chosen from the sessions before that month only."""
    months = pd.to_datetime([_d(d) for d in days]).to_period("M")
    oos = np.full(len(days), np.nan)
    picks = []
    for m in sorted(set(months)):
        if m.start_time.date() < SELECT_FROM:
            continue
        tr, te = months < m, months == m
        j = _best(N[tr])
        oos[te] = N[te, j]
        picks.append((str(m), j))
    return oos, picks


def dd_rs(x: np.ndarray) -> float:
    eq = np.cumsum(x)
    return float(np.max(np.maximum.accumulate(np.maximum(eq, 0)) - eq)) if len(x) else 0.0


def champion_now() -> tuple[dict, str | None]:
    f = livex.LEARN_FILE
    hist = json.loads(f.read_text()).get("history", []) if f.exists() else []
    cur = livex.base_params(10**6)
    last = None
    for h in sorted(hist, key=lambda h: h["from"]):
        cur.update(h["params"])
        last = h["from"]
    return {k: cur[k] for k in (*GRID, *SKIPS)}, last


def _stress(L: lab.Lab, score: np.ndarray, days: list[int], combo_of_day: dict[int, dict]) -> float:
    """Net of the given per-day combos with STRESS_BPS more slippage on every fill."""
    if not days:
        return 0.0
    res = _run(L, _tasks(L, score, days, slip_bps=lab.SLIP_BPS + STRESS_BPS))
    total = 0.0
    bidx = {json.dumps(b, sort_keys=True): i for i, b in enumerate(base_combos())}
    reg = _regime_skip(L)
    for d, nets, feats in res:
        c = combo_of_day[d]
        if (c["regime"] and reg.get(d)) or (c["guard"] and feats.get(c["guard"])):
            continue
        total += nets[bidx[json.dumps({k: c[k] for k in GRID}, sort_keys=True)]]
    return total


def decide(today: int) -> dict:
    """Whether the learner's current choice replaces the paper rules, and if so from which day."""
    S = dict(np.load(DIR / "set.npz", allow_pickle=True))
    days, N = S["days"], matrix(S)
    _AGENT_SESSIONS["n"] = int(sum(bool(f.get("has_agent")) for f in S["feats"]))
    combos = all_combos()
    oos, picks = walk_forward(days, N)
    cur, last_from = champion_now()
    jc = combos.index(cur) if cur in combos else None
    best = _best(N)
    w = np.nonzero(np.isfinite(oos))[0][-WINDOW:]
    out = {"date": _d(today), "sessions": int(len(days)), "window": [_d(days[w[0]]), _d(days[w[-1]])] if len(w) else None,
           "current": cur, "candidate": combos[best], "promoted": False}
    if jc is None or not len(w):
        out["why"] = "the rules in force are outside the grid, or no out-of-sample window yet"
        return out
    ln, cn = float(oos[w].sum()), float(N[w, jc].sum())
    ld, cd = dd_rs(oos[w]), dd_rs(N[w, jc])
    out.update({"learner_oos_net": round(ln), "current_net": round(cn), "learner_dd_rs": round(ld), "current_dd_rs": round(cd)})
    if best == jc:
        out["why"] = "the learner already agrees with the rules in force"
        return out
    if not (ln > cn + max(MARGIN_RS, MARGIN_SHARE * abs(cn)) and ld <= cd * DD_TOL):
        out["why"] = "the learning procedure did not beat the rules in force out of sample by the margin, within the drawdown limit"
        return out
    if last_from is not None and int(np.sum(days >= (dt.date.fromisoformat(last_from) - EPOCH).days)) < MIN_GAP_SESSIONS:
        out["why"] = "a rule change took effect less than a week ago"
        return out
    L = lab.load(final=True)
    score = _scores(L)
    month_pick = dict(picks)
    wd = [int(days[i]) for i in w]
    ls = _stress(L, score, wd, {d: combos[month_pick[str(pd.Period(_d(d), "M"))]] for d in wd})
    cs = _stress(L, score, wd, {d: cur for d in wd})
    out.update({"learner_net_stress": round(ls), "current_net_stress": round(cs)})
    if not ls > cs:
        out["why"] = f"with {STRESS_BPS:g} bps more slippage the learner no longer beats the rules in force"
        return out
    now_ist = dt.datetime.utcfromtimestamp(time.time() + config.IST_OFFSET_S)
    eff = now_ist.date() if now_ist.time() < dt.time(9, 5) else now_ist.date() + dt.timedelta(days=1)
    while eff.weekday() >= 5:
        eff += dt.timedelta(days=1)
    f = livex.LEARN_FILE
    doc = json.loads(f.read_text()) if f.exists() else {"history": []}
    doc["history"].append({"from": eff.isoformat(), "params": combos[best], "why": {k: out[k] for k in out if k not in ("current", "candidate")},
                           "decided_at": now_ist.isoformat(timespec="seconds") + " IST"})
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1, default=str))
    tmp.replace(f)
    out.update({"promoted": True, "effective_from": eff.isoformat(), "why": "beat the rules in force out of sample, within the drawdown limit, also under stress"})
    return out


# ------------------------------------------------------------------ 5. journal and mistakes
def journal() -> dict:
    """Every settled Book A paper trade, once, with its context and what closed it; losses classed as mistakes."""
    con = livex._db()
    f = DIR / "journal.jsonl"
    seen = {(r["date"], r["leg"]) for r in map(json.loads, f.read_text().splitlines())} if f.exists() else set()
    cols = [c[1] for c in con.execute("PRAGMA table_info(livex_trades)")]
    new = []
    for row in con.execute("SELECT * FROM livex_trades ORDER BY day"):
        t = dict(zip(cols, row))
        k = (_d(t["day"]), t["leg"])
        if k in seen:
            continue
        dd = con.execute("SELECT flags, pick, flip FROM livex_days WHERE day=?", (t["day"],)).fetchone()
        rk = con.execute("SELECT symbol, score FROM livex_rows WHERE day=? ORDER BY score LIMIT 3", (t["day"],)).fetchall()
        why = livex.WHY.get(t["why"], t["why"])
        code = int(t["why"]) if t["why"] is not None else None
        rec = {"date": k[0], "leg": t["leg"], "symbol": t["symbol"], "side": t["side"], "entry": t["entry"], "exit": t["exit"],
               "net": round(t["net"], 2), "closed_by": why, "params": livex.params_for(int(t["day"])),
               "flags": json.loads(dd[0] or "{}") if dd else {}, "top3": [(s, round(sc, 3)) for s, sc in rk],
               "mistake": None if t["net"] >= 0 else {1: "stopped out", 5: "market turned against", 6: "covered at the 10:15 flip",
                                                      0: "wrong all day", 7: "closed by hand"}.get(code, why)}
        new.append(rec)
    # every other paper trade too (opened by hand, the news / picks / scan books): their losses are lessons as well
    from . import manual

    for t in manual._load():
        if t.get("status") != "closed" or t.get("net") is None:
            continue
        k = (str(t.get("day")), f"{t.get('book', 'manual')}:{t['symbol']}:{t.get('entry_time')}")
        if k in seen:
            continue
        why = str(t.get("why") or "")
        rec = {"date": k[0], "leg": k[1], "symbol": t["symbol"], "side": -1 if t.get("side") == "short" else 1, "entry": t.get("entry"),
               "exit": t.get("exit"), "net": round(float(t["net"]), 2), "closed_by": why, "book": t.get("book", "manual"),
               "note": t.get("note"),
               "mistake": None if float(t["net"]) >= 0 else ("stopped out" if why.startswith("stop") or "trailing stop" in why else
                                                            "market turned against" if "market" in why else
                                                            "closed by hand" if "admin" in why or "owner" in why else
                                                            "book stopped" if "stopped" in why else why)}
        new.append(rec)
        seen.add(k)
    if new:
        DIR.mkdir(parents=True, exist_ok=True)
        with open(f, "a") as fh:
            for r in new:
                fh.write(json.dumps(r, default=str) + "\n")
    return {"journaled": len(new)}


def run() -> dict:
    """The daily learning run (08:25 IST): journal, extend the learning set, decide about the paper rules; logged."""
    t0 = time.time()
    today = int((time.time() + config.IST_OFFSET_S) // 86_400)
    out = {"journal": journal(), "set": update_set(today)}
    out["decision"] = decide(today)
    out["seconds"] = round(time.time() - t0)
    DIR.mkdir(parents=True, exist_ok=True)
    with open(DIR / "learn.log", "a") as fh:
        fh.write(json.dumps({"at": _d(today), **out}, default=str) + "\n")
    return out
