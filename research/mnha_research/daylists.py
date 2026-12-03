"""The day's watchlists, written into the website's watchlist file each morning. NO ORDER IS EVER SENT FROM HERE.

The owner's request (30 Nov 2026): put the day's top 5 gainers, top 5 losers, the stocks in the morning's news and
yesterday's big movers in the watchlist. The F&O stocks are the 219 in the research database; these are the stocks
Book A trades.

The owner also asked to backtest these stocks before the open and trade the 2-3 best. Lab exp/morning_picks
(pre-registered, 2023-01 → 2026-04) found that this loses: −0.48% a month chosen walk-forward, losing about half the
days, and −2.7% a month for random picks from the same lists.

The owner's flow (30 Nov 2026): refresh the lists, backtest their stocks, paper-trade the top 2-3 and count the profit.
At 09:00, before the open, every F&O stock is backtested on its own last 120 sessions of 5-minute bars (data/picks_backtest.json),
after charges and slippage, with 8 strategies: BUY or SHORT, from the open or from 09:20, to 15:15, with a 1% stop or none.
At 09:16, once the day's lists are known, ONE stock trades ON PAPER: of the day's top 5 gainers, the one whose best
strategy has the highest past mean, and only when that mean is at least 20 bps a trade. On a day with none, nothing
trades. It is bought or shorted by that strategy about two minutes after the open (book "picks", ₹5L / 3, square-off
15:15, no NIFTY exit, as in the backtest; manual.watch runs the exits). The paper page counts the profit.
Why this rule (lab exp/morning_picks round 2, pre-registered, 54 variants, 2023-01 → 2026-04):
- Its own walk-forward choice for now is gainers_K1_thr20_L120, the owner's idea ("only the best one, from the gainers"):
  +1.13% a month, positive every year.
- The walk-forward chain over all 54 variants made +0.95% a month, 3 of 4 years positive, +0.55% at double costs.
- It narrowly misses the +1% bar and loses on about half the days. So it trades on paper only.
- The first flow, the top 3 of all four lists, made −0.48% a month.

The timer mnha-daylists fires at 09:00:30 IST, Mon-Fri, then:
  09:00  "Yesterday's big movers": the 5 F&O stocks that rose most and the 5 that fell most in the last session, from the
         daily bars (updated by live-prepare at 08:10). The three lists below are emptied, so yesterday's names never
         pass for today's.
  09:09  "Top 5 gainers" / "Top 5 losers": every F&O stock quoted right after the 09:00-09:08 call auction, ranked by the
         auction price against yesterday's close. A quote counts only if its last trade is from today; spreads over 0.5% are
         left out.
  09:16  The same two lists again, from the open; "Today's news stocks" from the morning news list (news.py, 09:15:30).
Each list keeps a fixed id in the website's data/watchlists.json; the owner's own lists are never touched. The website
reads that file on every request, so a list shows at once. The file is rewritten atomically.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import tempfile
import time

from . import config, live
from .groww import Groww
from .sessions import ist_day
from .series import load_frame

WATCHLIST_FILE = os.environ.get("MNHA_WATCHLIST_FILE", "/opt/mnha/data/watchlists.json")
LISTS = {
    "auto-gainers": "Top 5 gainers",
    "auto-losers": "Top 5 losers",
    "auto-news": "Today's news stocks",
    "auto-movers": "Yesterday's big movers",
}
K = 5
MAX_SPREAD = 0.005
MAX_NEWS = 15
# The picks' paper trades are OFF (3 Dec 2026): the owner made Book A the only paper candidate, and then, after Book A failed
# validation, put everything back in research mode. The lists and the morning backtest still run; nothing trades.
PICKS_ON = False
PICK_K = 1
PICK_MIN_BPS = 20.0  # a day trades only when the best gainer's past mean is at least this
PICK_L = 120  # past sessions per stock
PICK_MIN = 40  # fewest past sessions to be backtested at all
PICK_VALUE = 500_000.0 / 3  # as in the backtest (lab exp/morning_picks: ₹5L / 3 a trade whatever K)
STRATS = [(side, start, stop) for side in ("long", "short") for start in ("open", "0920") for stop in (0.0, 0.01)]


def strat_name(side: str, start: str, stop: float) -> str:
    return f"{'BUY' if side == 'long' else 'SHORT'} from {'the open' if start == 'open' else '09:20'}, {'1% stop' if stop else 'no stop'}, to 15:15"


def _ist(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(at + config.IST_OFFSET_S))


def log(msg: str) -> None:
    line = f"[{_ist(time.time())} IST] {msg}"
    print(line, flush=True)
    with open(config.DATA / "daylists.log", "a") as f:
        f.write(line + "\n")


def universe() -> list[str]:
    con = sqlite3.connect(config.DATA / "research.sqlite")
    return sorted(r[0] for r in con.execute("SELECT symbol FROM instruments WHERE kind='EQ' AND fno=1"))


# ------------------------------------------------------------------ the website's watchlist file

def set_lists(updates: dict[str, list[str]], path: str = WATCHLIST_FILE) -> dict:
    """Replace the symbols of these auto lists (created when missing) and leave every other list as it is."""
    try:
        with open(path) as f:
            store = json.load(f)
        if not isinstance(store.get("lists"), list):
            raise ValueError("no lists")
    except FileNotFoundError:
        store = {"lists": [{"id": "default", "name": "My watchlist", "symbols": []}]}
    lists = store["lists"]
    for lid, syms in updates.items():
        clean = list(dict.fromkeys(s.strip().upper() for s in syms if s and s.strip()))[:50]
        cur = next((x for x in lists if x.get("id") == lid), None)
        if cur is None:
            cur = {"id": lid, "name": LISTS.get(lid, lid), "symbols": []}
            lists.append(cur)
        cur["symbols"] = clean
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".watchlists.")
    with os.fdopen(fd, "w") as fh:
        json.dump(store, fh, indent=2)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    return {x["id"]: x["symbols"] for x in lists if x.get("id") in updates}


# ------------------------------------------------------------------ the four lists

def movers(today: int, symbols: list[str], k: int = K) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """(up, down): the k biggest rises and falls of the last session before `today`, from the daily bars."""
    rows = []
    for s in symbols:
        f = load_frame(s, 1440)
        if f is None or len(f) < 2:
            continue
        d = ist_day(f.time.to_numpy())
        f = f[d < today]
        if len(f) < 2:
            continue
        last_day = int(ist_day(f.time.to_numpy()[-1:])[0])
        rows.append((s, last_day, float(f.close.iloc[-1]) / float(f.close.iloc[-2]) - 1))
    if not rows:
        return [], []
    last = max(r[1] for r in rows)
    rows = [(s, round(r * 100, 2)) for s, d, r in rows if d == last]  # only stocks that traded in that last session
    up = sorted((x for x in rows if x[1] > 0), key=lambda x: -x[1])[:k]
    dn = sorted((x for x in rows if x[1] < 0), key=lambda x: x[1])[:k]
    return up, dn


def gap_row(sym: str, q: dict, day_start: float) -> dict | None:
    """One quote → (symbol, gap %, fresh, liquid), or None without a previous close or a price."""
    ohlc = q.get("ohlc") or {}
    prev, last, opn = ohlc.get("close"), q.get("last_price"), ohlc.get("open")
    if not prev or not last:
        return None
    dep = q.get("depth") or {}
    bid = (dep.get("buy") or [{}])[0].get("price")
    ask = (dep.get("sell") or [{}])[0].get("price")
    spread = (ask - bid) / ((ask + bid) / 2) if bid and ask and ask > bid else None
    ltt = q.get("last_trade_time")
    ltt = ltt / 1000 if ltt and ltt > 1e12 else ltt
    ref = opn if opn else last  # before 09:15 the open is not set: the auction price (the last price) stands for it
    return {"symbol": sym, "gap_pct": round((float(ref) / float(prev) - 1) * 100, 2), "fresh": bool(ltt and ltt >= day_start),
            "liquid": spread is None or spread <= MAX_SPREAD}


def rank_gaps(rows: list[dict], k: int = K) -> tuple[list[dict], list[dict]]:
    ok = [r for r in rows if r["fresh"] and r["liquid"]]
    up = sorted((r for r in ok if r["gap_pct"] > 0), key=lambda r: (-r["gap_pct"], r["symbol"]))[:k]
    dn = sorted((r for r in ok if r["gap_pct"] < 0), key=lambda r: (r["gap_pct"], r["symbol"]))[:k]
    return up, dn


def gap_scan(symbols: list[str]) -> tuple[list[dict], list[dict], int]:
    date = _ist(time.time())[:10]
    tz = dt.timezone(dt.timedelta(seconds=config.IST_OFFSET_S))
    day_start = dt.datetime.fromisoformat(f"{date}T09:00:00").replace(tzinfo=tz).timestamp()
    g = Groww()
    rows = []
    for s in symbols:
        try:
            r = gap_row(s, g.get("/v1/live-data/quote", {"exchange": "NSE", "segment": "CASH", "trading_symbol": s}), day_start)
        except Exception:  # noqa: BLE001
            continue
        if r:
            rows.append(r)
    up, dn = rank_gaps(rows)
    return up, dn, sum(r["fresh"] for r in rows)


def _slip(px: float) -> float:
    return max(3e-4, 0.5 * (0.05 if px >= 250 else 0.01) / px)


def day_bars(f) -> list[tuple[int, dict]]:
    """[(day, {o0, c0, c71, lo0, lo1, hi0, hi1})] of the sessions with both the 09:15 and the 15:10 bar."""
    import numpy as np

    from .sessions import ist_minute

    t = f.time.to_numpy(dtype=np.int64)
    d, b = ist_day(t), (ist_minute(t) - 555) // 5
    out = []
    df = f.assign(day=d, bar=b)
    df = df[(df.bar >= 0) & (df.bar <= 71)]
    for day, g in df.groupby("day", sort=True):
        g = g.sort_values("bar")
        if g.bar.iloc[0] != 0 or g.bar.iloc[-1] != 71:
            continue
        after = g[g.bar >= 1]
        out.append((int(day), {"o0": float(g.open.iloc[0]), "c0": float(g.close.iloc[0]), "c71": float(g.close.iloc[-1]),
                               "lo0": float(g.low.min()), "hi0": float(g.high.max()),
                               "lo1": float(after.low.min()), "hi1": float(after.high.max())}))
    return out


def strat_bps(bar: dict, day: int, side: str, start: str, stop: float, value: float = PICK_VALUE) -> float:
    """Net bps of one strategy on one past session (fills, stop and charges as in lab exp/morning_picks)."""
    import numpy as np

    from .costs import trade_costs

    sd = 1 if side == "long" else -1
    raw = bar["o0"] if start == "open" else bar["c0"]
    e = raw * (1 + sd * _slip(raw))
    x = bar["c71"] * (1 - sd * _slip(bar["c71"]))
    if stop:
        sp = e * (1 - sd * stop)
        lo, hi = (bar["lo0"], bar["hi0"]) if start == "open" else (bar["lo1"], bar["hi1"])
        if (sd > 0 and lo <= sp) or (sd < 0 and hi >= sp):
            x = sp * (1 - sd * _slip(sp))
    q = int(value // e)
    if q <= 0:
        return float("nan")
    c = float(trade_costs(np.array([q * e]), np.array([q * x]), np.array([sd]), np.array([day]), True)[0])
    return ((x - e) * q * sd - c) / (q * e) * 1e4


def backtest_stock(sym: str, today: int, frame=None) -> dict | None:
    """The stock's 8 strategies over its last PICK_L sessions before today: {name: mean bps}, the best, and the count."""
    import math

    f = frame if frame is not None else load_frame(sym, 5)
    if f is None or not len(f):
        return None
    bars = [(d, b) for d, b in day_bars(f) if d < today][-PICK_L:]
    if len(bars) < PICK_MIN:
        return None
    res = {}
    for side, start, stop in STRATS:
        v = [strat_bps(b, d, side, start, stop) for d, b in bars]
        v = [x for x in v if not math.isnan(x)]
        res[(side, start, stop)] = (sum(v) / len(v)) if v else float("nan")
    best = max(res, key=lambda k: -1e9 if math.isnan(res[k]) else res[k])
    return {"symbol": sym, "sessions": len(bars), "best": best, "best_bps": round(res[best], 2),
            "all": {strat_name(*k): round(v, 2) for k, v in res.items()}}


