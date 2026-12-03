# Why do the original stocks' features differ between the old panel and v2? Per column: share of common rows that differ, size of the difference, by year.
import json
from pathlib import Path
import numpy as np, pandas as pd
from mnha_research import lab
from mnha_research.daytrade import day_to_date
HERE = Path(__file__).resolve().parent
o = pd.read_parquet(Path.home() / ".mnha-lab/lab/data/lab/panel.parquet")
n = pd.read_parquet(Path.home() / ".mnha-lab/lab/data/lab_v2/panel.parquet")
m = o.merge(n, on=["day", "symbol"], suffixes=("_o", "_n"))
yr = np.array([day_to_date(int(d)).year for d in m.day])
out = {"common_rows": len(m)}
cols = [c for c in o.columns if c not in ("day", "symbol", "t", "j") and c + "_n" in m.columns]
for c in cols:
    a, b = m[c + "_o"].to_numpy(float), m[c + "_n"].to_numpy(float)
    both_nan = np.isnan(a) & np.isnan(b)
    diff = ~(np.isclose(a, b, rtol=0, atol=1e-9) | both_nan)
    if not diff.any():
        continue
    d = np.abs(a - b)[diff & np.isfinite(a) & np.isfinite(b)]
    out[c] = {"rows_differ_pct": round(100 * diff.mean(), 2),
              "nan_mismatch_rows": int((np.isnan(a) ^ np.isnan(b)).sum()),
              "median_abs_diff": float(np.median(d)) if len(d) else None, "max_abs_diff": float(d.max()) if len(d) else None,
              "by_year_differ_pct": {int(y): round(100 * diff[yr == y].mean(), 1) for y in np.unique(yr)}}
print(json.dumps(out, indent=1))
json.dump(out, open(HERE / "diag_features.json", "w"), indent=1)
