"""The owner's ₹5,000 profit target (4 Dec 2026, paper only): settle's pricing, the live check, the day's legs and the
manual watcher all book a leg once it is ₹5,000 in profit; a bar reaching both the stop and the target counts as the stop."""
import json

import numpy as np
import pytest

from mnha_research import live, livex, manual
from mnha_research.lab import NB

from test_rupee_stop import _at, _db, bars

DAY = livex.TARGET_FROM  # Mon 7 Dec 2026


def paths():
    # X (the pick) falls 0.4% a bar: a ₹5L short is ₹5,000 up (≈ 1%) in the 3rd bar; the rest are flat
    P = {"X": bars([100.0 * (0.996 ** k) for k in range(6)]), "Y": bars([200.0] * 5)}
    for k in range(20):
        P[f"F{k}"] = bars([50.0] * 5)
    return P


def test_settle_books_the_short_at_the_5000_target_without_a_re_entry():
    legs = livex.price_day(DAY, "X", False, paths(), (False, None, np.nan), rstop_rs=livex.RSTOP_RS, next_pick="Y",
                           target_rs=livex.TARGET_RS)
    assert len(legs) == 1
    short = legs[0]
    assert short["why"] == 2 and short["exit_bar"] == 3 and livex.WHY[2] == "₹5,000 target"
    assert short["gross"] == pytest.approx(5000 - short["qty"] * short["exit"] * 0.0003 / 1.0003, rel=0.05)  # ₹5,000 less a fill's slippage


def test_without_the_target_the_short_runs_to_15_15():
    legs = livex.price_day(DAY, "X", False, paths(), (False, None, np.nan), rstop_rs=livex.RSTOP_RS, next_pick="Y")
    assert legs[0]["why"] == 0 and legs[0]["exit_bar"] == NB - 1


def test_a_bar_reaching_both_the_stop_and_the_target_counts_as_the_stop():
    c = np.full(NB, 100.0)
    o, h, lo = c.copy(), c.copy(), c.copy()
    h[2], lo[2] = 102.0, 98.0  # one wide bar: 2% either way
    x, xb, why = live._walk_live(o, h, lo, c, -1, 100.0, 0, NB - 1, 0.01, 0.0, np.zeros(NB), 0.0, target=0.01)
    assert (xb, why) == (2, 1) and x == pytest.approx(101.0)


def test_live_check_books_the_same_target_as_settle(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths()
    with con:
        con.execute("INSERT INTO livex_days(day, status, skip, pick, pick_px, decided_at, info) VALUES(?,?,?,?,?,?,?)",
                    (DAY, "decided", 0, "X", float(P["X"][3, 0]), _at(DAY, 9, 20, 40), json.dumps({"late": False})))
        con.executemany("INSERT INTO livex_rows(day, symbol, score, px_0920) VALUES(?,?,?,?)",
                        [(DAY, s, sc, float(P[s][3, 0])) for s, sc in (("X", -3.0), ("Y", -2.0), ("F0", 1.0))])
    monkeypatch.setattr(livex, "_partial_paths", lambda day, syms, upto: {s: P[s][:, :upto + 1] for s in syms if s in P})
    for b in range(1, 6):
        livex.rupee_stop_check(_at(DAY, 9, 20 + 5 * b, 10), con)
    ev = {k: (bar, val) for k, bar, val in con.execute("SELECT kind, bar, value FROM livex_events WHERE day=?", (DAY,))}
    settle = livex.price_day(DAY, "X", False, P, (False, None, np.nan), rstop_rs=livex.RSTOP_RS, next_pick="Y", target_rs=livex.TARGET_RS)
    assert set(ev) == {"target"} and ev["target"][0] == settle[0]["exit_bar"] == 3
    assert ev["target"][1] * (1 + 0.0003) == pytest.approx(settle[0]["exit"], rel=1e-6)
    legs = livex._legs_today(con, DAY, con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (DAY,)).fetchone())
    assert [(L["leg"], L["closed"], L["how"]) for L in legs] == [("short", True, "₹5,000 target")]


def test_no_target_before_its_start(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P, day = paths(), livex.TARGET_FROM - 3  # Fri 4 Dec: the ₹ stop is on, the target is not yet
    with con:
        con.execute("INSERT INTO livex_days(day, status, skip, pick, pick_px, decided_at, info) VALUES(?,?,?,?,?,?,?)",
                    (day, "decided", 0, "X", float(P["X"][3, 0]), _at(day, 9, 20, 40), json.dumps({"late": False})))
    monkeypatch.setattr(livex, "_partial_paths", lambda d, syms, upto: {s: P[s][:, :upto + 1] for s in syms if s in P})
    for b in range(1, 6):
        livex.rupee_stop_check(_at(day, 9, 20 + 5 * b, 10), con)
    assert con.execute("SELECT COUNT(*) FROM livex_events WHERE day=?", (day,)).fetchone()[0] == 0


def test_manual_watcher_books_a_trade_at_5000_profit(monkeypatch):
    trade = {"symbol": "DIXON", "side": "short", "entry": 12861.14, "qty": 38, "stop": 12989.75, "entry_time": "09:46:28",
             "status": "open", "book": "manual", "market_stop": True, "nifty_at_entry": 25633.85, "target_rs": 5000.0}
    closed = []
    monkeypatch.setattr(manual, "_load", lambda: [] if closed else [trade])
    monkeypatch.setattr(manual, "_close_at", lambda sym, t, px, nif, at, why: closed.append((sym, px, why)) or {"why": why})
    monkeypatch.setattr(live, "minute_ist", lambda *a: 10 * 60)
    monkeypatch.setattr(live, "ltp", lambda syms: ({"DIXON": 12729.0, "NIFTY": 25640.0}, 0))  # (12861.14 − 12729) × 38 = ₹5,021
    monkeypatch.setattr(manual.time, "sleep", lambda s: None)
    assert manual.watch() == {"closed": 1} and closed == [("DIXON", 12729.0, "₹5,000 target")]
