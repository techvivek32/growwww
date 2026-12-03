"""Coverage of v3: eligible member-sessions under v3's daily panel (with the delisted stocks) against v3's rows. Read-only;
the same in-process patches as build_v3.py (its quality step and loader patches), without building anything."""
import json
from mnha_research import config
P1 = config.DATA / "phase1"
src = (P1 / "build_v3.py").read_text().split("t0 = time.time()")[0]
src = src.replace('lab.LAB = P1 / "lab_v3"; lab.LAB.mkdir(parents=True, exist_ok=True)', "")
src = src.replace('json.dump(report, open(P1 / "quality_v3.json", "w"), indent=1)', "")
g = {"__name__": "gap_v3"}; exec(compile(src, "build_v3_patches", "exec"), g)
import numpy as np, pandas as pd
from mnha_research import daytrade as dtm, lab
d = dtm.load(); des = dtm.design(d); p = d["p"]
win = (p.days >= lab.START_DAY) & (p.days < lab.SEAL_DAY); elig = des["elig"] & win[:, None]
v3 = pd.read_parquet(P1 / "lab_v3/panel.parquet", columns=["day", "symbol"]); have = set(zip(v3.day.tolist(), v3.symbol.tolist()))
miss = {}
for j, s in enumerate(p.symbols):
    t = np.nonzero(elig[:, j])[0]
    m = [int(p.days[i]) for i in t if (int(p.days[i]), s) not in have]
    if m:
        miss[s] = len(m)
tot = int(elig.sum()); mtot = sum(miss.values())
common = {}  # days missing for most stocks = market-wide special / no-data sessions
for j, s in enumerate(p.symbols):
    for i in np.nonzero(elig[:, j])[0]:
        if (int(p.days[i]), s) not in have:
            common[int(p.days[i])] = common.get(int(p.days[i]), 0) + 1
n_el = {int(p.days[i]): int(elig[i].sum()) for i in range(len(p.days)) if win[i]}
wide = {str(pd.Timestamp(k, unit="D").date()): v for k, v in sorted(common.items()) if v >= 0.5 * n_el.get(k, 1)}
res = {"eligible_member_sessions": tot, "in_v3_panel": tot - mtot, "missing": mtot, "coverage_pct": round(100 * (tot - mtot) / tot, 2),
       "market_wide_missing_days": wide, "missing_on_market_wide_days": int(sum(wide.values())),
       "missing_otherwise_by_stock": {k: v for k, v in sorted(miss.items(), key=lambda kv: -kv[1]) if v > len(wide) + 2}}
json.dump(res, open(P1 / "gap_v3.json", "w"), indent=1)
print(json.dumps(res, indent=1))
