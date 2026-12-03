# Control (added after compare.py, before the report): the old panel with ONLY the stage-1 score (s1_raw, and its day rank s1)
# taken from the v2 build. Same stocks, same days, same models (fitted on the old panel). Measures how much of the
# "identical models" change is the newer copy of the stage-1 file rather than the added stocks.
import dataclasses, json
from pathlib import Path
import numpy as np, pandas as pd
HERE = Path(__file__).resolve().parent
src = (HERE / "compare.py").read_text()
head, tail = src.split("orig_bs = prep.book_scores", 1)
g = {"__file__": str(HERE / "compare.py"), "__name__": "cmp"}
exec(compile(head, "compare_head", "exec"), g)
prep, lab, S = g["prep"], g["lab"], g["S"]
L_old, inp_old = g["L_old"], g["inp_old"]
mid = "A_old = S.arrays(L_old, inp_old)" + tail.split("A_old = S.arrays(L_old, inp_old)", 1)[1].split("res = {}", 1)[0]
exec(compile(mid, "compare_mid", "exec"), g)
run, summ = g["run"], g["summ"]

v2 = pd.read_parquet(Path.home() / ".mnha-lab/lab/data/lab_v2/panel.parquet", columns=["day", "symbol", "s1_raw"])
df = L_old.df.copy()
new = df[["day", "symbol"]].merge(v2, on=["day", "symbol"], how="left")["s1_raw"].to_numpy()
assert np.isfinite(new).sum() == np.isfinite(df.s1_raw.to_numpy()).sum()
df["s1_raw"] = new
df["s1"] = df.groupby("day")["s1_raw"].rank(pct=True)
L_v = dataclasses.replace(L_old, df=df)
g["REPRO"].clear()
prep.CACHE = HERE / "cache_vintage"; prep.book_scores = lambda L: g["identical_scores"](L)
inp_v = prep.load(L_v)
p_old, k_old, _ = run(L_old, inp_old)
p_v, k_v, _ = run(L_v, inp_v)
days = sorted(set(p_old.index) & set(p_v.index))
ch = [d for d in days if k_old.get(d) != k_v.get(d)]
res = {"old": summ(p_old), "old_panel_with_v2_stage1": summ(p_v), "pick_changed_days": len(ch), "of_days": len(days),
       "diff_rs": int(p_v.sum() - p_old.sum()), "prediction_identity": dict(g["REPRO"])}
json.dump(res, open(HERE / "vintage.json", "w"), indent=1, default=str)
print(json.dumps(res, default=str))
