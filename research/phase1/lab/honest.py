# NOTES Addendum B item 3: time-honest Book A. Per panel, the 100k-variant search is rerun on that panel's inputs and each test
# year's Book A variant (no auction leg, lcb, top 1; overnight leg off as in Book A) is chosen from earlier years only.
import json
import numpy as np
from p1common import S, E, V, NOA, D23, HERE, load, inputs, book_a, summ
vfix = book_a(); out = {"fixed_variant": S.describe(vfix)}
for panel, kind in (("old", None), ("v2", "identical"), ("v2", "retrained"), ("v3", "identical"), ("v3", "retrained")):
    name = panel if kind is None else f"{panel}_{kind}"
    A = S.arrays(load(panel), inputs(panel, kind))
    agg = S.run_all(A, V[NOA])
    ch = S.select(agg, A["year_list"], "lcb", 1)
    parts, chosen = [], {}
    for Y, idx in ch.items():
        v = V[NOA[idx[0]]].copy(); v[E.P_ON] = 0
        p = S.daily(A, v); parts.append(p[A["years"] == Y])
        chosen[int(Y)] = {"same_as_current_book_a": bool((v == vfix).all()), "variant": S.describe(v), "vector": v.tolist()}
    import pandas as pd
    ph = pd.concat(parts)
    pf = S.daily(A, vfix); pf = pf[pf.index >= D23]
    out[name] = {"time_honest_2023_2026": summ(ph), "fixed_vector_2023_2026": summ(pf), "chosen": chosen}
    print(name, json.dumps({k: out[name][k] for k in ("time_honest_2023_2026", "fixed_vector_2023_2026")}), flush=True)
json.dump(out, open(HERE / "honest.json", "w"), indent=1, default=str)
