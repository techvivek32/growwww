# Read-only probe: does Groww serve 5-minute history for a renamed stock under its OLD ticker (before the rename)?
import datetime as dt
from mnha_research.groww import Groww
from mnha_research.ingest import groww_symbol
g = Groww()
for sym, a, b in (("TATAMOTORS", "2024-01-08", "2024-01-12"), ("TMPV", "2024-01-08", "2024-01-12"), ("ZOMATO", "2024-06-03", "2024-06-07"),
                  ("ETERNAL", "2024-06-03", "2024-06-07"), ("SRTRANSFIN", "2022-06-06", "2022-06-10"), ("SHRIRAMFIN", "2022-06-06", "2022-06-10"),
                  ("PVR", "2022-06-06", "2022-06-10"), ("AMARAJABAT", "2022-06-06", "2022-06-10")):
    try:
        bars = g.candles_bt(groww_symbol(sym), 5, dt.date.fromisoformat(a), dt.date.fromisoformat(b))
        print(sym, a, b, "bars:", len(bars))
    except Exception as e:  # noqa: BLE001
        print(sym, a, b, "error:", type(e).__name__, str(e)[:120])
