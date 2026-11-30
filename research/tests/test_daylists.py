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