def backtest_all(symbols: list[str], today: int) -> dict[str, dict]:
    """Before the open: every stock's backtest, kept in data/picks_backtest.json for the record."""
    out = {}
    for s in symbols:
        try:
            t = backtest_stock(s, today)
        except Exception:  # noqa: BLE001
            t = None
        if t:
            out[s] = t
    (config.DATA / "picks_backtest.json").write_text(json.dumps(
        {"date": _ist(time.time())[:10], "sessions": PICK_L, "tests": {s: {**t, "best": list(t["best"])} for s, t in out.items()}}, indent=1))
    return out


def pick_stocks(pool: list[str], today: int, k: int = PICK_K, done: dict[str, dict] | None = None,
                min_bps: float | None = PICK_MIN_BPS) -> tuple[list[dict], list[dict]]:
    """(picks, every backtest): the k pool stocks whose best strategy has the highest past mean, at least `min_bps`
    (`done`: backtests made before the open; a stock missing there is backtested now)."""
    done = done or {}
    tests = [t for t in ((done.get(s) or backtest_stock(s, today)) for s in dict.fromkeys(pool)) if t]
    tests.sort(key=lambda t: (-t["best_bps"], t["symbol"]))
    return [t for t in tests if min_bps is None or t["best_bps"] >= min_bps][:k], tests


