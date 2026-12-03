# NOTES Addendum C item 5: Book A under conservative execution-cost assumptions (assumptions, not measurements).
import json
import numpy as np, pandas as pd
from p1common import S, E, D22, D23, HERE, load, inputs, book_a, summ
vfix = book_a(); H = json.load(open(HERE / "honest.json"))
SLIPS, MULTS = (3, 5, 10, 15, 20), (1.0, 2.0)
def honest_series(A, name, slip, mult):
    parts = []
    for Y, c in H[name]["chosen"].items():
        p = S.daily(A, np.array(c["vector"], dtype=V_DTYPE), slip_bps=slip, mult=mult); parts.append(p[A["years"] == int(Y)])
    return pd.concat(parts)
V_DTYPE = vfix.dtype
books = [("old, fixed vector (2022-01 on)", "old", None, "fixed"), ("v3 identical models, fixed vector", "v3", "identical", "fixed"),
         ("v3 retrained, fixed vector", "v3", "retrained", "fixed"), ("v3 identical models, time-honest (2023-01 on)", "v3", "identical", "v3_identical"),
         ("v3 retrained, time-honest (2023-01 on)", "v3", "retrained", "v3_retrained")]
out = {}
for label, panel, kind, how in books:
    A = S.arrays(load(panel), inputs(panel, kind))
    def series(slip, mult):
        if how == "fixed":
            p = S.daily(A, vfix, slip_bps=slip, mult=mult); return p[p.index >= D22].fillna(0)
        return honest_series(A, how, slip, mult).fillna(0)
    grid = {f"slip {s} bps, charges x{m:g}": {k: summ(series(s, m))[k] for k in ("net_rs", "per_month_pct", "max_dd_pct", "worst_day_rs")} for s in SLIPS for m in MULTS}
    be = {}
    for m in MULTS:
        lo, hi = 0.0, 200.0
        if series(hi, m).sum() > 0:
            be[f"x{m:g}"] = ">200"; continue
        for _ in range(30):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if series(mid, m).sum() > 0 else (lo, mid)
        be[f"x{m:g}"] = round((lo + hi) / 2, 1)
    out[label] = {"grid": grid, "break_even_slip_bps_per_fill": be, "trade_days": summ(series(3, 1.0))["trade_days"]}
    print(label, json.dumps(be), json.dumps({k: v["per_month_pct"] for k, v in grid.items()}), flush=True)
json.dump(out, open(HERE / "costs.json", "w"), indent=1)
