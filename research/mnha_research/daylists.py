"""The day's watchlists, written into the website's watchlist file each morning. NO ORDER IS EVER SENT FROM HERE.

The owner's request (30 Nov 2026): put the day's top 5 gainers, top 5 losers, the stocks in the morning's news and
yesterday's big movers in the watchlist. The F&O stocks are the 219 in the research database; these are the stocks
Book A trades.

The owner also asked to backtest these stocks before the open and trade the 2-3 best. Lab exp/morning_picks
(pre-registered, 2023-01 → 2026-04) found that this loses: −0.48% a month chosen walk-forward, losing about half the
days, and −2.7% a month for random picks from the same lists.

The owner then asked to backtest each list's trades and PAPER-trade them. At 09:16 each list opens its best backtested
rule on paper. No rule passes every test, so this is a live test only. The books (manual.watch runs the exits: the 1% stop
and 15:15, with no NIFTY exit, as in the backtests; ₹1L a stock), with their honest 2023-01 → 2026-04 results:
  list-gainers  SHORT the top 5 gainers at the open        +1.42%/month, 2 of 4 years (exp/top_gainers G3)
  list-losers   BUY the top 5 losers at the open           +0.58%/month, 2 of 4 years (exp/top_gainers G5)
  list-movers   SHORT yesterday's 5 biggest fallers        +1.05%/month, 3 of 4 years (exp/yday_movers M4)
  list-news     SHORT the bad-news stocks (up to 3)        +0.56%/month, 4 of 4 years (exp/news N2o)
A stock already open in another book is skipped (one paper trade per stock), in the order gainers, losers, movers, news.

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
PAPER_SLOT = 100_000.0
PAPER_STOP = 0.01
PAPER_RULES = [  # (book, list, side, label): each list's best backtested rule, opened on paper at 09:16
    ("list-gainers", "gainers", "short", "SHORT the top 5 gainers at the open (backtest +1.42%/month, 2 of 4 years)"),
    ("list-losers", "losers", "long", "BUY the top 5 losers at the open (backtest +0.58%/month, 2 of 4 years)"),
    ("list-movers", "fallers", "short", "SHORT yesterday's 5 biggest fallers at the open (backtest +1.05%/month, 3 of 4 years)"),
    ("list-news", "bad_news", "short", "SHORT the bad-news stocks at the open (backtest +0.56%/month, 4 of 4 years)"),
]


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


def bad_news(date: str, k: int = 3) -> list[str]:
    """Up to k stocks with bad news this morning (a negative score in news.py's list), the worst first."""
    p = config.DATA / "news_today.json"
    try:
        rec = json.loads(p.read_text())
    except (OSError, ValueError):
        return []
    if rec.get("day") != date:
        return []
    sig = rec.get("signals") or {}
    return sorted((s for s in sig if sig[s].get("score", 0) < 0), key=lambda s: (sig[s]["score"], -sig[s].get("n", 0), s))[:k]


def paper_plan(lists: dict[str, list[str]]) -> list[tuple[str, str, str, str]]:
    """[(book, symbol, side, rule)] in PAPER_RULES order, each stock once."""
    plan, seen = [], set()
    for book, key, side, label in PAPER_RULES:
        for s in lists.get(key, []):
            if s not in seen:
                seen.add(s)
                plan.append((book, s, side, label))
    return plan


def paper_open(lists: dict[str, list[str]]) -> list[dict]:
    """Open the day's list books on paper (never twice a day)."""
    from . import manual

    date = _ist(time.time())[:10]
    if any(str(r.get("book", "")).startswith("list-") and r.get("day") == date for r in manual._load()):
        log(f"{date} list books: already opened today")
        return []
    out = []
    for book, s, side, label in paper_plan(lists):
        try:
            t = manual.open_trade(s, side, note=f"{book}: {label}", stop_pct=PAPER_STOP, book=book, value=PAPER_SLOT, market_stop=False)
            out.append({"book": book, "symbol": s, "side": side, "entry": t["entry"], "qty": t["qty"]})
        except Exception as e:  # noqa: BLE001
            out.append({"book": book, "symbol": s, "side": side, "error": str(e)[:160]})
    log(f"{date} list books on paper: " + "; ".join(f"{x['book']} {x['side']} {x['symbol']}" + (f" @ {x['entry']}" if "entry" in x else f" ({x['error']})") for x in out))
    return out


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
    out = {"movers": {"up": up, "down": dn}}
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
    if out["open"]["fresh"]:  # a day with no fresh quote at 09:16 is a holiday: no paper trades
        out["paper"] = paper_open({"gainers": [r["symbol"] for r in out["open"]["gainers"]], "losers": [r["symbol"] for r in out["open"]["losers"]],
                                   "fallers": [s for s, _ in dn], "bad_news": bad_news(date)})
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
