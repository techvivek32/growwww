import importlib.util, json, sys
from pathlib import Path
import numpy as np, pandas as pd
from mnha_research import lab
sys.path.insert(0, str(Path.home() / ".mnha-lab/lab/exp/search"))
import search as S, prep, engine as E
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("feat_strategy", prep.EXP / "features" / "strategy.py"); F = importlib.util.module_from_spec(spec); spec.loader.exec_module(F)
added = {x["symbol"] for x in json.load(open(HERE / "quality_new.json")) if x["usable"]}

L_old = lab.load()
LAB0 = lab.LAB; lab.LAB = Path.home() / ".mnha-lab/lab/data/lab_v2"; L_new = lab.load(); lab.LAB = LAB0
inp_old = prep.load(L_old)

def feats(L):
    Xb = lab.matrix(L, lab.F_STAGE2); Xe = lab.matrix(L, lab.F_STAGE2 + lab.F_EXTRA)
    fb = F.first_bar_features(L)
    return {"base": Xb, "ext": Xe, "fbv": np.column_stack([Xb, fb[F.B_VOL].to_numpy(dtype=np.float32)])}

REPRO = {}

def identical_scores(L):
    Xo, Xn = feats(L_old), feats(L)
    # the original universe inside v2: the same (day, symbol) rows
    ko = pd.MultiIndex.from_arrays([L_old.df.day, L_old.df.symbol]); kn = pd.MultiIndex.from_arrays([L.df.day, L.df.symbol])
    common = ko.intersection(kn)
    io, inn = ko.get_indexer(common), kn.get_indexer(common)
    REPRO["common_rows"] = int(len(common)); REPRO["old_rows"] = int(len(ko)); REPRO["v2_rows"] = int(len(kn))
    cols = {"base": lab.F_STAGE2, "ext": lab.F_STAGE2 + lab.F_EXTRA, "fbv": lab.F_STAGE2 + F.B_VOL}
    for k in ("base", "ext", "fbv"):
        a, b = Xo[k][io].astype(float), Xn[k][inn].astype(float)
        same = (np.isclose(a, b, rtol=0, atol=1e-6) | (np.isnan(a) & np.isnan(b)))
        REPRO[f"{k}_rows_with_identical_features_pct"] = round(100 * float(same.all(axis=1).mean()), 2)
        REPRO[f"{k}_feature_columns_that_differ"] = [c for c, ok in zip(cols[k], same.all(axis=0)) if not ok]
    y = lab.demean(L_old, lab.ret(L_old, 0, lab.NB - 1))
    out, check = {}, {}
    for k in ("base", "ext", "fbv"):
        pn, po = np.full(len(L.df), np.nan), np.full(len(L_old.df), np.nan)
        for Y in sorted(set(L.year[L.year >= lab.FIRST_TEST_YEAR])):
            tr = (L_old.year < Y) & np.isfinite(y)
            if tr.sum() < 1000:
                continue
            m = prep._model(); m.fit(Xo[k][tr], y[tr])
            pn[L.year == Y] = m.predict(Xn[k][L.year == Y]); po[L_old.year == Y] = m.predict(Xo[k][L_old.year == Y])
        out[k] = pn
        pa, pb = po[io], pn[inn]
        okc = np.isfinite(pa) & np.isfinite(pb)
        REPRO[f"{k}_original_rows_identical_prediction_pct"] = round(100 * float(np.isclose(pa[okc], pb[okc], rtol=0, atol=1e-9).mean()), 2) if okc.any() else None
        a, b = po, np.asarray(inp_old[f"book_{k}"], float)
        ok = np.isfinite(a) & np.isfinite(b)
        check[k] = float(np.max(np.abs(a[ok] - b[ok]))) if ok.any() else None
    day = L.df.day.to_numpy()
    out["avg"] = np.nanmean(np.stack([prep._z(out["base"], day), prep._z(out["ext"], day)]), axis=0)
    out["ens3"] = np.nanmean(np.stack([prep._z(out["base"], day), prep._z(out["ext"], day), prep._z(out["fbv"], day)]), axis=0)
    for k in ("avg", "ens3"):
        out[k][~np.isfinite(out["base"])] = np.nan
    REPRO["refit_vs_cached_old_scores_max_abs_diff"] = check
    print("identical-model sanity (max |old cached − refit| on the old panel):", check, flush=True)
    return out

