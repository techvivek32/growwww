# Phase 1 completeness check (read-only): every member-session that the daily rules make ELIGIBLE (F&O member, 260-session
# history, top-150 liquidity) in the research window 2020-07-01 .. 2026-04-30, against the rows of the v2 panel.
import json
from pathlib import Path
import numpy as np, pandas as pd
from mnha_research import config, daytrade as dtm, lab
from mnha_research.series import load_frame
from mnha_research.sessions import ist_day
d = dtm.load(); des = dtm.design(d); p = d["p"]
win = (p.days >= lab.START_DAY) & (p.days < lab.SEAL_DAY)
elig = des["elig"] & win[:, None]
v2 = pd.read_parquet(config.DATA / "phase1/lab_v2/panel.parquet", columns=["day", "symbol"])
have = set(zip(v2.day.to_numpy().tolist(), v2.symbol.tolist()))
tot = int(elig.sum()); miss = {}
for j, s in enumerate(p.symbols):
    t = np.nonzero(elig[:, j])[0]
    if not len(t):
        continue
    m = [int(p.days[i]) for i in t if (int(p.days[i]), s) not in have]
    if not m:
        continue
    try:
        f = load_frame(s, 5); d5 = set(np.unique(ist_day(f["time"].to_numpy(dtype=np.int64))).tolist()) if len(f) else set()
        first5 = min(d5) if d5 else None
    except Exception:  # noqa: BLE001
        d5, first5 = set(), None
    no5 = sum(1 for x in m if x not in d5)
    miss[s] = {"eligible": int(len(t)), "missing": len(m), "missing_no_5min_that_day": no5,
               "first_5min_day": (str(pd.Timestamp(first5, unit="D").date()) if first5 else None),
               "missing_from": str(pd.Timestamp(min(m), unit="D").date()), "missing_to": str(pd.Timestamp(max(m), unit="D").date())}
big = {k: v for k, v in sorted(miss.items(), key=lambda kv: -kv[1]["missing"]) if v["missing"] >= 5}
res = {"eligible_member_sessions": tot, "in_v2_panel": tot - sum(v["missing"] for v in miss.values()),
       "missing": sum(v["missing"] for v in miss.values()), "missing_with_no_5min_that_day": sum(v["missing_no_5min_that_day"] for v in miss.values()),
       "symbols_with_missing": len(miss), "symbols_missing_5plus": big,
       "small_gaps": {k: v["missing"] for k, v in miss.items() if v["missing"] < 5}}
json.dump(res, open(config.DATA / "phase1/gap.json", "w"), indent=1)
print(json.dumps(res, indent=1))