def picks_open(pool: list[str], done: dict[str, dict] | None = None) -> dict:
    """09:16: pick from the pool's backtests, open the top picks on paper (09:20 strategies at 09:20:30). Never twice a day."""
    from . import manual

    date = _ist(time.time())[:10]
    if any(r.get("book") == "picks" and r.get("day") == date for r in manual._load()):
        log(f"{date} picks: already opened today")
        return {"status": "already opened today"}
    picks, tests = pick_stocks(pool, live.today_ist(), done=done)
    if not picks:
        log(f"{date} picks: no gainer's backtest reaches {PICK_MIN_BPS:g} bps: no trade today")
    log(f"{date} backtest of today's {len(tests)} gainers (last {PICK_L} sessions, net bps): " +
        "; ".join(f"{t['symbol']} {t['best_bps']:+.1f} ({strat_name(*t['best'])})" for t in tests[:10]))
    opened = []
    for when in ("open", "0920"):
        todo = [t for t in picks if t["best"][1] == when]
        if not todo:
            continue
        if when == "0920":
            while live.minute_ist() < 9 * 60 + 20.5:
                time.sleep(2)
        for t in todo:
            side, start, stop = t["best"]
            note = (f"picks: the best of today's top 5 gainers by backtest: {strat_name(side, start, stop)}; "
                    f"its last {t['sessions']} sessions {t['best_bps']:+.1f} bps a trade")
            try:
                r = manual.open_trade(t["symbol"], side, note=note, stop_pct=stop or 0.20, book="picks", value=PICK_VALUE, market_stop=False)
                opened.append({"symbol": t["symbol"], "side": side, "strategy": strat_name(side, start, stop), "entry": r["entry"], "qty": r["qty"]})
            except Exception as e:  # noqa: BLE001
                opened.append({"symbol": t["symbol"], "side": side, "error": str(e)[:160]})
    log(f"{date} picks on paper: " + "; ".join(f"{x['side']} {x['symbol']}" + (f" @ {x['entry']}" if "entry" in x else f" ({x['error']})") for x in opened))
    return {"picks": opened, "backtests": tests}