def windows(L):
    yrs = sorted(set(L.year))
    out = []
    for Y in sorted(set(L.year[L.year >= lab.FIRST_TEST_YEAR])):
        tr, te = L.year < Y, L.year == Y
        td, sd = L.df.day[tr], L.df.day[te]
        out.append({"test_year": int(Y), "train": [str(pd.Timestamp(int(td.min()), unit="D").date()), str(pd.Timestamp(int(td.max()), unit="D").date())],
                    "train_rows": int(tr.sum()), "test": [str(pd.Timestamp(int(sd.min()), unit="D").date()), str(pd.Timestamp(int(sd.max()), unit="D").date())],
                    "test_rows": int(te.sum())})
    return out

orig_bs = prep.book_scores
prep.CACHE = HERE / "cache_identical"; prep.book_scores = lambda L: identical_scores(L)
inp_id = prep.load(L_new)
prep.CACHE = HERE / "cache_retrained"; prep.book_scores = orig_bs
inp_rt = prep.load(L_new)

A_old = S.arrays(L_old, inp_old)
V = np.load(Path.home() / ".mnha-lab/lab/exp/search/variants_100004.npy"); dev = np.load(Path.home() / ".mnha-lab/lab/exp/search/agg_dev_100004.npy")
noA = np.nonzero(V[:, 0] == 0)[0]
v = V[noA[S.select(dev[noA], A_old["year_list"], "lcb", 1)[2026][0]]].copy(); v[E.P_ON] = 0
bsc = int(v[E.P_BSC])
D22 = (pd.Timestamp("2022-01-01") - pd.Timestamp("1970-01-01")).days

def run(L, inp):
    A = S.arrays(L, inp)
    p = S.daily(A, v).fillna(0)
    picks = {int(A["days"][d]): (L.df.symbol.iloc[A["book_idx"][bsc, d, 0]] if A["book_idx"][bsc, d, 0] >= 0 else None) for d in range(len(A["days"]))}
    rows = pd.Series(L.df.day.to_numpy()).value_counts()
    return p[p.index >= D22], picks, rows

def summ(p):
    mo = p.groupby(pd.to_datetime(p.index, unit="D").to_period("M")).sum(); yr = p.groupby(pd.to_datetime(p.index, unit="D").year).sum()
    eq = 500000 + p.cumsum(); dd = float(((eq.cummax() - eq) / eq.cummax()).max())
    tr = p[p != 0]
    return {"net_rs": int(p.sum()), "per_month_pct": round(float(mo.mean()) / 5000, 2), "max_dd_pct": round(dd * 100, 1), "worst_day_rs": int(p.min()),
            "day_profit_factor": round(float(tr[tr > 0].sum() / -tr[tr < 0].sum()), 2), "winning_days_pct": round(float((tr > 0).mean()) * 100, 1),
            "trade_days": int(len(tr)), "by_year_rs": {int(k): int(x) for k, x in yr.items()}}

import math
from mnha_research.costs import trade_costs
FB, XB, MSTOP_ = int(E.FLIP_BARS[int(v[E.P_FLIP]) - 1]), 71, float(E.MSTOPS[v[E.P_MSTOP]])
REG_ = int(v[E.P_REG])

