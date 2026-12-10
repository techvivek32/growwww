"""The owner's day-loss lock (10 Dec 2026): after a ₹10,000 realised paper loss in a day, nothing new opens (Book A's flip
buy, a manual trade, an admin reversal into a long); covers and exits still happen."""
import json

import numpy as np
import pytest

from mnha_research import live, livex, manual
from mnha_research.lab import NB

DAY = livex.DAY_LOCK_FROM  # 11 Dec 2026
N_FLAT = max(live.MIN_ROWS, 40)


def bars(closes, open0=None):
    c = np.array(list(closes) + [closes[-1]] * (NB - len(closes)), dtype=float)
    o = np.concatenate([[c[0] if open0 is None else open0], c[:-1]])
    return np.stack([o, np.maximum(o, c), np.minimum(o, c), c, np.ones(NB)])


def paths(pick_up: float):
    """X (the 09:20 short) rises `pick_up` by 10:15; L is the top gainer; the rest are up 0.3% since the open, so the median
    stock is above the 0.25% flip line while the average stays under the 0.5% market stop."""
    P = {"X": bars([100.0 * (1 + pick_up * k / 11) for k in range(12)]), "L": bars([100.0 * (1 + 0.04 * k / 11) for k in range(12)])}
    for k in range(N_FLAT):
        P[f"F{k}"] = bars([50.0 * (1 + 0.003 * j / 11) for j in range(12)])
    return P


def _db(tmp_path, monkeypatch):
    from mnha_research import config, db

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.sqlite", raising=False)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.sqlite", raising=False)
    monkeypatch.setattr(manual, "PATH", tmp_path / "manual_trades.json")
    monkeypatch.setattr(live, "today_ist", lambda *a: DAY)
    # the rules in force on the server: November's Book A pinned by the owner from 9 Dec (data/learn/champion.json)
    learn = tmp_path / "champion.json"
    learn.write_text(json.dumps({"history": [{"from": "2026-12-09", "params": {
        "stop_rs": 0.0, "target_rs": 0.0, "reentries": 0, "mstop": 0.005, "flip_thr": 0.0025, "regime": True, "guard": None}}]}))
    monkeypatch.setattr(livex, "LEARN_FILE", learn)
    monkeypatch.setitem(livex._PCACHE, "mtime", None)
    return livex._db()


def _decided(con, P, day=DAY):
    with con:
        con.execute("INSERT INTO livex_days(day, status, skip, pick, pick_px, decided_at, info) VALUES(?,?,?,?,?,?,?)",
                    (day, "decided", 0, "X", float(P["X"][3, 0]), 0.0, json.dumps({"late": False})))
        con.executemany("INSERT INTO livex_rows(day, symbol, score, px_0920) VALUES(?,?,?,?)",
                        [(day, s, (-3.0 if s == "X" else 0.0), float(P[s][3, 0])) for s in P])


def _flip(con, monkeypatch, P):
    monkeypatch.setattr(live, "minute_ist", lambda *a: 10 * 60 + 16)
    monkeypatch.setattr(livex, "_partial_paths", lambda day, syms, upto: {s: P[s][:, :upto + 1] for s in syms if s in P})
    return livex.flip()


