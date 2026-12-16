"""The Exit button on the paper page (owner, 16 Dec 2026): Book A's open paper leg, the 09:20 short or the 10:15 flip's long,
closed by hand at the live price; the live card, settle and the day-loss lock agree, and the real-money executor's feed
never sees it."""
import pytest

from mnha_research import live, livex
from test_day_lock import DAY, _db, _decided, _flip, paths

ROW = "SELECT status, skip, pick, pick_px, flip, flip_symbol, flip_px FROM livex_days WHERE day=?"


def _at(monkeypatch, hh, mm, **px):
    monkeypatch.setattr(live, "minute_ist", lambda *a: hh * 60 + mm)
    monkeypatch.setattr(livex, "_ltp_many", lambda syms: {s: px[s] for s in syms if s in px})


def _settle(monkeypatch, P):
    monkeypatch.setattr(live, "minute_ist", lambda *a: 15 * 60 + 20)
    monkeypatch.setattr(livex, "_paths_today", lambda day, syms: {s: P[s] for s in syms if s in P})
    return livex.settle(DAY)


def _legs(con):
    return [(L["leg"], L["closed"], L["how"]) for L in livex._legs_today(con, DAY, tuple(con.execute(ROW, (DAY,)).fetchone()))]


def _feed(now=1.0e9):
    out = livex.today_state(now)
    return {k: v for k, v in out.items() if k not in ("as_of", "minute", "last_mark_at")}


def test_exit_closes_the_short_and_settles_at_that_price(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.005)
    _decided(con, P)
    _at(monkeypatch, 9, 50, X=95.0)
    before = _feed()
    res = livex.admin_exit("x ")
    assert res["leg"] == "short" and res["net"] == pytest.approx(25_000, rel=0.03)
    assert _legs(con) == [("short", True, "admin")]
    assert _feed() == before  # the real-money executor sees nothing
    # the 10:15 flip is still the rule's own record, but the paper book buys nothing
    assert _flip(con, monkeypatch, P)["flip"]
    assert _legs(con) == [("short", True, "admin")]
    st = _settle(monkeypatch, P)
    assert [(L["leg"], L["exit_reason"]) for L in st["legs"]] == [("short", "admin")]
    assert st["net_rs"] == pytest.approx(res["net"], abs=1)


def test_exit_sells_the_flip_long_and_settles_at_that_price(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.005)
    _decided(con, P)
    assert "BUY L" in _flip(con, monkeypatch, P)["action"]
    short_net = livex.day_lock_state(DAY)["book_a_rs"]
    _at(monkeypatch, 12, 2, L=106.0, X=90.0)
    before = _feed()
    with pytest.raises(RuntimeError, match="not open"):  # the short the page may still be showing went at 10:15
        livex.admin_exit("X")
    res = livex.admin_exit("L")
    assert res["leg"] == "flip_long" and res["net"] == pytest.approx((106 / 104 - 1) * 500_000, rel=0.06)
    assert _legs(con) == [("short", True, "10:15 flip"), ("flip_long", True, "admin")]
    assert _feed() == before
    assert livex.day_lock_state(DAY)["book_a_rs"] == pytest.approx(short_net + res["net"], abs=1)
    st = _settle(monkeypatch, P)
    assert [(L["leg"], L["exit_reason"], L["exit_bar"]) for L in st["legs"]] == [("short", "flip cover", livex.FLIP_BAR), ("flip_long", "admin", 33)]
    assert st["legs"][1]["net"] == pytest.approx(res["net"], abs=1)
    assert livex.settle(DAY)["net_rs"] == st["net_rs"]  # settling again gives the same day


def test_without_an_exit_the_flip_long_runs_to_the_square_off(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.005)
    _decided(con, P)
    _flip(con, monkeypatch, P)
    st = _settle(monkeypatch, P)
    assert [(L["leg"], L["exit_bar"]) for L in st["legs"]] == [("short", livex.FLIP_BAR), ("flip_long", livex.EXIT_BAR)]


def test_a_second_click_is_refused_and_the_first_price_stands(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    P = paths(0.005)
    _decided(con, P)
    _flip(con, monkeypatch, P)
    _at(monkeypatch, 12, 2, L=106.0)
    livex.admin_exit("L")
    _at(monkeypatch, 12, 3, L=50.0)
    with pytest.raises(RuntimeError, match="not open"):
        livex.admin_exit("L")
    assert con.execute("SELECT value FROM livex_events WHERE day=? AND kind='admin_close_flip'", (DAY,)).fetchone()[0] == 106.0


@pytest.mark.parametrize("hh,mm", [(9, 19), (15, 15), (15, 40)])
def test_no_exit_outside_the_session(tmp_path, monkeypatch, hh, mm):
    con = _db(tmp_path, monkeypatch)
    _decided(con, paths(0.005))
    _at(monkeypatch, hh, mm, X=95.0)
    with pytest.raises(RuntimeError, match="09:20 to 15:15"):
        livex.admin_exit("X")


def test_no_live_price_closes_nothing(tmp_path, monkeypatch):
    con = _db(tmp_path, monkeypatch)
    _decided(con, paths(0.005))
    _at(monkeypatch, 9, 50)
    with pytest.raises(RuntimeError, match="no live price"):
        livex.admin_exit("X")
    assert _legs(con) == [("short", False, None)]


def test_the_endpoint_needs_the_token_and_answers_the_page(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from mnha_research import api

    con = _db(tmp_path, monkeypatch)
    _decided(con, paths(0.005))
    _at(monkeypatch, 9, 50, X=95.0)
    monkeypatch.setenv("MNHA_API_TOKEN", "t0ken")
    with pytest.raises(HTTPException) as e:
        api.book_a_exit({"symbol": "X"}, "Bearer wrong")
    assert e.value.status_code == 401 and _legs(con) == [("short", False, None)]
    assert api.book_a_exit({"symbol": "X"}, "Bearer t0ken")["trade"]["symbol"] == "X"
    with pytest.raises(HTTPException) as e:
        api.book_a_exit({"symbol": "X"}, "Bearer t0ken")
    assert e.value.status_code == 400 and "not open" in e.value.detail
