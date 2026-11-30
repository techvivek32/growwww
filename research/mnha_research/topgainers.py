"""Top gainers and losers of the F&O stocks at the open: a daily SCAN, alerts and an after-close REPORT.
NO ORDER IS EVER SENT FROM HERE.

The owner's spec "BOOK A – Daily Top Gainers Scanning, Backtesting & Live Trading Agent" (30 Nov 2026) was tested first
(lab exp/top_gainers, pre-registered):
- Buying the top 5 gainers at the open lost −7.4% a month 2023-26, and lost in every year.
- The best variant, shorting them at the open, made +1.4% a month, but it was positive in only 2 of 4 years and negative
  at double costs.
By the spec's own rule ("no qualified strategy → no trade") nothing is executed. The owner kept the scan, the alerts and
the report.

09:09 IST (mnha-topgainers, Mon-Fri), scan "pre_open": every F&O stock's quote just after the 09:00-09:08 call auction.
09:16, scan "open": the same after the first trades.
Rules for each scan:
- A quote counts only if its last trade is from today (fresh). Previous-session prices are never ranked.
- A stock whose best bid and offer are further apart than 0.5% is left out (too costly to trade).
- The 5 biggest gaps up (the open, or the auction price before it, against the previous close) and the 5 biggest down
  are written to data/topgainers/<date>.json.
- The website lists them, keeps the gainers in its "Today's top gainers" watchlist, alerts the admin, and watches their
  moves from the open.
15:40 IST (mnha-topgainers-report): the day's report. For each listed stock it gives the open, 09:20, close, high and low,
and the move from the open. It also gives what each tested rule (G1-G6 of exp/top_gainers, ₹1L a name, held to 15:15,
after charges) would have made on paper today, and why no trade was placed."""

from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
import time

import numpy as np

from . import config, live
from .costs import trade_costs
from .groww import Groww
from .sessions import ist_minute

DIR = config.DATA / "topgainers"
K = 5
MAX_SPREAD = 0.005
SLOT = 100_000.0
RULES = {
    "G1": "BUY the top 5 gainers at the open",
    "G2": "BUY the gainers still above their open at 09:20",
    "G3": "SHORT the top 5 gainers at the open",
    "G4": "SHORT the gainers below their open at 09:20",
    "G5": "BUY the top 5 losers at the open",
    "G6": "SHORT the top 5 losers at the open",
}
VERDICT = ("No trade: no tested rule qualifies (backtest 2023-26: buying the top 5 gainers at the open lost −7.4% a month; "
           "the best rule, shorting them, made +1.4% a month but lost in 2025 and 2026 and at double costs).")


def _ist(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(at + config.IST_OFFSET_S))


def log(msg: str) -> None:
    line = f"[{_ist(time.time())} IST] {msg}"
    print(line, flush=True)
    with open(config.DATA / "topgainers.log", "a") as f:
        f.write(line + "\n")


def universe() -> list[str]:
    con = sqlite3.connect(config.DATA / "research.sqlite")
    return sorted(r[0] for r in con.execute("SELECT symbol FROM instruments WHERE kind='EQ' AND fno=1"))


def row_of(sym: str, q: dict, day_start: float) -> dict | None:
    """One quote → a scan row, or None when it cannot be ranked (no previous close or price)."""
    ohlc = q.get("ohlc") or {}
    prev, last, opn = ohlc.get("close"), q.get("last_price"), ohlc.get("open")
    if not prev or not last:
        return None
    ref = opn if opn else last  # before 09:15 the open is not set yet: the auction price (the last price) stands for it
    dep = q.get("depth") or {}
    bid = (dep.get("buy") or [{}])[0].get("price")
    ask = (dep.get("sell") or [{}])[0].get("price")
    spread = (ask - bid) / ((ask + bid) / 2) if bid and ask and ask > bid else None
    ltt = q.get("last_trade_time")
    ltt = ltt / 1000 if ltt and ltt > 1e12 else ltt
    return {"symbol": sym, "prev_close": float(prev), "price": float(last), "open": float(opn) if opn else None,
            "gap_pct": round((float(ref) / float(prev) - 1) * 100, 2), "now_pct": round((float(last) / float(prev) - 1) * 100, 2),
            "volume": q.get("volume"), "spread_pct": round(spread * 100, 3) if spread is not None else None,
            "fresh": bool(ltt and ltt >= day_start), "liquid": spread is None or spread <= MAX_SPREAD}


