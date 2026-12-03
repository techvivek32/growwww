"""Phase 1: the full data-quality validation of the newly downloaded 5-minute history, with the SAME checks
quality.run applies (completeness, inconsistent OHLC, zero volume, off-session bars, daily vs intraday agreement).
Read-only: writes data/phase1/quality_new.json, never the data_quality table."""
import json
import numpy as np
from mnha_research import quality
from mnha_research.series import load_frame
from mnha_research.sessions import ist_day
rows = json.load(open("/opt/mnha-research/data/phase1/why_missing.json"))
todo = [r["symbol"] for r in rows if r["kind"] == "EQX" and r["five_min"] is None]
out = []
for s in todo:
    daily = load_frame(s, 1440)
    br = quality.breaks_from_daily(daily)
    r = quality.check(s, 5, br)
    f5 = load_frame(s, 5)
    st = quality.reconcile(f5, daily)[2] if f5 is not None and len(f5) else {"steps": 0, "disagree": 0.0}
    disagree_fail = st["steps"] > quality.MAX_STEPS or st["disagree"] > quality.MAX_DISAGREE
    usable = bool(r["usable"]) and not disagree_fail
    reason = "; ".join(x for x in (r["reason"], f"daily and intraday disagree ({st['steps']} ratio steps, {st['disagree']:.0%} of days off)" if disagree_fail else None) if x) or None
    span = None
    if f5 is not None and len(f5):
        d = ist_day(f5.time.to_numpy(dtype=np.int64))
        span = [int(d.min()), int(d.max())]
    out.append({"symbol": s, "rows": r["rows"], "sessions": r["sessions"], "completeness": round(r["completeness"] or 0, 4), "bad_ohlc": r["bad_ohlc"],
                "zero_volume": r["zero_volume"], "off_session": r["off_session"], "ratio_steps": st["steps"], "disagree_pct": round(st["disagree"] * 100, 1),
                "five_min_days": span, "usable": usable, "reason": reason})
json.dump(out, open("/opt/mnha-research/data/phase1/quality_new.json", "w"), indent=1)
bad = [x for x in out if not x["usable"]]
print(f"{len(out)} checked, {len(out) - len(bad)} usable, {len(bad)} not:", [(x["symbol"], x["reason"]) for x in bad])
print("completeness min / median:", min(x["completeness"] for x in out), float(np.median([x["completeness"] for x in out])))
