# Why 18 of the 71 validated former F&O members never entered the research panel (2020-07-01 .. 2026-04-30). Read-only.
import json
import numpy as np, pandas as pd
from mnha_research import daytrade as dtm, lab
S18 = ["ABBOTINDIA","ABREL","ARE&M","ATGL","ATUL","BAJAJHLDNG","CYIENT","GUJENERGY","HONAUT","IIFL","IPCALAB","IRB","JSL","NUVAMA","POONAWALLA","PPLPHARMA","SJVN","WHIRLPOOL"]
d = dtm.load(); p = d["p"]
C, V, O = p.C, p.V, p.O
member = d["member"]
hist = np.cumsum(np.isfinite(C), axis=0) + d.get("hist0", 0)
lagh = np.vstack([np.full((1, C.shape[1]), np.nan), hist[:-1]])
liq = np.log(pd.DataFrame(C * V).rolling(60, min_periods=40).median().to_numpy())
liq = np.vstack([np.full((1, C.shape[1]), np.nan), liq[:-1]])
win = (p.days >= lab.START_DAY) & (p.days < lab.SEAL_DAY)
base = member & (lagh >= dtm.MIN_HISTORY) & np.isfinite(liq)
rank = pd.DataFrame(np.where(base, liq, np.nan)).rank(axis=1, ascending=False).to_numpy()
out = {}
for s in S18:
    if s not in p.symbols:
        out[s] = "not in the daily panel"; continue
    j = list(p.symbols).index(s)
    m = member[:, j] & win
    b = base[:, j] & win
    r = rank[b, j]
    out[s] = {"member_sessions_in_window": int(m.sum()), "member_sessions_with_260_history": int(b.sum()),
              "best_liquidity_rank": (int(np.nanmin(r)) if r.size and np.isfinite(r).any() else None),
              "sessions_in_top150": int((r <= dtm.LIQUID_N).sum()) if r.size else 0}
print(json.dumps(out, indent=1))
