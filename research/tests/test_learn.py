"""The self-learning engine (paper only): learns without hindsight, promotes a rule set only through the gate, and the
paper engine applies a learned rule set only from the day it takes effect."""
import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from mnha_research import learn, livex

EPOCH = dt.date(1970, 1, 1)


def _day(iso):
    return (dt.date.fromisoformat(iso) - EPOCH).days


def test_grid_has_the_current_rules_and_no_re_entry_without_a_stop():
    combos = learn.all_combos()
    assert all(not (c["reentries"] and not c["stop_rs"]) for c in combos)
    cur, _ = learn.champion_now()
    assert cur in combos


def test_params_for_applies_a_learned_rule_set_only_from_its_day(tmp_path, monkeypatch):
    f = tmp_path / "champion.json"
    monkeypatch.setattr(livex, "LEARN_FILE", f)
    monkeypatch.setattr(livex, "_PCACHE", {"mtime": None, "hist": []})
    before = livex.params_for(_day("2026-12-08"))
    assert before == livex.base_params(_day("2026-12-08"))
    f.write_text(json.dumps({"history": [{"from": "2026-12-09", "params": {"target_rs": 7500.0, "guard": "close_call"}}]}))
    assert livex.params_for(_day("2026-12-08")) == before
    after = livex.params_for(_day("2026-12-09"))
    assert after["target_rs"] == 7500.0 and after["guard"] == "close_call" and after["stop_rs"] == livex.RSTOP_RS


def test_apply_params_regime_off_and_guard():
    df = pd.DataFrame({"symbol": ["A", "B", "C"], "score": [-1.00, -0.99, 2.0], "n_gap": [0.0] * 3, "gap920": [0.0] * 3})
    flags = {"skip": True, "monday": True}
    assert livex.apply_params(flags, df, {"regime": False, "guard": None})["skip"] is False
    g = livex.apply_params({"skip": False}, df, {"regime": True, "guard": "close_call"})
    assert g["skip"] is True and g["guard"] == "close_call"  # the two lowest scores nearly tied


def test_matrix_blocks_regime_and_guard_days():
    nb = len(learn.base_combos())
    S = {"days": np.array([1, 2, 3]), "nets": np.full((3, nb), 100.0), "regime_skip": np.array([True, False, False]),
         "feats": [{}, {"close_call": True}, {}]}
    N = learn.matrix(S)
    combos = learn.all_combos()
    j_reg = next(j for j, c in enumerate(combos) if c["regime"] and c["guard"] is None)
    j_cc = next(j for j, c in enumerate(combos) if not c["regime"] and c["guard"] == "close_call")
    assert N[:, j_reg].tolist() == [0.0, 100.0, 100.0]
    assert N[:, j_cc].tolist() == [100.0, 0.0, 100.0]


def test_walk_forward_chooses_each_month_from_earlier_months_only():
    days = np.array([_day(f"2022-12-{d:02d}") for d in range(1, 21)] + [_day(f"2023-01-{d:02d}") for d in range(2, 22)])
    N = np.zeros((len(days), 2))
    dec = np.array([d < _day("2023-01-01") for d in days])
    N[dec, 0], N[~dec, 1] = 1000.0, 5000.0  # combo 0 good in December, combo 1 better in January
    oos, picks = learn.walk_forward(days, N)
    assert picks == [("2023-01", 0)]  # January is judged with December's choice: no hindsight
    assert np.nansum(oos) == 0.0


def _set(tmp_path, monkeypatch, good):
    monkeypatch.setattr(learn, "DIR", tmp_path)
    monkeypatch.setattr(livex, "LEARN_FILE", tmp_path / "champion.json")
    monkeypatch.setattr(livex, "_PCACHE", {"mtime": None, "hist": []})
    days = np.array([d for d in range(_day("2022-01-03"), _day("2023-12-29")) if (EPOCH + dt.timedelta(d)).weekday() < 5])
    rng = np.random.default_rng(7)
    bases = learn.base_combos()
    nets = rng.normal(0, 3000, (len(days), len(bases)))
    cur, _ = learn.champion_now()
    jcur = bases.index({k: cur[k] for k in learn.GRID})
    jg = bases.index(good)
    nets[:, jcur] += 200.0
    nets[:, jg] += 2500.0
    np.savez(tmp_path / "set.npz", key=learn.grid_key(), days=days, nets=nets, regime_skip=np.zeros(len(days), bool),
             feats=np.array([{} for _ in days], dtype=object))
    return days


def test_gate_promotes_a_rule_set_that_beats_the_current_rules_out_of_sample(tmp_path, monkeypatch):
    good = {"stop_rs": 3000.0, "target_rs": 7500.0, "reentries": 1, "mstop": 0.004, "flip_thr": 0.005}
    days = _set(tmp_path, monkeypatch, good)
    monkeypatch.setattr(learn.lab, "load", lambda final=False: None)
    monkeypatch.setattr(learn, "_scores", lambda L: None)
    stress = iter([900_000.0, 100_000.0])  # the learner, then the rules in force, with 5 bps more slippage
    monkeypatch.setattr(learn, "_stress", lambda L, score, ds, cod: next(stress))
    out = learn.decide(int(days[-1]) + 1)
    assert out["promoted"] is True and out["learner_oos_net"] > out["current_net"]
    hist = json.loads((tmp_path / "champion.json").read_text())["history"]
    assert len(hist) == 1 and {k: hist[0]["params"][k] for k in learn.GRID} == good
    # a week has not passed: no second change, whatever the numbers
    stress2 = iter([900_000.0, 100_000.0])
    monkeypatch.setattr(learn, "_stress", lambda L, score, ds, cod: next(stress2))
    assert learn.decide(int(days[-1]) + 1)["promoted"] is False


