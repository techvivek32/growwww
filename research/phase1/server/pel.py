import json
import numpy as np, pandas as pd
from mnha_research import config
from mnha_research.series import load_frame
from mnha_research.sessions import ist_day
P1 = config.DATA / "phase1"
src = (P1 / "build_v3.py").read_text().split("t0 = time.time()")[0]
src = src.replace('lab.LAB = P1 / "lab_v3"; lab.LAB.mkdir(parents=True, exist_ok=True)', "").replace('json.dump(report, open(P1 / "quality_v3.json", "w"), indent=1)', "")
g = {"__name__": "pel"}; exec(compile(src, "patches", "exec"), g)
from mnha_research import daytrade as dtm, lab
d = dtm.load(); des = dtm.design(d); p = d["p"]; j = list(p.symbols).index("PEL")
win = (p.days >= lab.START_DAY) & (p.days < lab.SEAL_DAY)
e = des["elig"][:, j] & win
ed = p.days[e]
f5 = g["FIVE"].get("PEL"); d5 = set(ist_day(f5.time.to_numpy(dtype=np.int64)).tolist()) if f5 is not None else set()
print("PEL eligible sessions:", int(e.sum()), "from", pd.Timestamp(int(ed.min()), unit="D").date(), "to", pd.Timestamp(int(ed.max()), unit="D").date())
print("eligible sessions with 5-minute bars:", sum(int(x) in d5 for x in ed), "| 5-minute days:", len(d5), min(d5) if d5 else None)
for day in ("2022-07-05", "2025-01-10", "2025-11-06", "2021-02-24"):
    n = (pd.Timestamp(day) - pd.Timestamp("1970-01-01")).days
    x = load_frame("RELIANCE", 5); dd = ist_day(x.time.to_numpy(dtype=np.int64))
    y = load_frame("NIFTY", 5); dn = ist_day(y.time.to_numpy(dtype=np.int64))
    print(day, "RELIANCE 5m bars:", int((dd == n).sum()), "NIFTY 5m bars:", int((dn == n).sum()))