def rank(rows: list[dict], k: int = K) -> tuple[list[dict], list[dict]]:
    """(top gainers, top losers) among the fresh, liquid rows by the gap."""
    ok = [r for r in rows if r["fresh"] and r["liquid"]]
    up = sorted((r for r in ok if r["gap_pct"] > 0), key=lambda r: (-r["gap_pct"], r["symbol"]))[:k]
    dn = sorted((r for r in ok if r["gap_pct"] < 0), key=lambda r: (r["gap_pct"], r["symbol"]))[:k]
    return up, dn


def _path(date: str):
    DIR.mkdir(parents=True, exist_ok=True)
    return DIR / f"{date}.json"


def load_day(date: str) -> dict:
    p = _path(date)
    return json.loads(p.read_text()) if p.exists() else {}


def _save(date: str, rec: dict) -> None:
    p = _path(date)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=1, default=str))
    tmp.replace(p)


def scan(label: str) -> dict:
    """Quote every F&O stock now and record the day's top 5 each way under `label` (pre_open | open | now)."""
    now = time.time()
    date = _ist(now)[:10]
    day_start = dt.datetime.fromisoformat(f"{date}T09:00:00").replace(tzinfo=dt.timezone(dt.timedelta(seconds=config.IST_OFFSET_S))).timestamp()
    g = Groww()
    rows, errors = [], 0
    for s in universe():
        try:
            r = row_of(s, g.get("/v1/live-data/quote", {"exchange": "NSE", "segment": "CASH", "trading_symbol": s}), day_start)
        except Exception:  # noqa: BLE001
            errors += 1
            continue
        if r:
            rows.append(r)
    up, dn = rank(rows)
    res = {"at": _ist(now)[11:19], "label": label, "quoted": len(rows), "fresh": sum(r["fresh"] for r in rows),
           "illiquid": sum(1 for r in rows if r["fresh"] and not r["liquid"]), "errors": errors, "gainers": up, "losers": dn}
    rec = load_day(date)
    rec.update({"date": date, "verdict": VERDICT, "rules": RULES})
    rec.setdefault("scans", {})[label] = res
    _save(date, rec)
    log(f"top gainers {date} {label}: {res['fresh']} of {res['quoted']} fresh; UP {[(r['symbol'], r['gap_pct']) for r in up]}; "
        f"DOWN {[(r['symbol'], r['gap_pct']) for r in dn]}")
    return res


def session() -> dict:
    """The morning: scan at 09:09 (after the call auction) and at 09:16 (after the open). A day with no fresh quote at
    09:16 is a holiday: it is recorded as no session."""
    out = {}
    for label, at in (("pre_open", 9 * 60 + 9), ("open", 9 * 60 + 16)):
        while live.minute_ist() < at:
            time.sleep(5)
        out[label] = scan(label)
    if not out["open"]["fresh"]:
        date = _ist(time.time())[:10]
        rec = load_day(date)
        rec["status"] = "no session (holiday?)"
        _save(date, rec)
    return out


def _slip(px: float) -> float:
    return max(3e-4, 0.5 * (0.05 if px >= 250 else 0.01) / px)


def rule_pnl(paths: dict[str, np.ndarray], gainers: list[str], losers: list[str], day: int) -> dict[str, dict]:
    """Each rule's paper result today (₹1L a name, held to the last bar, charges included). paths[s] = (4, nbars) o/h/l/c
    5-minute bars from 09:15."""
    def leg(s: str, side: int, from_open: bool) -> float | None:
        a = paths.get(s)
        if a is None or a.shape[1] < 2:
            return None
        raw = float(a[0, 0] if from_open else a[3, 0])
        sl = _slip(raw)
        e = raw * (1 + side * sl)
        x = float(a[3, -1]) * (1 - side * _slip(float(a[3, -1])))
        q = math.floor(SLOT / e)
        if q <= 0:
            return None
        c = float(trade_costs(np.array([q * e]), np.array([q * x]), np.array([side]), np.array([day]), True)[0])
        return (x - e) * q * side - c
    plan = {
        "G1": [(s, 1, True) for s in gainers],
        "G2": [(s, 1, False) for s in gainers if s in paths and paths[s][3, 0] > paths[s][0, 0]],
        "G3": [(s, -1, True) for s in gainers],
        "G4": [(s, -1, False) for s in gainers if s in paths and paths[s][3, 0] < paths[s][0, 0]],
        "G5": [(s, 1, True) for s in losers],
        "G6": [(s, -1, True) for s in losers],
    }
    out = {}
    for k, legs in plan.items():
        vals = [v for v in (leg(*x) for x in legs) if v is not None]
        out[k] = {"rule": RULES[k], "names": [x[0] for x in legs], "net_rs": round(sum(vals), 2), "trades": len(vals)}
    return out


