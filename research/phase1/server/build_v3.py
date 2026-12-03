"""Phase 1b: point-in-time research panel v3 = v2
  + the pre-rename 5-minute history of 17 renamed F&O members (old-ticker bars from data/phase1/rename5 before the new
    ticker's first 5-minute day, then the new ticker's bars), and
  + the merged / delisted F&O members that Groww still serves under their own tickers (data/phase1/delisted: daily
    from 2003 and 5-minute from 2020-07), as stocks of their own; F&O membership is the NSE monthly list as before.
Every joined or new series passes the same checks as every other series (quality.check, and quality.reconcile of the
5-minute bars against the adjusted daily bars), or it stays out and is listed.
ISOLATED like v2: panel -> data/phase1/lab_v3, stage-1 score -> data/phase1/pred_v3 (seeded from the v2 copy; a new
symbol set recomputes it whole), and every loader patch lives only in this process. The live candle store, the
instruments and data_quality tables and every live file are untouched."""
import json, shutil, time
import numpy as np, pandas as pd
from mnha_research import alpha, config, ingest, lab, quality, series
from mnha_research import daytrade as dtm
from mnha_research.sessions import ist_day
P1 = config.DATA / "phase1"; R5 = P1 / "rename5"; DL = P1 / "delisted"
PAIRS = {"TMPV": ["TATAMOTORS"], "LTM": ["LTI", "LTIM"], "ICICILIFE": ["ICICIPRULI"], "UNITDSPR": ["MCDOWELL-N"], "LTF": ["L&TFH"],
         "SAMMAANCAP": ["IBULHSGFIN"], "GMRAIRPORT": ["GMRINFRA"], "GUJENERGY": ["GUJGASLTD"], "PVRINOX": ["PVR"], "MOTHERSON": ["MOTHERSUMI"],
         "ZYDUSLIFE": ["CADILAHC"], "ARE&M": ["AMARAJABAT"], "SHRIRAMFIN": ["SRTRANSFIN"], "INDUSTOWER": ["INFRATEL"], "ETERNAL": ["ZOMATO"],
         "ABREL": ["CENTURYTEX"], "COFORGE": ["NIITTECH"]}
DELISTED = ["HDFC", "MINDTREE", "IDFC", "EQUITAS", "UJJIVAN", "PEL", "GSPL"]
orig_load = series.load_frame
def _days(df): return ist_day(df["time"].to_numpy(dtype=np.int64))
def _span(df): return [str(pd.Timestamp(int(_days(df).min()), unit="D").date()), str(pd.Timestamp(int(_days(df).max()), unit="D").date())] if df is not None and len(df) else None

def stitched(sym):
    new = orig_load(sym, 5)
    pieces = [pd.read_parquet(R5 / f"{o}.parquet") for o in PAIRS[sym] if (R5 / f"{o}.parquet").exists()] + ([new] if new is not None else [])
    pieces = [p for p in pieces if p is not None and len(p)]
    out = []
    for i, p in enumerate(pieces):
        if i + 1 < len(pieces):
            p = p[_days(p) < int(_days(pieces[i + 1]).min())]
        out.append(p)
    return pd.concat(out, ignore_index=True).sort_values("time").drop_duplicates("time").reset_index(drop=True), [_span(p) for p in out]

def staged(sym, i):
    f = DL / str(i) / f"{sym}.parquet"
    return pd.read_parquet(f).sort_values("time").drop_duplicates("time").reset_index(drop=True) if f.exists() else None

