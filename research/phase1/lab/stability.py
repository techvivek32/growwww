# NOTES Addendum B item 2: how much does Book A's 09:20 pick move with the model fit itself?
import json, os
import numpy as np, pandas as pd
from mnha_research import lab
from p1common import S, E, prep, D22, HERE, load, inputs, book_a, summ
from importlib import util
spec = util.spec_from_file_location("feat_strategy", prep.EXP / "features" / "strategy.py"); F = util.module_from_spec(spec); spec.loader.exec_module(F)
v = book_a(); bsc = int(v[E.P_BSC]); out = {"score": prep.BOOK_SCORES[bsc]}
def picks(L, inp):
    A = S.arrays(L, inp); p = S.daily(A, v).fillna(0)
    pk = {int(A["days"][d]): int(A["book_idx"][bsc, d, 0]) for d in range(len(A["days"]))}
    return A, p[p.index >= D22], pk
# (a) pure fit noise on the old panel: drop 2% of training sessions at random, refit the three models walk-forward
L = load("old"); inp = inputs("old"); A0, p0, k0 = picks(L, inp)
y = lab.demean(L, lab.ret(L, 0, lab.NB - 1)); day = L.df.day.to_numpy(); ud = np.unique(day)
Xb = lab.matrix(L, lab.F_STAGE2); Xe = lab.matrix(L, lab.F_STAGE2 + lab.F_EXTRA)
fb = F.first_bar_features(L); Xf = np.column_stack([Xb, fb[F.B_VOL].to_numpy(dtype=np.float32)])
out["refit_noise_old_panel"] = []
import os
SEEDS = [int(x) for x in os.environ.get("SEEDS", "1,2,3").split(",") if x.strip().isdigit()]
for seed in SEEDS:
    drop = np.random.default_rng(seed).choice(ud, size=int(float(os.environ.get('DROP_FRAC', '0.02')) * len(ud)), replace=False)
    yp = y.copy(); yp[np.isin(day, drop)] = np.nan
    sc = {k: lab.walk_forward(L, X, yp, prep._model) for k, X in (("base", Xb), ("ext", Xe), ("fbv", Xf))}
    sc["avg"] = np.nanmean(np.stack([prep._z(sc["base"], day), prep._z(sc["ext"], day)]), axis=0)
    sc["ens3"] = np.nanmean(np.stack([prep._z(sc[k], day) for k in ("base", "ext", "fbv")]), axis=0)
    for k in ("avg", "ens3"):
        sc[k][~np.isfinite(sc["base"])] = np.nan
    ip = dict(inp); ip.update({f"book_{k}": x for k, x in sc.items()})
    _A, p1, k1 = picks(L, ip)
    days = [d for d in k0 if d >= D22]
    ch = sum(k0[d] != k1.get(d) for d in days)
    out["refit_noise_old_panel"].append({"seed": seed, "sessions_dropped": int(len(drop)), "pick_changed_days": int(ch), "of_days": len(days),
                                         "net_rs": int(p1.sum()), "net_change_rs": int(p1.sum() - p0.sum()), "max_dd_pct": summ(p1)["max_dd_pct"]})
    print("refit noise", out["refit_noise_old_panel"][-1], flush=True)
# (b) identical vs retrained scores on the same panel
def agree(panel):
    L = load(panel); a, b = S.arrays(L, inputs(panel, "identical")), S.arrays(L, inputs(panel, "retrained"))
    za, zb = a["book_z"][bsc], b["book_z"][bsc]; day = L.df.day.to_numpy()
    rho, in3_ab, in3_ba, gap_a, gap_b, same = [], 0, 0, [], [], 0
    nd = 0
    for d in range(len(a["days"])):
        if a["days"][d] < D22:
            continue
        ia, ib = a["book_idx"][bsc, d], b["book_idx"][bsc, d]
        if ia[0] < 0 or ib[0] < 0:
            continue
        nd += 1; same += int(ia[0] == ib[0]); in3_ab += int(ia[0] in set(ib[:3])); in3_ba += int(ib[0] in set(ia[:3]))
        rows = np.nonzero(day == a["days"][d])[0]; x, y_ = za[rows], zb[rows]; ok = np.isfinite(x) & np.isfinite(y_)
        if ok.sum() > 5:
            rho.append(pd.Series(x[ok]).rank().corr(pd.Series(y_[ok]).rank()))
        for z, idx, g in ((za, ia, gap_a), (zb, ib, gap_b)):
            if idx[1] >= 0:
                g.append(float(z[idx[1]] - z[idx[0]]) / float(np.nanstd(z[rows])))
    q = lambda g: {"median": round(float(np.median(g)), 3), "share_below_0.1_sd": round(float(np.mean(np.array(g) < 0.1)), 3)}
    return {"days": nd, "same_pick_pct": round(100 * same / nd, 1), "identical_pick_in_retrained_bottom3_pct": round(100 * in3_ab / nd, 1),
            "retrained_pick_in_identical_bottom3_pct": round(100 * in3_ba / nd, 1), "daily_rank_corr_median": round(float(np.median(rho)), 3),
            "daily_rank_corr_p10": round(float(np.quantile(rho, 0.1)), 3), "gap_lowest_to_second_sd_identical": q(gap_a), "gap_lowest_to_second_sd_retrained": q(gap_b)}
for panel in ([] if os.environ.get("SKIP_B") else ["v2", "v3"]):
    try:
        out[f"identical_vs_retrained_{panel}"] = agree(panel); print(panel, out[f"identical_vs_retrained_{panel}"], flush=True)
    except AssertionError as e:
        out[f"identical_vs_retrained_{panel}"] = str(e)
json.dump(out, open(HERE / os.environ.get("OUT", "stability.json"), "w"), indent=1, default=str)
