# Phase 1 detail (from the cached inputs of compare.py; no model is refitted): where the old -> v2 differences come from.
import importlib.util, json, sys
from pathlib import Path
import numpy as np, pandas as pd
HERE = Path(__file__).resolve().parent
# reuse compare.py's helpers without re-running it: exec everything above "orig_bs = prep.book_scores"
src = (HERE / "compare.py").read_text()
head, tail = src.split("orig_bs = prep.book_scores", 1)
g = {"__file__": str(HERE / "compare.py"), "__name__": "cmp"}
exec(compile(head, "compare_head", "exec"), g)
prep, lab, S, E = g["prep"], g["lab"], g["S"], g["E"]
L_old, L_new, inp_old, added = g["L_old"], g["L_new"], g["inp_old"], g["added"]
prep.CACHE = HERE / "cache_identical"; inp_id = prep.load(L_new)
prep.CACHE = HERE / "cache_retrained"; inp_rt = prep.load(L_new)
mid = "A_old = S.arrays(L_old, inp_old)" + tail.split("A_old = S.arrays(L_old, inp_old)", 1)[1].split("res = {}", 1)[0]
exec(compile(mid, "compare_mid", "exec"), g)
run, legs, summ, D22, v, bsc = g["run"], g["legs"], g["summ"], g["D22"], g["v"], g["bsc"]

def dstr(d): return str(pd.Timestamp(int(d), unit="D").date())
out = {}
P, K, T, A = {}, {}, {}, {}
for name, L, inp in (("old", L_old, inp_old), ("v2_identical_models", L_new, inp_id), ("v2_retrained", L_new, inp_rt)):
    p, k, _ = run(L, inp); P[name], K[name] = p, k
    t = legs(L, inp); t = t[t.day >= D22].assign(added=lambda x: x.symbol.isin(added)); T[name] = t
    A[name] = S.arrays(L, inp)
for name in P:
    p, t = P[name], T[name]
    mo = p.groupby(pd.to_datetime(p.index, unit="D").to_period("M")).sum()
    r = {"months": int(len(mo)), "positive_months_pct": round(100 * float((mo > 0).mean()), 1), "worst_month_rs": int(mo.min()),
         "jan_apr_2026_rs": int(p[p.index >= (pd.Timestamp("2026-01-01") - pd.Timestamp("1970-01-01")).days].sum()),
         "worst_days": [{"day": dstr(d), "net_rs": int(x), "symbols": sorted(set(t[t.day == d].symbol))} for d, x in p.nsmallest(5).items()]}
    if name != "old":
        ta = t[t.added]
        by = ta.groupby("symbol").net.agg(["count", "sum"]).sort_values("sum", ascending=False)
        r["added_by_stock_top"] = [{"symbol": s, "legs": int(x["count"]), "net_rs": int(x["sum"])} for s, x in by.head(8).iterrows()]
        r["added_by_stock_bottom"] = [{"symbol": s, "legs": int(x["count"]), "net_rs": int(x["sum"])} for s, x in by.tail(5).iterrows()]
        r["added_stocks_traded"] = int(len(by)); r["added_stocks_net_positive"] = int((by["sum"] > 0).sum())
        r["added_net_top3_share_pct"] = round(100 * float(by["sum"].head(3).sum() / by["sum"].sum()), 1)
        yr = pd.to_datetime(t.day, unit="D").dt.year
        r["by_year_added_vs_original_rs"] = {int(y): {"added": int(t[(yr == y) & t.added].net.sum()), "original": int(t[(yr == y) & ~t.added].net.sum())} for y in sorted(set(yr))}
        # old vs this: same-pick days vs changed-pick days, and the daily difference's significance
        days = sorted(set(P["old"].index) & set(p.index))
        same = [d for d in days if K["old"].get(d) == K[name].get(d)]
        ch = [d for d in days if K["old"].get(d) != K[name].get(d)]
        diff = (p.reindex(days) - P["old"].reindex(days)).fillna(0)
        r["diff_vs_old"] = {"total_rs": int(diff.sum()), "changed_pick_days": len(ch), "changed_pick_days_rs": int(diff.loc[ch].sum()),
                            "same_pick_days": len(same), "same_pick_days_rs": int(diff.loc[same].sum()),
                            "same_pick_days_with_different_pnl": int((diff.loc[same].abs() > 1).sum()),
                            "daily_diff_t_stat": round(float(diff.mean() / (diff.std() / np.sqrt(len(diff)))), 2)}
        # block bootstrap (20-day blocks) of the total difference
        rng = np.random.default_rng(20261203); x = diff.to_numpy(); nb = len(x) // 20; bl = x[: nb * 20].reshape(nb, 20)
        bs = np.array([bl[rng.integers(0, nb, nb)].sum() for _ in range(4000)])
        r["diff_vs_old"]["bootstrap_90pct_rs"] = [int(np.percentile(bs, 5)), int(np.percentile(bs, 95))]
        r["diff_vs_old"]["bootstrap_prob_better"] = round(float((bs > 0).mean()), 3)
        # why same-pick days differ: the market measures are taken over the (larger) universe
        a0, a1 = A["old"], A[name]
        d0 = {int(d): i for i, d in enumerate(a0["days"])}; d1 = {int(d): i for i, d in enumerate(a1["days"])}
        reg = int(v[E.P_REG]); fl = int(v[E.P_FLIP])
        def st(a, i): return (bool(a["reg"][reg - 1, i]) if reg else False, bool(a["flip_on"][fl - 1, i]))
        why = {"regime_skip_changed": 0, "flip_decision_changed": 0, "flip_stock_changed": 0}
        for d in same:
            if d not in d0 or d not in d1:
                continue
            (r0, f0), (r1, f1) = st(a0, d0[d]), st(a1, d1[d])
            why["regime_skip_changed"] += int(r0 != r1); why["flip_decision_changed"] += int(f0 != f1)
            g0, g1 = a0["flip_row"][fl - 1, d0[d]], a1["flip_row"][fl - 1, d1[d]]
            s0 = L_old.df.symbol.iloc[g0] if g0 >= 0 else None; s1 = L_new.df.symbol.iloc[g1] if g1 >= 0 else None
            why["flip_stock_changed"] += int(f0 and f1 and s0 != s1)
        r["same_pick_days_why"] = why
    out[name] = r
# identical vs retrained, same panel: the retraining effect alone
days = sorted(set(P["v2_identical_models"].index) & set(P["v2_retrained"].index))
dd = (P["v2_retrained"].reindex(days) - P["v2_identical_models"].reindex(days)).fillna(0)
out["retrained_minus_identical"] = {"total_rs": int(dd.sum()), "pick_changed_days": int(sum(K["v2_identical_models"].get(d) != K["v2_retrained"].get(d) for d in days)),
                                    "daily_diff_t_stat": round(float(dd.mean() / (dd.std() / np.sqrt(len(dd)))), 2)}
json.dump(out, open(HERE / "detail.json", "w"), indent=1)
print(json.dumps(out, indent=1))
