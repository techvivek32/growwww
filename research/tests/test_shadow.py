"""The shadow snapshot's pure parts: a short's realistic fill from a quote, and the live-vs-replay report."""
import json

from mnha_research import shadow


def test_quote_fill_uses_the_bid_for_a_short():
    q = {"depth": {"buy": [{"price": 99.9}], "sell": [{"price": 100.1}]}, "last_price": 100.0, "last_trade_time": 1}
    f = shadow.quote_fill(q, 100.0)
    assert f["short_fill"] == 99.9 and f["spread_bps"] == 20.0 and f["gap_vs_0920_bps"] == 10.0
    assert shadow.quote_fill({"depth": {}, "last_price": 100.5}, 100.0)["gap_vs_0920_bps"] == -50.0  # no book: the LTP


def test_report_compares_live_and_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow, "DIR", tmp_path / "shadow")
    monkeypatch.setattr(shadow.config, "DATA", tmp_path)
    (tmp_path / "shadow").mkdir()
    (tmp_path / "forward" / "days").mkdir(parents=True)
    for d, live_pick, replay_pick in (("2026-12-04", "PAYTM", "PAYTM"), ("2026-12-07", "PAYTM", "KALYANKJIL")):
        (tmp_path / "shadow" / f"{d}.json").write_text(json.dumps({"date": d, "status": "decided", "pick": live_pick,
            "quotes": {live_pick: {"gap_vs_0920_bps": 4.0, "spread_bps": 3.0}}}))
        (tmp_path / "forward" / "days" / f"{d}.json").write_text(json.dumps({"book_a": {"pick": replay_pick}}))
    r = shadow.report()
    assert r["compared_with_replay"] == 2 and r["same_pick_pct"] == 50.0 and r["entry_gap_bps"]["mean"] == 4.0


def test_depth_impact_walks_the_bids_for_a_5L_short():
    q = {"depth": {"buy": [{"price": 999.5, "quantity": 200}, {"price": 999.0, "quantity": 200}, {"price": 998.0, "quantity": 1000}],
                   "sell": [{"price": 1000.5, "quantity": 300}]}}
    r = shadow.depth_impact(q, 500_000.0, -1)
    assert r["order_qty"] == 500 and r["filled_qty"] == 500 and not r["beyond_visible_depth"]
    assert r["avg_px"] == (200 * 999.5 + 200 * 999.0 + 100 * 998.0) / 500 and r["cost_vs_mid_bps"] > 0
    thin = {"depth": {"buy": [{"price": 999.5, "quantity": 10}], "sell": [{"price": 1000.5, "quantity": 10}]}}
    assert shadow.depth_impact(thin, 500_000.0, -1)["beyond_visible_depth"] is True
    assert shadow.depth_impact({"depth": {}}, 500_000.0, -1)["visible"] is False


def test_survey_report_by_size(tmp_path, monkeypatch):
    monkeypatch.setattr(shadow, "DIR", tmp_path)
    book = {"depth": {"buy": [{"price": 999.5, "quantity": 600}], "sell": [{"price": 1000.5, "quantity": 50}]}}
    rows = {"X": {"at": "09:21:40", "spread_bps": 10.0, "short": {str(int(v)): shadow.depth_impact(book, v, -1) for v in shadow.SURVEY_VALUES},
                  "buy": {str(int(v)): shadow.depth_impact(book, v, 1) for v in shadow.SURVEY_VALUES}}}
    (tmp_path / "survey-2026-12-04.json").write_text(json.dumps({"date": "2026-12-04", "rows": rows}))
    r = shadow.survey_report()
    assert r["days"] == 1 and r["timestamps"]["earliest"] == "09:21:40"
    assert r["by_size"]["short ₹500,000"]["fully_covered_by_visible_depth_pct"] == 100.0  # 500 shares needed, 600 bid
    assert r["by_size"]["buy ₹500,000"]["fully_covered_by_visible_depth_pct"] == 0.0  # only 50 offered
    assert r["per_stock_short_5L"]["X"]["covered_pct"] == 100.0 and "ESTIMATES" in r["note"]
