# Phase 1b: bring research/phase1/universe_register.csv up to date from the QC files and the v2 / v3 panels.
# Inputs (copied next to this file): quality_new.json (71), quality_v3.json (renamed + delisted), why18.json, gap.json (v2).
import csv, json, datetime as dt
from pathlib import Path
import pandas as pd
H = Path(__file__).resolve().parent; REG = Path("/Users/krupalivekariya/office/growwww/research/phase1/universe_register.csv")
LAB = Path.home() / ".mnha-lab/lab/data"; SEAL = (dt.date(2026, 5, 1) - dt.date(1970, 1, 1)).days
D = lambda n: (dt.date(1970, 1, 1) + dt.timedelta(int(n))).isoformat()
def panel_syms(name):
    p = pd.read_parquet(LAB / name / "panel.parquet", columns=["day", "symbol"]); p = p[p.day < SEAL]
    return p.groupby("symbol").day.agg(["min", "max", "count"])
old, v2, v3 = panel_syms("lab"), panel_syms("lab_v2"), panel_syms("lab_v3")
q71 = {x["symbol"]: x for x in json.load(open(H / "quality_new.json"))}
q3 = json.load(open(H / "quality_v3.json")); qren = {x["symbol"]: x for x in q3["renamed"]}; qdel = {x["symbol"]: x for x in q3["delisted"]}
why18 = json.load(open(H / "why18.json"))
rows = list(csv.DictReader(open(REG)))
fields = list(rows[0].keys())
for extra in ("in_panel_v2", "in_panel_v3"):
    if extra not in fields:
        fields.append(extra)
def span(s, t):
    return "%s..%s (%d sessions)" % (D(t.loc[s, "min"]), D(t.loc[s, "max"]), t.loc[s, "count"]) if s in t.index else ""
for r in rows:
    s = r["symbol"]
    r["in_panel_v2"], r["in_panel_v3"] = span(s, v2), span(s, v3)
    if s in q71:
        x = q71[s]; r["five_min_data"] = "%s..%s" % (D(x["five_min_days"][0]), D(x["five_min_days"][1]))
        if s in qren and qren[s]["usable"] and s in v3.index and s not in v2.index:
            r["status"] = "added (Phase 1b, pre-rename history)"
            r["reason"] = ("former F&O member; 5-minute history under %s exists only from %s, after its membership; the old ticker's bars (%s) "
                           "were joined in v3 and the joined series passed the quality check (%d ratio steps, %.1f%% days off)") % (
                s, D(x["five_min_days"][0]), "+".join(qren[s]["old_tickers"]), qren[s]["ratio_steps"], qren[s]["disagree_pct"])
        elif s in v2.index:
            r["status"] = "added (Phase 1)"
        elif s in why18 and isinstance(why18[s], dict) and why18[s]["sessions_in_top150"] == 0:
            r["status"] = "liquidity rule"
            r["reason"] = ("former F&O member; 5-minute history downloaded 3 Dec 2026 and passed the quality check; never among the 150 most liquid "
                           "F&O members on a day it was a member (best rank %s over %d member sessions)") % (why18[s]["best_liquidity_rank"], why18[s]["member_sessions_with_260_history"])
    if s in qren and s not in q71:
        x = qren[s]
        note = "pre-rename 5-minute history (%s) joined in v3: %s" % ("+".join(x["old_tickers"]), "passed the quality check" if x["usable"] else "FAILED the quality check: " + str(x["reason"]))
        if s == "ICICILIFE" and x["usable"] and s in v3.index:
            r["status"] = "added (Phase 1b, pre-rename history)"
            r["reason"] = ("renamed from ICICIPRULI; 5-minute history under the new ticker only from 2026-10-23; the old ticker's bars were joined in v3 "
                           "and passed the quality check. (The earlier 'liquidity rule' entry was wrong: it was eligible on %d sessions.)") % 1098
        else:
            r["reason"] = r["reason"] + "; " + note
        p = [a for a in (x.get("pieces") or []) if a]
        if p:
            r["five_min_data"] = "%s..%s (joined)" % (p[0][0], p[-1][1])
    if s in qdel:
        x = qdel[s]
        if x["usable"] and s in v3.index:
            r["status"] = "added (Phase 1b, delisted)"
            r["reason"] = r["reason"] + "; Groww still serves its history under its own ticker: daily %s..%s, 5-minute %s..%s, passed the quality check; in v3 as a stock of its own" % (
                *(x["daily"] or ["", ""]), *(x["five_min"] or ["", ""]))
            r["daily_data"] = "%s..%s" % tuple(x["daily"]); r["five_min_data"] = "%s..%s" % tuple(x["five_min"])
        elif x["usable"]:
            r["status"] = "liquidity rule"
            r["reason"] = r["reason"] + "; history downloaded from Groww and passed the quality check, but never eligible (top-150 liquidity, 260 sessions) while a member"
            r["daily_data"] = "%s..%s" % tuple(x["daily"]); r["five_min_data"] = "%s..%s" % tuple(x["five_min"])
        else:
            r["reason"] = r["reason"] + "; probed 3 Dec 2026: " + (str(x["reason"]) or "no usable history on Groww")
with open(REG, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
import collections
print(collections.Counter(r["status"] for r in rows))
