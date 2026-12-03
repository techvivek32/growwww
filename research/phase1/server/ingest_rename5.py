"""Phase 1b: the 5-minute history of renamed F&O members under their OLD tickers (Groww serves a renamed stock's 5-minute
bars under the new ticker only from the rename). Read-only market data, written ONLY to data/phase1/rename5/<OLD>.parquet
(the live candle store and the instruments table are not touched). Same bar filter as ingest._finish."""
import datetime as dt, json, time
from pathlib import Path
import numpy as np, pandas as pd
from mnha_research import config
from mnha_research.groww import BT_MAX_DAYS, Groww
from mnha_research.ingest import wait_for_quiet
from mnha_research.sessions import ist_minute
OUT = config.DATA / "phase1/rename5"; OUT.mkdir(parents=True, exist_ok=True)
# new symbol -> (old tickers, first 5-minute day under the new ticker)
PAIRS = {"TMPV": (["TATAMOTORS"], "2025-10-24"), "LTM": (["LTI", "LTIM"], "2026-02-27"), "ICICILIFE": (["ICICIPRULI"], "2026-10-23"),
         "UNITDSPR": (["MCDOWELL-N"], "2024-06-07"), "LTF": (["L&TFH"], "2024-04-23"), "SAMMAANCAP": (["IBULHSGFIN"], "2024-07-26"),
         "GMRAIRPORT": (["GMRINFRA"], "2024-12-11"), "GUJENERGY": (["GUJGASLTD"], "2026-07-01"), "PVRINOX": (["PVR"], "2023-05-12"),
         "MOTHERSON": (["MOTHERSUMI"], "2022-06-09"), "ZYDUSLIFE": (["CADILAHC"], "2022-03-07"), "ARE&M": (["AMARAJABAT"], "2023-10-27"),
         "SHRIRAMFIN": (["SRTRANSFIN"], "2022-12-20"), "INDUSTOWER": (["INFRATEL"], "2020-12-18"), "ETERNAL": (["ZOMATO"], "2025-04-09"),
         "ABREL": (["CENTURYTEX"], "2024-10-10"), "COFORGE": (["NIITTECH"], "2020-08-20")}
COLS = ["time", "open", "high", "low", "close", "volume"]
g = Groww(); span = BT_MAX_DAYS[5] - 1
log = open(OUT / "ingest.log", "a"); summary = {}
for new, (olds, first) in PAIRS.items():
    for old in olds:
        t0 = time.time(); frames = []
        start, end = dt.date(2020, 7, 1), dt.date.fromisoformat(first) - dt.timedelta(days=1)
        try:
            while end >= start:
                wait_for_quiet(True)
                begin = max(start, end - dt.timedelta(days=span))
                bars = g.candles_bt(f"NSE-{old}", 5, begin, end)
                if bars:
                    frames.append(pd.DataFrame([b.__dict__ for b in bars]))
                end = begin - dt.timedelta(days=1)
            df = pd.concat(frames, ignore_index=True)[COLS] if frames else pd.DataFrame(columns=COLS)
            df = df.astype({"time": "int64", "open": "float64", "high": "float64", "low": "float64", "close": "float64", "volume": "float64"})
            df = df.drop_duplicates("time", keep="last").sort_values("time").reset_index(drop=True)
            m = ist_minute(df["time"].to_numpy(dtype=np.int64)); df = df[(m >= config.SESSION_OPEN) & (m < config.SESSION_CLOSE)].reset_index(drop=True)
            df.to_parquet(OUT / f"{old}.parquet", index=False)
            first_ms, last_ms = (int(df.time.iloc[0]), int(df.time.iloc[-1])) if len(df) else (None, None)
            fmt = lambda ms: dt.datetime.utcfromtimestamp(ms / 1000 + config.IST_OFFSET_S).date().isoformat() if ms else None
            summary[old] = {"new": new, "bars": int(len(df)), "from": fmt(first_ms), "to": fmt(last_ms)}
            log.write(f"{time.strftime('%H:%M:%S')} {old} -> {new}: {len(df)} bars {fmt(first_ms)}..{fmt(last_ms)} in {time.time() - t0:.0f}s\n")
        except Exception as e:  # noqa: BLE001
            summary[old] = {"new": new, "error": str(e)[:200]}
            log.write(f"{time.strftime('%H:%M:%S')} {old} -> {new}: FAILED {e}\n")
        log.flush()
json.dump(summary, open(OUT / "summary.json", "w"), indent=1)
log.write("done\n"); log.close()
