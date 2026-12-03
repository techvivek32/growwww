# Drawdowns in rupees on the fixed Rs 5L book (non-compounding), so periods with different start dates compare fairly.
import json
import numpy as np, pandas as pd
from p1common import S, D22, D23, HERE, load, inputs, book_a
vfix = book_a(); H = json.load(open(HERE / "honest.json"))
def ddrs(p):
    eq = p.cumsum(); dd = (eq.cummax().clip(lower=0) - eq).max()
    mo = p.groupby(pd.to_datetime(p.index, unit="D").to_period("M")).sum()
    return {"net_rs": int(p.sum()), "max_dd_rs": int(dd), "max_dd_pct_of_5L": round(100 * dd / 500000, 1), "worst_day_rs": int(p.min()),
            "worst_month_rs": int(mo.min()), "months": int(len(mo)), "per_month_rs": int(mo.mean())}
out = {}
for label, panel, kind, how in (("old fixed", "old", None, "fixed"), ("old time-honest", "old", None, "old"),
                                ("v3 identical fixed", "v3", "identical", "fixed"), ("v3 identical time-honest", "v3", "identical", "v3_identical"),
                                ("v3 retrained fixed", "v3", "retrained", "fixed"), ("v3 retrained time-honest", "v3", "retrained", "v3_retrained")):
    A = S.arrays(load(panel), inputs(panel, kind))
    for slip in (3, 10):
        if how == "fixed":
            p = S.daily(A, vfix, slip_bps=slip).fillna(0)
            out[f"{label}, 2022-01 on, slip {slip}"] = ddrs(p[p.index >= D22])
            out[f"{label}, 2023-01 on, slip {slip}"] = ddrs(p[p.index >= D23])
        else:
            parts = [S.daily(A, np.array(c["vector"], dtype=vfix.dtype), slip_bps=slip)[A["years"] == int(Y)] for Y, c in H[how]["chosen"].items()]
            out[f"{label}, 2023-01 on, slip {slip}"] = ddrs(pd.concat(parts).fillna(0))
for k, v in out.items():
    print(k, v)
json.dump(out, open(HERE / "dd_rs.json", "w"), indent=1)
