"""Phase 1b point-in-time audit of the v3 panel (read-only; NOTES.md Addendum B, item 1)."""
import json, datetime as dt
from collections import Counter, defaultdict
import numpy as np, pandas as pd
from mnha_research import config, lab, pit
P1 = config.DATA / "phase1"
EPOCH = dt.date(1970, 1, 1); D = lambda n: (EPOCH + dt.timedelta(int(n))).isoformat()
PAIRS = {"TMPV": ["TATAMOTORS"], "LTM": ["LTI", "LTIM"], "ICICILIFE": ["ICICIPRULI"], "UNITDSPR": ["MCDOWELL-N"], "LTF": ["L&TFH"],
         "SAMMAANCAP": ["IBULHSGFIN"], "GMRAIRPORT": ["GMRINFRA"], "GUJENERGY": ["GUJGASLTD"], "PVRINOX": ["PVR"], "MOTHERSON": ["MOTHERSUMI"],
         "ZYDUSLIFE": ["CADILAHC"], "ARE&M": ["AMARAJABAT"], "SHRIRAMFIN": ["SRTRANSFIN"], "INDUSTOWER": ["INFRATEL"], "ETERNAL": ["ZOMATO"],
         "ABREL": ["CENTURYTEX"], "COFORGE": ["NIITTECH"]}
DELISTED = ["HDFC", "MINDTREE", "IDFC", "EQUITAS", "UJJIVAN", "PEL", "GSPL"]
v3 = pd.read_parquet(P1 / "lab_v3/panel.parquet", columns=["day", "symbol"])
win = v3[v3.day < lab.SEAL_DAY]
raw = {(dt.date.fromisoformat(k) - EPOCH).days: set(v) for k, v in json.loads(pit.MEMBERSHIP.read_text()).items()}
names = pit.symbol_map()
ld = np.array(sorted(raw)); mapped = {d: {names.get(s, s) for s in raw[d]} for d in ld}
out = {"rows_checked": int(len(win)), "window": [D(win.day.min()), D(win.day.max())]}
# list dates: the first NSE trading day of each month, applied from that date
dates = [EPOCH + dt.timedelta(int(d)) for d in ld]
out["monthly_lists"] = len(ld); out["list_dates_after_day_7_of_month"] = [x.isoformat() for x in dates if x.day > 7]
# 1) every row is in the list in force (latest list dated on or before the row's day)
k = np.searchsorted(ld, win.day.to_numpy(), side="right") - 1
bad = [(int(d), s) for d, s, i in zip(win.day, win.symbol, k) if i < 0 or s not in mapped[ld[i]]]
out["rows_not_in_list_in_force"] = len(bad); out["examples_not_in_list"] = [(D(d), s) for d, s in bad[:10]]
# 2) pre-rename rows: the OLD ticker itself is in the raw list in force
first_new = {}
from mnha_research.series import load_frame
from mnha_research.sessions import ist_day
for s in PAIRS:
    f = load_frame(s, 5); first_new[s] = int(ist_day(f.time.to_numpy(dtype=np.int64)).min()) if f is not None and len(f) else 10**9
pre = win[win.symbol.isin(list(PAIRS)) & (win.day < win.symbol.map(first_new))]
kk = np.searchsorted(ld, pre.day.to_numpy(), side="right") - 1
how = Counter()
for d, s, i in zip(pre.day, pre.symbol, kk):
    r = raw[ld[i]]
    olds = [o for o in PAIRS[s] if o in r]
    how["member under the old ticker" if olds else ("member under the new ticker" if s in r else "NOT a member under any of its tickers")] += 1
out["pre_rename_rows"] = int(len(pre)); out["pre_rename_rows_how"] = dict(how)
# 3) no list maps two different tickers to one stock
coll = {}
for d in ld:
    c = defaultdict(list)
    for s in raw[d]:
        c[names.get(s, s)].append(s)
    m = {k_: v for k_, v in c.items() if len(v) > 1}
    if m:
        coll[D(d)] = m
out["lists_with_two_tickers_mapped_to_one_stock"] = coll
# 4) delisted: no row after the last trading day; rows only while a member (covered by 1)
dl = {}
for s in DELISTED:
    f = P1 / "delisted/1440" / f"{s}.parquet"
    if not f.exists():
        continue
    last = int(ist_day(pd.read_parquet(f).time.to_numpy(dtype=np.int64)).max())
    r = v3[v3.symbol == s]
    dl[s] = {"last_trading_day": D(last), "rows": int(len(r)), "rows_in_window": int((r.day < lab.SEAL_DAY).sum()),
             "first_row": D(r.day.min()) if len(r) else None, "last_row": D(r.day.max()) if len(r) else None, "rows_after_last_trading_day": int((r.day > last).sum())}
out["delisted"] = dl
# 5) a stock never appears before the first list that contains it
first_list = {}
for d in ld:
    for s in mapped[d]:
        first_list.setdefault(s, int(d))
fr = win.groupby("symbol").day.min()
out["stocks_with_a_row_before_their_first_list"] = {s: [D(d), D(first_list.get(s, 10**9))] for s, d in fr.items() if d < first_list.get(s, 10**9)}
# 6) the 'current' snapshot (today's instruments) starts after the sealed window, so it shapes no historical day
snaps = pit.snapshots(include_current=True)
out["current_snapshot_day"] = D(snaps[-1][0]); out["current_snapshot_after_window"] = bool(snaps[-1][0] >= lab.SEAL_DAY)
json.dump(out, open(P1 / "pit_audit.json", "w"), indent=1, default=str)
print(json.dumps(out, indent=1, default=str))
