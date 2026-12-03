"""Phase 1: the point-in-time research panel v2 — the lab.build() of 5 Nov with every F&O member that has usable data,
the 71 former members' 5-minute history included. ISOLATED: the panel goes to data/phase1/lab_v2 and the stage-1 score
to data/phase1/pred (seeded with a copy of the stored score), so neither the live data nor the old panel is touched.
Stocks that fail quality_new.json are left out, as the same rule leaves out ADANIENT and INOXWIND, and listed."""
import json, shutil, time
from pathlib import Path
from mnha_research import config, lab, quality
from mnha_research import daytrade as dtm
P1 = config.DATA / "phase1"
lab.LAB = P1 / "lab_v2"
lab.LAB.mkdir(parents=True, exist_ok=True)
PRED = P1 / "pred"
PRED.mkdir(parents=True, exist_ok=True)
for name in ("daytrade_pred_final.npy", "daytrade_pred_final.meta.json"):
    if (config.DATA / name).exists() and not (PRED / name).exists():
        shutil.copy2(config.DATA / name, PRED / name)
dtm._pred_paths = lambda final: (PRED / f"daytrade_pred_{'final' if final else 'dev'}.npy", PRED / f"daytrade_pred_{'final' if final else 'dev'}.meta.json")
exclude = {x["symbol"] for x in json.load(open(P1 / "quality_new.json")) if not x["usable"]}
orig = quality.usable
quality.usable = lambda v, i: [s for s in orig(v, i) if s not in exclude]
t0 = time.time()
out = lab.build()
print("built in %.0fs" % (time.time() - t0), "excluded by quality_new:", sorted(exclude))
print({k: (v if not hasattr(v, "__len__") or isinstance(v, str) else len(v)) for k, v in (out or {}).items()} if isinstance(out, dict) else out)