def qc(sym, f5, daily, extra):
    quality.load_frame = lambda s, i: f5 if (s == sym and i == 5) else (daily if (s == sym and i == 1440) else orig_load(s, i))
    try:
        r = quality.check(sym, 5, quality.breaks_from_daily(daily)) if f5 is not None and daily is not None else {"usable": False, "reason": "no data", "rows": 0, "sessions": 0, "completeness": None, "bad_ohlc": 0, "zero_volume": 0, "off_session": 0}
        rd = quality.check(sym, 1440, []) if daily is not None else {"usable": False, "reason": "no daily data"}
        st = quality.reconcile(f5, daily)[2] if f5 is not None and daily is not None else {"steps": 0, "disagree": 0.0}
    finally:
        quality.load_frame = orig_load
    fail = st["steps"] > quality.MAX_STEPS or st["disagree"] > quality.MAX_DISAGREE
    reasons = [x for x in (r["reason"], None if rd["usable"] else "daily: " + str(rd["reason"]), f"daily and intraday disagree ({st['steps']} steps, {st['disagree']:.0%} days off)" if fail else None) if x]
    return {"symbol": sym, **extra, "rows": r["rows"], "sessions": r["sessions"], "completeness": round(r["completeness"] or 0, 4), "bad_ohlc": r["bad_ohlc"],
            "zero_volume": r["zero_volume"], "off_session": r["off_session"], "ratio_steps": st["steps"], "disagree_pct": round(st["disagree"] * 100, 1),
            "usable": bool(r["usable"]) and bool(rd["usable"]) and not fail, "reason": "; ".join(reasons) or None}

# 1) quality of the joined (renamed) and the new (delisted) series
FIVE, DAILY, report = {}, {}, {"renamed": [], "delisted": []}
for sym in PAIRS:
    f, pieces = stitched(sym)
    x = qc(sym, f, orig_load(sym, 1440), {"old_tickers": PAIRS[sym], "pieces": pieces})
    report["renamed"].append(x)
    if x["usable"]:
        FIVE[sym] = f
for sym in DELISTED:
    f5, d1 = staged(sym, 5), staged(sym, 1440)
    x = qc(sym, f5, d1, {"daily": _span(d1), "five_min": _span(f5)})
    report["delisted"].append(x)
    if x["usable"]:
        FIVE[sym], DAILY[sym] = f5, d1
json.dump(report, open(P1 / "quality_v3.json", "w"), indent=1)
for k, v in report.items():
    print(k, "checked:", len(v), "usable:", sum(x["usable"] for x in v), "not:", [(x["symbol"], x["reason"]) for x in v if not x["usable"]], flush=True)
NEW = [s for s in DELISTED if s in DAILY]

# 2) build v3 in isolation
lab.LAB = P1 / "lab_v3"; lab.LAB.mkdir(parents=True, exist_ok=True)
PRED = P1 / "pred_v3"; PRED.mkdir(parents=True, exist_ok=True)
for name in ("daytrade_pred_final.npy", "daytrade_pred_final.meta.json"):
    if (P1 / "pred" / name).exists() and not (PRED / name).exists():
        shutil.copy2(P1 / "pred" / name, PRED / name)
dtm._pred_paths = lambda final: (PRED / f"daytrade_pred_{'final' if final else 'dev'}.npy", PRED / f"daytrade_pred_{'final' if final else 'dev'}.meta.json")
def loader(s, i):
    if i == 5 and s in FIVE:
        return FIVE[s]
    if i == 1440 and s in DAILY:
        return DAILY[s]
    return orig_load(s, i)
lab.load_frame = loader; dtm.load_frame = loader; alpha.load_frame = loader; quality.load_frame = loader
orig_stocks = ingest.stocks
ingest.stocks = lambda kinds=("EQ", "EQX"): sorted(set(orig_stocks(kinds)) | set(NEW))
exclude = {x["symbol"] for x in json.load(open(P1 / "quality_new.json")) if not x["usable"]}
orig_usable = quality.usable
quality.usable = lambda v, i: sorted((set(orig_usable(v, i)) | (set(NEW) if i == 1440 else set())) - exclude)
t0 = time.time()
out = lab.build()
print("built v3 in %.0fs" % (time.time() - t0), out, "new delisted stocks in the daily panel:", NEW, flush=True)
