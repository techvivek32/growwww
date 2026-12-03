# Read-only probe: do merged / delisted F&O members still have 5-minute and daily history on Groww under their own tickers?
import datetime as dt
from mnha_research.groww import Groww
g = Groww()
for sym, a, b in (("HDFC", "2022-06-06", "2022-06-10"), ("MINDTREE", "2022-06-06", "2022-06-10"), ("IDFC", "2023-06-05", "2023-06-09"),
                  ("PEL", "2023-06-05", "2023-06-09"), ("GSPL", "2022-06-06", "2022-06-10"), ("EQUITAS", "2020-07-06", "2020-07-10"), ("UJJIVAN", "2020-07-06", "2020-07-10")):
    for iv in (5, 1440):
        try:
            bars = g.candles_bt(f"NSE-{sym}", iv, dt.date.fromisoformat(a), dt.date.fromisoformat(b)) if iv == 5 else None
            n = len(bars) if bars is not None else None
        except Exception as e:  # noqa: BLE001
            n = "error " + type(e).__name__ + " " + str(e)[:80]
        if iv == 5:
            print(sym, "5m", a, b, "bars:", n)