def test_flip_after_a_big_loss_covers_the_short_and_buys_nothing(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.03)  # the ₹5L short is ≈ ₹15,000 down at 10:15
    _decided(con, P)
    out = _flip(con, monkeypatch, P)
    assert out["flip"] and out["day_lock"]["locked"] and out["day_lock"]["not_bought"] == "L" and "NOT bought" in out["action"]
    assert out["day_lock"]["book_a_rs"] == pytest.approx(-15_000, rel=0.05)
    row = con.execute("SELECT status, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (DAY,)).fetchone()
    assert tuple(row) == ("flipped", 1, None, None)
    assert con.execute("SELECT 1 FROM livex_events WHERE day=? AND kind='day_lock'", (DAY,)).fetchone()
    # the live card: the short closed by the flip, no long
    legs = livex._legs_today(con, DAY, con.execute("SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?", (DAY,)).fetchone())
    assert [(L["leg"], L["closed"], L["how"]) for L in legs] == [("short", True, "10:15 flip")]
    # settle: the short covered at 10:15, nothing else
    monkeypatch.setattr(live, "minute_ist", lambda *a: 15 * 60 + 20)
    monkeypatch.setattr(livex, "_paths_today", lambda day, syms: {s: P[s] for s in syms if s in P})
    st = livex.settle(DAY)
    assert [(L["leg"], L["exit_bar"], L["exit_reason"]) for L in st["legs"]] == [("short", livex.FLIP_BAR, "flip cover")]
    # and no new manual trade today
    with pytest.raises(ValueError, match="day-loss lock"):
        manual.open_trade("TCS", "long", watch=False)


def test_flip_after_a_small_loss_buys_the_top_gainer(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.005)  # ≈ ₹2,500 down
    _decided(con, P)
    out = _flip(con, monkeypatch, P)
    assert out["flip"] and not out["day_lock"]["locked"] and "BUY L" in out["action"]
    assert con.execute("SELECT flip_symbol FROM livex_days WHERE day=?", (DAY,)).fetchone()[0] == "L"


def test_settle_applies_the_lock_when_the_live_flip_never_ran(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.03)
    _decided(con, P)
    monkeypatch.setattr(live, "minute_ist", lambda *a: 15 * 60 + 20)
    monkeypatch.setattr(livex, "_paths_today", lambda day, syms: {s: P[s] for s in syms if s in P})
    st = livex.settle(DAY)
    assert [L["leg"] for L in st["legs"]] == ["short"] and st["legs"][0]["exit_bar"] == livex.FLIP_BAR
    assert tuple(con.execute("SELECT flip, flip_symbol FROM livex_days WHERE day=?", (DAY,)).fetchone()) == (1, None)


def test_other_books_losses_count_and_the_lock_starts_on_11_dec(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    date = livex.day_to_date(DAY).isoformat()
    manual.PATH.write_text(json.dumps([{"day": date, "book": "manual", "symbol": "DATAPATTNS", "status": "closed", "net": -10_500.0,
                                        "exit_time": "11:00:00"}]))
    s = livex.day_lock_state(DAY)
    assert s["locked"] and s["other_books_rs"] == -10_500.0 and s["limit_rs"] == 10_000.0
    assert not livex.day_lock_state(DAY, upto_hms="10:59:59")["locked"]  # closed later than the moment asked about
    with pytest.raises(ValueError, match="day-loss lock"):
        manual.open_trade("TCS", "long", watch=False)
    # before 11 Dec there is no lock (settled days keep their rules)
    prev = DAY - 1
    manual.PATH.write_text(json.dumps([{"day": livex.day_to_date(prev).isoformat(), "status": "closed", "net": -50_000.0}]))
    assert livex.day_lock_state(prev)["limit_rs"] == 0.0 and not livex.day_lock_state(prev)["locked"]


def test_a_small_loss_still_allows_a_manual_trade(tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    manual.PATH.write_text(json.dumps([{"day": livex.day_to_date(DAY).isoformat(), "symbol": "INFY", "status": "closed", "net": -9_999.0}]))
    monkeypatch.setattr(live, "ltp", lambda syms: ({"TCS": 3000.0, "NIFTY": 25000.0}, 1.0e9))
    rec = manual.open_trade("TCS", "long", watch=False)
    assert rec["status"] == "open" and rec["symbol"] == "TCS"


def test_admin_reversal_into_a_long_is_refused_but_a_cover_is_not(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.03)
    _decided(con, P)
    monkeypatch.setattr(live, "minute_ist", lambda *a: 10 * 60 + 5)
    monkeypatch.setattr(livex, "_ltp_many", lambda syms: {"X": 103.0})  # covering now books ≈ −₹15,000
    with pytest.raises(RuntimeError, match="day-loss lock"):
        livex.admin_reverse("reverse")
    assert livex.admin_reverse("cover")["mode"] == "cover"


def test_a_lock_check_that_fails_buys_nothing_but_never_stalls_the_flip(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.005)  # a small loss: only the failed check stops the buy

    def boom(*a, **k):
        raise OSError("manual_trades.json unreadable")

    monkeypatch.setattr(livex, "_other_books_realised", boom)
    _decided(con, P)
    out = _flip(con, monkeypatch, P)
    assert out["flip"] and "could not be checked" in out["action"] and "L NOT bought" in out["action"]
    assert tuple(con.execute("SELECT status, flip, flip_symbol FROM livex_days WHERE day=?", (DAY,)).fetchone()) == ("flipped", 1, None)
