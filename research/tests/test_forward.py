"""The frozen forward test (Book A in NIFTY down-trends): eligibility, the trade, the risk engine, the report."""
import json

import numpy as np
import pandas as pd
import pytest

from mnha_research import forward as fw
from mnha_research.lab import NB


def bars(closes):
    c = np.array(list(closes) + [closes[-1]] * (NB - len(closes)), dtype=float)
    o = np.concatenate([[c[0]], c[:-1]])
    return np.stack([o, np.maximum(o, c), np.minimum(o, c), c, np.ones(NB)])


def test_trend_filter_uses_only_closes_before_the_day():
    up = pd.Series(np.linspace(20000, 26000, 80), index=range(1000, 1080))
    assert fw.nifty_trend(1080, up)["eligible"] is False
    down = pd.Series(np.linspace(26000, 22000, 80), index=range(1000, 1080))
    t = fw.nifty_trend(1080, down)
    assert t["eligible"] is True and t["nifty_prev_close"] == 22000.0 and t["ema9"] < t["ema20"]
    spike = down.copy(); spike.loc[1080] = 30000.0  # the day itself is never used
    assert fw.nifty_trend(1080, spike) == t


def test_leg_charges_slippage_and_the_5000_stop():
    a = bars([100.0 * 1.004 ** k for k in range(8)])
    mkt = np.zeros(NB)
    L = fw.leg(20791, a, "X", -1, 100.0, 0, NB - 1, mkt, 0.005, "short")
    assert L["why"] == "₹5,000 stop" and L["qty"] == 5001
    assert L["net"] == pytest.approx(L["gross_raw"] - L["slippage_rs"] - L["charges_rs"])
    assert -5400 < L["gross_raw"] - L["slippage_rs"] < -4900 and L["mae_rs"] > 0


def test_simulate_re_enters_once_and_covers_at_1015():
    P = {"X": bars([100.0 * 1.004 ** k for k in range(8)]), "Y": bars([200.0 - 0.1 * k for k in range(70)])}
    for k in range(20):
        P[f"F{k}"] = bars([50.0 * (1 - 0.0004 * j) for j in range(70)])  # the market drifts down: a re-entry is allowed
    sim = fw.simulate(20791, {"P": P, "ranked": ["X", "Y"] + [f"F{k}" for k in range(20)], "flags": {"skip": False}}, {})
    assert [L["leg"] for L in sim["legs"]] == ["short", "reentry_short"] and sim["cover_1015"] is False
    assert sim["legs"][1]["entry_bar"] == sim["legs"][0]["exit_bar"] and sim["legs"][1]["why"] == "15:15"
    # a strong 10:15: the short is covered there, with no long
    for k in range(20):
        P[f"F{k}"] = bars([50.0, 50.2, 50.4, 50.5, 50.6, 50.6, 50.6, 50.6, 50.6, 50.6, 50.6, 50.6, 50.6])
    P["X"] = bars([100.0] * 5)
    sim = fw.simulate(20791, {"P": P, "ranked": ["X", "Y"] + [f"F{k}" for k in range(20)], "flags": {"skip": False}}, {})
    assert sim["cover_1015"] is True and [L["why"] for L in sim["legs"]] in (["10:15 cover"], ["market stop"])


def test_run_day_risk_engine_and_report(tmp_path, monkeypatch):
    monkeypatch.setattr(fw, "DIR", tmp_path)
    P = {"X": bars([100.0 * 1.004 ** k for k in range(8)]), "Y": bars([200.0 + 0.1 * k for k in range(70)])}
    for k in range(20):
        P[f"F{k}"] = bars([50.0 * (1 - 0.0004 * j) for j in range(70)])
    df = pd.DataFrame({"symbol": ["X", "Y"], "score": [-2.0, -1.0], "gap920": [0.01, 0.0], "first_relvol": [1.5, 1.0]})
    ctx = {"P": P, "ranked": ["X", "Y"] + [f"F{k}" for k in range(20)], "flags": {"skip": False}, "df": df}
    monkeypatch.setattr(fw, "context", lambda day, models: ctx)
    monkeypatch.setattr(fw, "original", lambda day, c: {"skip": False, "net": -100.0, "legs": []})
    down = pd.Series(np.linspace(26000, 22000, 80), index=range(20700, 20780))
    state = fw._load_state()
    days = [20794, 20795, 20796, 20797, 20798]  # Mon 7 Dec .. Fri 11 Dec 2026 (20791 = Fri 4 Dec)
    recs = [fw.run_day(d, state, {}, down) for d in days]
    # each day: X stopped (≈ −₹5.2k), then Y re-entered and stopped too (≈ −₹5.2k): ≈ −₹10.4k a day
    assert recs[0]["status"] == "traded" and len(recs[0]["legs"]) == 2, recs[0]["risk_events"]
    assert recs[1]["status"] == "traded" and recs[2]["status"].startswith("eligible, skipped: the week's loss")  # −₹20.8k after day 2
    rep = fw.report()
    s = rep["summary"]
    assert s["legs"] == 4 and s["traded_days"] == 2 and s["net_rs"] < -20_000 and s["original_book_a_net_rs"] == -500.0
    assert rep["checks"]["≥ 100 legs and ≥ 6 months"] is False and rep["checks"]["profit factor > 1.30"] is False
    assert (tmp_path / "report.md").exists() and (tmp_path / "legs.csv").read_text().count("\n") == 5
    assert json.loads((tmp_path / "days" / "2026-12-09.json").read_text())["status"].startswith("eligible, skipped")


def test_no_re_entry_when_the_market_is_up():
    P = {"X": bars([100.0 * 1.004 ** k for k in range(8)]), "Y": bars([200.0] * 5)}
    for k in range(20):
        P[f"F{k}"] = bars([50.0 * (1 + 0.0002 * j) for j in range(70)])
    sim = fw.simulate(20791, {"P": P, "ranked": ["X", "Y"] + [f"F{k}" for k in range(20)], "flags": {"skip": False}}, {})
    assert [L["leg"] for L in sim["legs"]] == ["short"] and "average stock is up" in sim["risk_events"][0]
