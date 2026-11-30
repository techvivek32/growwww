"""Top gainers scan and report: freshness, liquidity, ranking, and each rule's paper result (no network)."""
import numpy as np

from mnha_research import topgainers as tg

DAY0 = 1_796_000_000.0  # "today 09:00" for the freshness test


def q(prev, last, opn=None, ltt=DAY0 + 600, bid=None, ask=None):
    return {"ohlc": {"close": prev, "open": opn}, "last_price": last, "last_trade_time": ltt, "volume": 1000,
            "depth": {"buy": [{"price": bid}] if bid else [], "sell": [{"price": ask}] if ask else []}}


def test_row_fresh_liquid_and_gap():
    r = tg.row_of("A", q(100, 106, opn=105, bid=105.95, ask=106.05), DAY0)
    assert r["gap_pct"] == 5.0 and r["now_pct"] == 6.0 and r["fresh"] and r["liquid"]
    assert tg.row_of("B", q(100, 103, ltt=DAY0 - 3600), DAY0)["fresh"] is False  # yesterday's last trade
    assert tg.row_of("C", q(100, 103, bid=101, ask=103), DAY0)["liquid"] is False  # a 2% spread
    assert tg.row_of("D", q(100, 103), DAY0)["gap_pct"] == 3.0  # before the open, the auction price stands in
    assert tg.row_of("E", q(None, 103), DAY0) is None


def test_rank_skips_stale_and_illiquid():
    rows = [tg.row_of(s, q(100, 100 + g), DAY0) for s, g in [("A", 6), ("B", 5), ("C", 4), ("D", 3), ("E", 2), ("F", 1), ("G", -3), ("H", -1)]]
    rows.append(tg.row_of("Z", q(100, 120, ltt=DAY0 - 10), DAY0))  # stale: never ranked
    up, dn = tg.rank(rows)
    assert [r["symbol"] for r in up] == ["A", "B", "C", "D", "E"]
    assert [r["symbol"] for r in dn] == ["G", "H"]


def test_rule_pnl_signs():
    # A gaps up and keeps rising; B fades below its open by 09:20; L (a loser) recovers.
    paths = {"A": np.array([[100, 101], [102, 106], [99, 100], [101, 105]], float),
             "B": np.array([[100, 99], [100.5, 99.5], [98, 95], [99, 96]], float),
             "L": np.array([[50, 51], [51, 53], [49.5, 50], [50.5, 52.5]], float)}
    r = tg.rule_pnl(paths, ["A", "B"], ["L"], 20787)
    assert r["G1"]["trades"] == 2 and r["G2"]["names"] == ["A"] and r["G4"]["names"] == ["B"]
    assert r["G2"]["net_rs"] > 0 and r["G4"]["net_rs"] > 0 and r["G5"]["net_rs"] > 0 and r["G6"]["net_rs"] < 0
    assert abs(r["G1"]["net_rs"] + r["G3"]["net_rs"]) < 1000  # opposite sides, charges apart


def test_running_totals(tmp_path, monkeypatch):
    import json as _j
    monkeypatch.setattr(tg, "DIR", tmp_path)
    (tmp_path / "2026-11-30.json").write_text(_j.dumps({"report": {"rules": {"G1": {"net_rs": 100.0}, "G3": {"net_rs": -50.0}}}}))
    (tmp_path / "2026-12-02.json").write_text(_j.dumps({"report": {"rules": {"G1": {"net_rs": 999.0}}}}))  # a later day: not counted
    t = tg.running_totals("2026-12-01", {"G1": {"net_rs": -30.0}, "G3": {"net_rs": 20.0}})
    assert t["since"] == "2026-11-30" and t["days"] == 2
    assert t["rules"]["G1"] == {"net_rs": 70.0, "days": 2, "days_up": 1}
    assert t["rules"]["G3"] == {"net_rs": -30.0, "days": 2, "days_up": 1}
