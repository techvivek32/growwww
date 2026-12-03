# Shared loaders for the Phase 1 follow-ups: panels, cached inputs, and Book A's fixed parameter vector.
import sys
from pathlib import Path
import numpy as np, pandas as pd
from mnha_research import lab
sys.path.insert(0, str(Path.home() / ".mnha-lab/lab/exp/search"))
import search as S, prep, engine as E
HERE = Path(__file__).resolve().parent; LABD = Path.home() / ".mnha-lab/lab/data"
PANEL = {"old": "lab", "v2": "lab_v2", "v3": "lab_v3"}
CACHES = {("old", None): prep.CACHE, ("v2", "identical"): HERE / "cache_identical", ("v2", "retrained"): HERE / "cache_retrained",
          ("v3", "identical"): HERE / "cache_identical_v3", ("v3", "retrained"): HERE / "cache_retrained_v3"}
D22 = (pd.Timestamp("2022-01-01") - pd.Timestamp("1970-01-01")).days
D23 = (pd.Timestamp("2023-01-01") - pd.Timestamp("1970-01-01")).days
_L = {}
def load(panel):
    if panel not in _L:
        L0 = lab.LAB; lab.LAB = LABD / PANEL[panel]
        try:
            _L[panel] = lab.load()
        finally:
            lab.LAB = L0
    return _L[panel]
def inputs(panel, kind=None):
    c0 = prep.CACHE; prep.CACHE = CACHES[(panel, kind)]
    try:
        p = prep.CACHE / f"inputs_{prep.data_key(load(panel))}.npz"
        assert p.exists(), f"no cached inputs for {panel}/{kind}: {p}"
        return prep.load(load(panel), verbose=False)
    finally:
        prep.CACHE = c0
V = np.load(Path.home() / ".mnha-lab/lab/exp/search/variants_100004.npy")
DEV = np.load(Path.home() / ".mnha-lab/lab/exp/search/agg_dev_100004.npy")
NOA = np.nonzero(V[:, 0] == 0)[0]
def book_a():
    A = S.arrays(load("old"), inputs("old"))
    v = V[NOA[S.select(DEV[NOA], A["year_list"], "lcb", 1)[2026][0]]].copy(); v[E.P_ON] = 0
    return v
def summ(p):
    p = p.fillna(0)
    mo = p.groupby(pd.to_datetime(p.index, unit="D").to_period("M")).sum(); yr = p.groupby(pd.to_datetime(p.index, unit="D").year).sum()
    eq = 500000 + p.cumsum(); dd = float(((eq.cummax() - eq) / eq.cummax()).max()); tr = p[p != 0]
    return {"net_rs": int(p.sum()), "per_month_pct": round(float(mo.mean()) / 5000, 2), "max_dd_pct": round(dd * 100, 1), "worst_day_rs": int(p.min()),
            "worst_month_rs": int(mo.min()), "positive_months_pct": round(100 * float((mo > 0).mean()), 1),
            "day_profit_factor": round(float(tr[tr > 0].sum() / -tr[tr < 0].sum()), 2), "trade_days": int(len(tr)), "by_year_rs": {int(k): int(x) for k, x in yr.items()}}