def legs(L, inp):
    A = S.arrays(L, inp); O_, H_, Lw, C_ = A["O"], A["H"], A["Lw"], A["C"]; sym = L.df.symbol.to_numpy(); fl = int(v[E.P_FLIP])
    def sl(px, d): return max(3e-4, 0.5 * float(lab.tick_size(np.array([px]), np.array([d]))[0]) / px)
    out = []
    for d in range(len(A["days"])):
        dd = int(A["days"][d])
        if dd < D22 or (REG_ == 1 and A["reg"][0, d]) or (REG_ == 2 and A["reg"][1, d]):
            continue
        r = A["book_idx"][bsc, d, 0]
        if r < 0:
            continue
        do = bool(A["flip_on"][fl - 1, d]); xb = FB if do else XB
        s0 = sl(C_[r, 0], dd); e = C_[r, 0] * (1 - s0); q = math.floor(500000 / e); x = C_[r, xb] * (1 + s0)
        for i in range(1, xb + 1):
            if i < xb and A["mkt"][d, i] >= MSTOP_:
                x = C_[r, i] * (1 + s0); break
        out.append((dd, "short", sym[r], (e - x) * q - float(trade_costs(np.array([q * e]), np.array([q * x]), np.array([-1]), np.array([dd]), True)[0])))
        g = A["flip_row"][fl - 1, d]
        if do and g >= 0:
            s2 = sl(C_[g, FB], dd); e2 = C_[g, FB] * (1 + s2); q2 = math.floor(500000 / e2); x2 = C_[g, XB] * (1 - sl(C_[g, XB], dd))
            out.append((dd, "flip_long", sym[g], (x2 - e2) * q2 - float(trade_costs(np.array([q2 * e2]), np.array([q2 * x2]), np.array([1]), np.array([dd]), True)[0])))
    return pd.DataFrame(out, columns=["day", "leg", "symbol", "net"])

def split(T, engine_total):
    T = T.assign(group=np.where(T.symbol.isin(added), "added stocks", "original stocks"))
    g = T.groupby("group").net.agg(["count", "sum"])
    return {"replica_total_rs": int(T.net.sum()), "engine_total_rs": int(engine_total),
            "by_group": {k: {"legs": int(r["count"]), "net_rs": int(r["sum"])} for k, r in g.iterrows()},
            "by_group_and_leg": {f"{a} / {b}": {"legs": int(r["count"]), "net_rs": int(r["sum"])} for (a, b), r in T.groupby(["group", "leg"]).net.agg(["count", "sum"]).iterrows()}}

res = {}
p_old, k_old, r_old = run(L_old, inp_old)
res["old"] = summ(p_old)
for name, L, inp in (("v2_identical_models", L_new, inp_id), ("v2_retrained", L_new, inp_rt)):
    p, k, r = run(L, inp)
    days = sorted(set(p_old.index) & set(p.index))
    changed = [d for d in days if k_old.get(d) != k.get(d)]
    to_new = [d for d in changed if k.get(d) in added]
    res[name] = {**summ(p), "pick_changed_days": len(changed), "of_days": len(days), "new_pick_is_added_stock_days": len(to_new),
                 "changed_days_old_net_rs": int(p_old.loc[changed].sum()), "changed_days_new_net_rs": int(p.loc[changed].sum()),
                 "added_stock_days_net_rs": int(p.loc[to_new].sum()), "rows_per_day_median": float(r[r.index >= D22].median())}
res["old"]["rows_per_day_median"] = float(r_old[r_old.index >= D22].median())
res["old"]["contribution"] = split(legs(L_old, inp_old), p_old.sum())
res["v2_identical_models"]["contribution"] = split(legs(L_new, inp_id), res["v2_identical_models"]["net_rs"])
res["v2_retrained"]["contribution"] = split(legs(L_new, inp_rt), res["v2_retrained"]["net_rs"])
res["reproduction_original_universe"] = REPRO
res["retrained_walk_forward_windows"] = windows(L_new)
res["note"] = ("Book A's parameter vector was chosen on the OLD panel (2022-2025) and is held fixed. Every score is walk-forward "
               "(a year is predicted by models fitted on earlier years only). Sealed months (2026-05 on) are not opened.")
res["panel_sizes"] = {"old_rows": int(len(L_old.df)), "v2_rows": int(len(L_new.df)), "old_symbols": int(L_old.df.symbol.nunique()), "v2_symbols": int(L_new.df.symbol.nunique()),
                      "added_symbols_in_v2": int(len(set(L_new.df.symbol) - set(L_old.df.symbol))), "dropped_symbols_in_v2": sorted(set(L_old.df.symbol) - set(L_new.df.symbol))}
json.dump(res, open(HERE / "result.json", "w"), indent=1, default=str)
for k_, x in res.items():
    print(k_, json.dumps(x))
