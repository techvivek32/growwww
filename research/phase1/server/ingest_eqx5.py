"""Phase 1: download the 5-minute history (2020-07 → today) of the former F&O stocks that only had daily data, so the
lab rebuild can include every point-in-time F&O constituent that still has data. Read-only market data; resumable
(ingest_bt continues from what is stored); pauses in market hours."""
import json, time
from mnha_research import ingest
from mnha_research.groww import Groww
rows = json.load(open("/opt/mnha-research/data/phase1/why_missing.json"))
todo = [r["symbol"] for r in rows if r["kind"] == "EQX" and r["five_min"] is None]
g = Groww()
log = open("/opt/mnha-research/data/phase1/ingest_eqx5.log", "a")
for i, s in enumerate(todo, 1):
    t0 = time.time()
    try:
        n = ingest.ingest_bt(g, s, 5, respect_hours=True)
        log.write(f"{time.strftime('%H:%M:%S')} {i}/{len(todo)} {s}: {n} bars in {time.time() - t0:.0f}s\n")
    except Exception as e:  # noqa: BLE001
        log.write(f"{time.strftime('%H:%M:%S')} {i}/{len(todo)} {s}: FAILED {e}\n")
    log.flush()
log.write("done\n")