def news_stocks(date: str, k: int = MAX_NEWS) -> list[str]:
    """The stocks in this morning's news list (news.py), the most-covered first; [] when it is not today's."""
    p = config.DATA / "news_today.json"
    try:
        rec = json.loads(p.read_text())
    except (OSError, ValueError):
        return []
    if rec.get("day") != date:
        return []
    sig = rec.get("signals") or {}
    return sorted(sig, key=lambda s: (-abs(sig[s].get("score", 0)), -sig[s].get("n", 0), s))[:k]


# ------------------------------------------------------------------ the morning

def morning() -> dict:
    today = live.today_ist()
    date = _ist(time.time())[:10]
    syms = universe()
    up, dn = movers(today, syms)
    set_lists({"auto-movers": [s for s, _ in up] + [s for s, _ in dn], "auto-gainers": [], "auto-losers": [], "auto-news": []})
    log(f"{date} yesterday's movers: UP {up}; DOWN {dn}")
    t0 = time.time()
    tested = backtest_all(syms, today)
    log(f"{date} backtest before the open: {len(tested)} of {len(syms)} F&O stocks in {time.time() - t0:.0f}s")
    out = {"movers": {"up": up, "down": dn}, "backtested": len(tested)}
    for label, at in (("pre_open", 9 * 60 + 9), ("open", 9 * 60 + 16)):
        while live.minute_ist() < at:
            time.sleep(5)
        g_up, g_dn, fresh = gap_scan(syms)
        upd = {"auto-gainers": [r["symbol"] for r in g_up], "auto-losers": [r["symbol"] for r in g_dn]}
        if label == "open":
            upd["auto-news"] = news_stocks(date)
        set_lists(upd)
        log(f"{date} {label}: {fresh} of {len(syms)} fresh; gainers {[(r['symbol'], r['gap_pct']) for r in g_up]}; "
            f"losers {[(r['symbol'], r['gap_pct']) for r in g_dn]}" + (f"; news {upd['auto-news']}" if label == "open" else ""))
        out[label] = {"gainers": g_up, "losers": g_dn, "fresh": fresh, **({"news": upd["auto-news"]} if label == "open" else {})}
    if PICKS_ON and out["open"]["fresh"]:  # a day with no fresh quote at 09:16 is a holiday: no paper trades
        out["picks"] = picks_open([r["symbol"] for r in out["open"]["gainers"]], tested)
    return out


def now() -> dict:
    """Fill all four lists from the market now (by hand, e.g. mid-day)."""
    today = live.today_ist()
    date = _ist(time.time())[:10]
    syms = universe()
    up, dn = movers(today, syms)
    g_up, g_dn, fresh = gap_scan(syms)
    res = set_lists({"auto-movers": [s for s, _ in up] + [s for s, _ in dn], "auto-gainers": [r["symbol"] for r in g_up],
                     "auto-losers": [r["symbol"] for r in g_dn], "auto-news": news_stocks(date)})
    log(f"{date} by hand: {fresh} fresh; lists {res}")
    return {"lists": res, "movers": {"up": up, "down": dn}, "gainers": g_up, "losers": g_dn}
