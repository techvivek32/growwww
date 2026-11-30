"""The day's watchlists: the watchlist file update, gap ranking and freshness, the news stocks (no network)."""
import json

from mnha_research import daylists as dl

DAY0 = 1_796_000_000.0


def test_set_lists_keeps_the_owners_lists(tmp_path):
    p = tmp_path / "watchlists.json"
    p.write_text(json.dumps({"lists": [{"id": "default", "name": "My watchlist", "symbols": ["PNB", "ITC"]}]}))
    dl.set_lists({"auto-gainers": ["enrin", "MCX", "MCX"], "auto-news": []}, str(p))
    dl.set_lists({"auto-gainers": ["APLAPOLLO"]}, str(p))
    w = json.loads(p.read_text())["lists"]
    assert w[0] == {"id": "default", "name": "My watchlist", "symbols": ["PNB", "ITC"]}
    by = {x["id"]: x for x in w}
    assert by["auto-gainers"] == {"id": "auto-gainers", "name": "Top 5 gainers", "symbols": ["APLAPOLLO"]}
    assert by["auto-news"]["name"] == "Today's news stocks" and by["auto-news"]["symbols"] == []


def q(prev, last, opn=None, ltt=DAY0 + 600, bid=None, ask=None):
    return {"ohlc": {"close": prev, "open": opn}, "last_price": last, "last_trade_time": ltt,
            "depth": {"buy": [{"price": bid}] if bid else [], "sell": [{"price": ask}] if ask else []}}


def test_gap_rank_fresh_and_liquid_only():
    rows = [dl.gap_row("A", q(100, 104, opn=103), DAY0), dl.gap_row("B", q(100, 102), DAY0),
            dl.gap_row("OLD", q(100, 120, ltt=DAY0 - 60), DAY0), dl.gap_row("WIDE", q(100, 110, bid=105, ask=110), DAY0),
            dl.gap_row("C", q(100, 97), DAY0)]
    up, dn = dl.rank_gaps(rows)
    assert [r["symbol"] for r in up] == ["A", "B"] and up[0]["gap_pct"] == 3.0
    assert [r["symbol"] for r in dn] == ["C"]


def test_news_stocks_today_only(tmp_path, monkeypatch):
    monkeypatch.setattr(dl.config, "DATA", tmp_path)
    (tmp_path / "news_today.json").write_text(json.dumps({"day": "2026-11-30", "signals": {
        "INFY": {"n": 1, "score": 1}, "TATASTEEL": {"n": 2, "score": -2}, "BEL": {"n": 3, "score": 0}}}))
    assert dl.news_stocks("2026-11-30") == ["TATASTEEL", "INFY", "BEL"]
    assert dl.news_stocks("2026-12-01") == []


def test_paper_plan_order_and_one_trade_per_stock():
    plan = dl.paper_plan({"gainers": ["ENRIN", "APLAPOLLO"], "losers": ["FORTIS"], "fallers": ["HYUNDAI", "ENRIN"], "bad_news": ["APLAPOLLO", "TATASTEEL"]})
    assert [(b, s, side) for b, s, side, _ in plan] == [
        ("list-gainers", "ENRIN", "short"), ("list-gainers", "APLAPOLLO", "short"), ("list-losers", "FORTIS", "long"),
        ("list-movers", "HYUNDAI", "short"), ("list-news", "TATASTEEL", "short")]


def test_bad_news(tmp_path, monkeypatch):
    monkeypatch.setattr(dl.config, "DATA", tmp_path)
    (tmp_path / "news_today.json").write_text(json.dumps({"day": "2026-11-30", "signals": {
        "INFY": {"n": 1, "score": 1}, "TATASTEEL": {"n": 2, "score": -2}, "APLAPOLLO": {"n": 1, "score": -1}, "BEL": {"n": 3, "score": 0}}}))
    assert dl.bad_news("2026-11-30") == ["TATASTEEL", "APLAPOLLO"]


def test_watch_respects_no_market_stop(monkeypatch, tmp_path):
    from mnha_research import manual
    monkeypatch.setattr(manual, "PATH", tmp_path / "manual_trades.json")
    recs = [{"day": "2026-12-01", "book": "list-gainers", "side": "short", "symbol": "ENRIN", "entry": 100.0, "qty": 10, "stop": 101.0,
             "nifty_at_entry": 25000.0, "status": "open", "market_stop": False, "entry_time": "09:16:40"},
            {"day": "2026-12-01", "book": "manual", "side": "short", "symbol": "ITC", "entry": 400.0, "qty": 10, "stop": 404.0,
             "nifty_at_entry": 25000.0, "status": "open", "entry_time": "09:16:41"}]
    manual._save(recs)
    calls = {"n": 0}
    def ltp(syms):
        calls["n"] += 1
        if calls["n"] > 1:  # the second pass: everything is closed by 15:15
            monkeypatch.setattr(manual.live, "minute_ist", lambda now=None: 15 * 60 + 16)
        return {"ENRIN": 100.5, "ITC": 401.0, "NIFTY": 25200.0}, 0.0  # NIFTY +0.8%: only the ITC short (with a market stop) exits on it
    monkeypatch.setattr(manual.live, "ltp", ltp)
    monkeypatch.setattr(manual.live, "minute_ist", lambda now=None: 11 * 60)
    monkeypatch.setattr(manual.live, "today_ist", lambda now=None: 20788)
    monkeypatch.setattr(manual.time, "sleep", lambda s: None)
    manual.watch()
    by = {r["symbol"]: r for r in manual._load()}
    assert by["ITC"]["why"] == "market moved 0.5% against"
    assert by["ENRIN"]["why"] == "square-off 15:15"
