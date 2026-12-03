# NOTES Addendum C item 4: model-instability distribution on v3 (retrained recipe), seeds from $SEEDS, output $OUT.
import json, os
import numpy as np, pandas as pd
from mnha_research import lab
from p1common import S, E, prep, D22, HERE, load, inputs, book_a, summ
from importlib import util
spec = util.spec_from_file_location("feat_strategy", prep.EXP / "features" / "strategy.py"); F = util.module_from_spec(spec); spec.loader.exec_module(F)
v = book_a(); bsc = int(v[E.P_BSC])
L = load("v3"); inp = inputs("v3", "retrained")
def run(ip):
    A = S.arrays(L, ip); p = S.daily(A, v).fillna(0)
    return p[p.index >= D22], {int(A["days"][d]): int(A["book_idx"][bsc, d, 0]) for d in range(len(A["days"]))}
p0, k0 = run(inp)
y = lab.demean(L, lab.ret(L, 0, lab.NB - 1)); day = L.df.day.to_numpy(); ud = np.unique(day)
Xb = lab.matrix(L, lab.F_STAGE2); Xe = lab.matrix(L, lab.F_STAGE2 + lab.F_EXTRA)
fb = F.first_bar_features(L); Xf = np.column_stack([Xb, fb[F.B_VOL].to_numpy(dtype=np.float32)])
out = {"unperturbed_v3_retrained": summ(p0), "refits": []}
for seed in [int(x) for x in os.environ.get("SEEDS", "1").split(",")]:
    drop = np.random.default_rng(seed).choice(ud, size=int(float(os.environ.get('DROP_FRAC', '0.02')) * len(ud)), replace=False)
    yp = y.copy(); yp[np.isin(day, drop)] = np.nan
    sc = {k: lab.walk_forward(L, X, yp, prep._model) for k, X in (("base", Xb), ("ext", Xe), ("fbv", Xf))}
    sc["avg"] = np.nanmean(np.stack([prep._z(sc["base"], day), prep._z(sc["ext"], day)]), axis=0)
    sc["ens3"] = np.nanmean(np.stack([prep._z(sc[k], day) for k in ("base", "ext", "fbv")]), axis=0)
    for k in ("avg", "ens3"):
        sc[k][~np.isfinite(sc["base"])] = np.nan
    ip = dict(inp); ip.update({f"book_{k}": x for k, x in sc.items()})
    p1, k1 = run(ip)
    days = [d for d in k0 if d >= D22]
    eq = p1.cumsum(); ddrs = float((eq.cummax().clip(lower=0) - eq).max())
    out["refits"].append({"seed": seed, "pick_changed_days": int(sum(k0[d] != k1.get(d) for d in days)), "of_days": len(days), "max_dd_rs": int(ddrs), **summ(p1)})
    print("v3 refit", out["refits"][-1], flush=True)
json.dump(out, open(HERE / os.environ.get("OUT", "refit_v3.json"), "w"), indent=1)