def report(date: str | None = None) -> dict:
    """After the close: the listed stocks' day and each rule's paper result. Uses the 'open' scan (else 'pre_open')."""
    date = date or _ist(time.time())[:10]
    rec = load_day(date)
    sc = (rec.get("scans") or {}).get("open") or (rec.get("scans") or {}).get("pre_open")
    if not sc:
        return {"date": date, "status": "no scan today"}
    gainers = [r["symbol"] for r in sc["gainers"]]
    losers = [r["symbol"] for r in sc["losers"]]
    d = dt.date.fromisoformat(date)
    frames = live.fetch_today(gainers + losers, d)
    day = (d - dt.date(1970, 1, 1)).days
    paths, stocks = {}, []
    for s in gainers + losers:
        f = frames.get(s)
        if f is None or not len(f):
            continue
        b = (ist_minute(f["time"].to_numpy(dtype=np.int64)) - 555) // 5
        f = f[(b >= 0) & (b <= 71)].assign(bar=b[(b >= 0) & (b <= 71)]).sort_values("bar")  # bar 71 closes at 15:15
        if not len(f):
            continue
        a = np.vstack([f[c].to_numpy(dtype=float) for c in ("open", "high", "low", "close")])
        paths[s] = a
        o, c = a[0, 0], a[3, -1]
        stocks.append({"symbol": s, "list": "gainer" if s in gainers else "loser", "open": o, "at_0920": a[3, 0], "close_1515": c,
                       "high": float(a[1].max()), "low": float(a[2].min()), "from_open_pct": round((c / o - 1) * 100, 2)})
    rep = {"at": _ist(time.time())[11:19], "stocks": stocks, "rules": rule_pnl(paths, gainers, losers, day), "verdict": VERDICT,
           "trades_placed": 0}
    rep["to_date"] = running_totals(date, rep["rules"])
    rec["report"] = rep
    _save(date, rec)
    best = max(rep["rules"].items(), key=lambda kv: kv[1]["net_rs"])
    per_rule = ", ".join("%s ₹%+.0f" % (k, v["net_rs"]) for k, v in rep["rules"].items())
    log(f"top gainers report {date}: {len(stocks)} stocks; rules today: {per_rule}; best on paper today {best[0]}; trades placed 0")
    return rep


def running_totals(date: str, today_rules: dict[str, dict]) -> dict:
    """Each rule's paper total over every reported day up to `date` (the live record since the scan began)."""
    tot = {k: {"net_rs": 0.0, "days": 0, "days_up": 0} for k in RULES}
    days = {}
    for p in sorted(DIR.glob("*.json")):
        if p.stem < date:
            r = (json.loads(p.read_text()).get("report") or {}).get("rules")
            if r:
                days[p.stem] = r
    days[date] = today_rules
    for rules in days.values():
        for k, v in rules.items():
            if k in tot:
                tot[k]["net_rs"] = round(tot[k]["net_rs"] + v["net_rs"], 2)
                tot[k]["days"] += 1
                tot[k]["days_up"] += int(v["net_rs"] > 0)
    return {"since": min(days), "days": len(days), "rules": tot}


def today() -> dict:
    """The API's view: today's record (empty before the first scan)."""
    return load_day(_ist(time.time())[:10])


def day_record(date: str) -> dict:
    """A past day's record by its ISO date (empty when there is none)."""
    dt.date.fromisoformat(date)  # a malformed date raises before any file is read
    return load_day(date)
