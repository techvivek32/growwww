"""The owner's ₹5,000 stop with one re-entry (3 Dec 2026): settle's pricing and the live check agree (paper only)."""
import json

import numpy as np
import pytest

from mnha_research import livex
from mnha_research.lab import NB


def bars(closes):
    c = np.array(list(closes) + [closes[-1]] * (NB - len(closes)), dtype=float)
    o = np.concatenate([[c[0]], c[:-1]])
    return np.stack([o, np.maximum(o, c), np.minimum(o, c), c, np.ones(NB)])


DAY = livex.RSTOP_FROM  # 4 Dec 2026


def paths():
    # X (the pick) climbs 0.4% a bar for 5 bars: a ₹5L short is ₹5,000 down (≈ 1%) in the 3rd; Y (next) falls; the rest are flat
    P = {"X": bars([100.0 * (1.004 ** k) for k in range(6)]), "Y": bars([200.0 - 0.2 * k for k in range(60)])}
    for k in range(20):
        P[f"F{k}"] = bars([50.0] * 5)
    return P


def test_settle_stops_the_short_at_5000_and_re_enters_the_next_stock():
    legs = livex.price_day(DAY, "X", False, paths(), (False, None, np.nan), rstop_rs=livex.RSTOP_RS, next_pick="Y")
    short, re_ = legs
    assert short["leg"] == "short" and short["why"] == 1 and short["exit_bar"] == 3
    assert short["gross"] == pytest.approx(-5000 - short["qty"] * short["exit"] * 0.0003 / 1.0003, rel=0.05)  # ₹5,000 plus a fill's slippage
    assert re_["leg"] == "reentry_short" and re_["symbol"] == "Y" and re_["entry_bar"] == 3 and re_["exit_bar"] == NB - 1
    assert re_["gross"] > 0  # Y kept falling to 15:15


def test_no_rupee_stop_before_its_start_keeps_the_old_pricing():
    legs = livex.price_day(DAY - 1, "X", False, paths(), (False, None, np.nan))
    assert len(legs) == 1 and legs[0]["why"] == 0 and legs[0]["exit_bar"] == NB - 1


def test_the_flip_long_has_the_rupee_stop():
    P = paths()
    P["L"] = bars([100.0] * 12 + [100.0 - 0.3 * k for k in range(1, 30)])  # bought at 10:15, then it falls
    legs = livex.price_day(DAY, "Y", False, P, (True, "L", np.nan), rstop_rs=livex.RSTOP_RS, next_pick="X")
    fl = [L for L in legs if L["leg"] == "flip_long"][0]
    assert fl["why"] == 1 and fl["exit_bar"] < NB - 1 and fl["gross"] == pytest.approx(-5000, rel=0.06)


def _db(tmp_path, monkeypatch):
    from mnha_research import config, db

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.sqlite", raising=False)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.sqlite", raising=False)
    return livex._db()


def _at(day, hh, mm, ss=0.0):
    return day * 86_400 + hh * 3600 + mm * 60 + ss - 19_800


def test_live_check_records_the_same_stop_and_re_entry_as_settle(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths()
    with con:
        con.execute("INSERT INTO livex_days(day, status, skip, pick, pick_px, decided_at, info) VALUES(?,?,?,?,?,?,?)",
                    (DAY, "decided", 0, "X", float(P["X"][3, 0]), _at(DAY, 9, 20, 40), json.dumps({"late": False})))
        con.executemany("INSERT INTO livex_rows(day, symbol, score, px_0920) VALUES(?,?,?,?)",
                        [(DAY, s, sc, float(P[s][3, 0])) for s, sc in (("X", -3.0), ("Y", -2.0), ("F0", 1.0))])
    monkeypatch.setattr(livex, "_partial_paths", lambda day, syms, upto: {s: P[s][:, :upto + 1] for s in syms if s in P})
    for b in range(1, 6):  # each 5-minute close, 10 s after it
        livex.rupee_stop_check(_at(DAY, 9, 20 + 5 * b, 10), con)
    ev = {k: (bar, val, json.loads(inf)) for k, bar, val, inf in con.execute("SELECT kind, bar, value, info FROM livex_events WHERE day=?", (DAY,))}
    settle = livex.price_day(DAY, "X", False, P, (False, None, np.nan), rstop_rs=livex.RSTOP_RS, next_pick="Y")
    assert ev["rstop"][0] == settle[0]["exit_bar"] == 3
    assert ev["rstop"][1] * (1 + 0.0003) == pytest.approx(settle[0]["exit"], rel=1e-6)
    assert ev["reentry"][0] == 3 and ev["reentry"][2]["symbol"] == "Y" and ev["reentry"][1] == pytest.approx(P["Y"][3, 3])
    legs = livex._legs_today(con, DAY, con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (DAY,)).fetchone())
    assert [(L["leg"], L["closed"], L["how"]) for L in legs] == [("short", True, "₹5,000 stop"), ("reentry_short", False, None)]
    assert legs[1]["entry"] == pytest.approx(settle[1]["entry"], rel=1e-9) and legs[1]["qty"] == settle[1]["qty"]
    assert livex.rupee_stop_check(_at(DAY - 1, 9, 35, 10), con)["why"].startswith("no ₹ stop or target in force")