def test_gate_keeps_the_rules_when_the_learner_does_not_win(tmp_path, monkeypatch):
    cur, _ = learn.champion_now()
    days = _set(tmp_path, monkeypatch, {k: cur[k] for k in learn.GRID})  # the current rules are the good ones
    out = learn.decide(int(days[-1]) + 1)
    assert out["promoted"] is False and not (tmp_path / "champion.json").exists()


def test_the_learner_prices_a_day_with_the_paper_book_s_own_code():
    from mnha_research.lab import NB

    rng = np.random.default_rng(3)
    syms = [f"S{i}" for i in range(40)]
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.002, (40, NB)), axis=1))
    o = np.concatenate([c[:, :1], c[:, :-1]], axis=1)
    h, lo, v = np.maximum(o, c) * 1.001, np.minimum(o, c) * 0.999, np.ones((40, NB))
    learn._W.update(o=o, h=h, l=lo, c=c, v=v)
    score = rng.normal(0, 1, 40)
    day = livex.TARGET_FROM
    d, nets, feats = learn._sim_day((day, np.arange(40), syms, score, np.zeros(40), np.zeros(40), np.full(40, 0.5), {"stocks": {}, "agent": False}, 3.0))
    P = {s: np.stack([o[i], h[i], lo[i], c[i], v[i]]) for i, s in enumerate(syms)}
    order = np.argsort(score, kind="stable")
    cur = {"stop_rs": 5000.0, "target_rs": 5000.0, "reentries": 1, "mstop": 0.005, "flip_thr": 0.0025}
    legs = livex.price_day(day, syms[order[0]], False, P, livex.flip_decision(P, 0.0025), rstop_rs=5000.0, next_pick=syms[order[1]],
                           target_rs=5000.0, mstop=0.005)
    assert nets[learn.base_combos().index(cur)] == pytest.approx(sum(L["net"] for L in legs))
    assert feats["pick"] == syms[order[0]]


def test_journal_keeps_every_past_paper_trade_once_with_its_mistake(tmp_path, monkeypatch):
    from mnha_research import manual

    monkeypatch.setattr(learn, "DIR", tmp_path)
    trades = [{"symbol": "MANAPPURAM", "side": "short", "entry": 264.22, "exit": 262.13, "entry_time": "11:25:56", "day": "2026-12-04",
               "status": "closed", "net": 3731.15, "why": "₹4,000 target", "book": "manual"},
              {"symbol": "IEX", "side": "long", "entry": 171.0, "exit": 168.0, "entry_time": "09:30:00", "day": "2026-11-25",
               "status": "closed", "net": -4057.0, "why": "trailing stop 0.8% from 1171.00", "book": "active"},
              {"symbol": "X", "side": "short", "entry": 1.0, "entry_time": "10:00:00", "day": "2026-12-07", "status": "open", "net": None}]
    monkeypatch.setattr(manual, "_load", lambda: trades)
    assert learn.journal()["journaled"] == 2
    rows = [json.loads(x) for x in (tmp_path / "journal.jsonl").read_text().splitlines()]
    assert {r["symbol"]: r["mistake"] for r in rows} == {"MANAPPURAM": None, "IEX": "stopped out"}
    assert learn.journal()["journaled"] == 0  # once


def test_a_rule_set_without_a_stop_is_never_chosen(tmp_path, monkeypatch):
    nostop = {"stop_rs": 0.0, "target_rs": 0.0, "reentries": 0, "mstop": 0.0, "flip_thr": 0.005}
    days = _set(tmp_path, monkeypatch, nostop)  # the best rule set by far has no stop
    out = learn.decide(int(days[-1]) + 1)
    assert out["candidate"]["stop_rs"] > 0
    oos, picks = learn.walk_forward(days, learn.matrix(dict(np.load(tmp_path / "set.npz", allow_pickle=True))))
    assert all(learn.all_combos()[j]["stop_rs"] > 0 for _, j in picks)


def test_gainer_and_loser_guards():
    df = pd.DataFrame({"symbol": ["A", "B"], "score": [-2.0, 1.0], "n_gap": [0.0, 0.0], "gap920": [0.0, 0.0], "p_r1": [0.02, 0.5]})
    assert livex.guard_hit("yday_loser", df) == "yday_loser" and livex.guard_hit("yday_gainer", df) is None
    df.loc[0, "p_r1"] = 0.98
    assert livex.guard_hit("yday_gainer", df) == "yday_gainer" and livex.guard_hit("yday_loser", df) is None


def test_data_suspects_flags_an_unadjusted_jump():
    from types import SimpleNamespace

    days = np.arange(100, 170)
    C = np.full((70, 3), 100.0)
    C[40:, 0] = 50.0  # a bonus never adjusted: -50% in one day
    C[55, 1] = 125.0  # one bad print: +25% then back
    p = SimpleNamespace(days=days, symbols=["TECHM", "BADPRINT", "OK"], C=C)
    assert livex.data_suspects(p, 169) == {"TECHM", "BADPRINT"}
    assert livex.data_suspects(p, 105) == set()  # nothing in the 60 sessions before that day
