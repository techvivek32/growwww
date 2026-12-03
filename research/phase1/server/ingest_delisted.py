"""Phase 1b: daily (from 2003) and 5-minute (from 2020-07) history of the merged / delisted F&O members, under their own
tickers. Read-only market data, written ONLY to data/phase1/delisted/{1440,5}/<SYM>.parquet. Waits for the rename
download to finish first (one Groww client at a time)."""
import datetime as dt, json, time
from datetime import timezone
import numpy as np, pandas as pd
from mnha_research import config
from mnha_research.groww import BT_MAX_DAYS, CANDLE_MAX_DAYS, DAY_MS, Groww
from mnha_research.ingest import wait_for_quiet
from mnha_research.sessions import ist_minute
P1 = config.DATA / "phase1"; OUT = P1 / "delisted"
while "done" not in (P1 / "rename5/ingest.log").read_text():
    time.sleep(20)
# symbol -> last F&O member month (register)
SYMS = {"HDFC": "2023-07", "MINDTREE": "2022-11", "IDFC": "2024-10", "EQUITAS": "2020-08", "UJJIVAN": "2020-08", "PEL": "2025-07", "GSPL": "2022-11"}
COLS = ["time", "open", "high", "low", "close", "volume"]
g = Groww(); log = open(OUT.mkdir(parents=True, exist_ok=True) or OUT / "ingest.log", "a"); summary = {}
fmt = lambda ms: dt.datetime.fromtimestamp(ms / 1000 + config.IST_OFFSET_S, timezone.utc).date().isoformat()
def clean(frames, intraday):
    df = pd.concat(frames, ignore_index=True)[COLS] if frames else pd.DataFrame(columns=COLS)
    df = df.astype({"time": "int64", "open": "float64", "high": "float64", "low": "float64", "close": "float64", "volume": "float64"})
    df = df.drop_duplicates("time", keep="last").sort_values("time").reset_index(drop=True)
    if intraday and len(df):
        m = ist_minute(df["time"].to_numpy(dtype=np.int64)); df = df[(m >= config.SESSION_OPEN) & (m < config.SESSION_CLOSE)].reset_index(drop=True)
    return df
for sym, last in SYMS.items():
    t0 = time.time(); y, mo = map(int, last.split("-")); end = min(dt.date.today(), dt.date(y + (mo + 2 > 12), (mo + 2 - 1) % 12 + 1, 28))
    try:
        # daily: windows from `end` back to 2003
        frames, win_to = [], int(dt.datetime.combine(end, dt.time(), timezone.utc).timestamp() * 1000)
        floor = int(dt.datetime(2003, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        while win_to > floor:
            wait_for_quiet(True)
            win_from = max(floor, win_to - CANDLE_MAX_DAYS[1440] * DAY_MS)
            bars = g.candles(sym, 1440, win_from, win_to)
            if bars:
                frames.append(pd.DataFrame([b.__dict__ for b in bars]))
            elif frames:
                break
            win_to = win_from
        d1 = clean(frames, False); (OUT / "1440").mkdir(exist_ok=True); d1.to_parquet(OUT / "1440" / f"{sym}.parquet", index=False)
        # 5-minute: 2020-07-01 .. end
        frames, e, span = [], end, BT_MAX_DAYS[5] - 1
        while e >= dt.date(2020, 7, 1):
            wait_for_quiet(True)
            b = max(dt.date(2020, 7, 1), e - dt.timedelta(days=span))
            bars = g.candles_bt(f"NSE-{sym}", 5, b, e)
            if bars:
                frames.append(pd.DataFrame([x.__dict__ for x in bars]))
            e = b - dt.timedelta(days=1)
        d5 = clean(frames, True); (OUT / "5").mkdir(exist_ok=True); d5.to_parquet(OUT / "5" / f"{sym}.parquet", index=False)
        summary[sym] = {"daily_bars": int(len(d1)), "daily": [fmt(d1.time.iloc[0]), fmt(d1.time.iloc[-1])] if len(d1) else None,
                        "five_min_bars": int(len(d5)), "five_min": [fmt(d5.time.iloc[0]), fmt(d5.time.iloc[-1])] if len(d5) else None}
        log.write(f"{time.strftime('%H:%M:%S')} {sym}: {summary[sym]} in {time.time() - t0:.0f}s\n")
    except Exception as ex:  # noqa: BLE001
        summary[sym] = {"error": str(ex)[:200]}; log.write(f"{time.strftime('%H:%M:%S')} {sym}: FAILED {ex}\n")
    log.flush()
json.dump(summary, open(OUT / "summary.json", "w"), indent=1)
log.write("done\n"); log.close()
