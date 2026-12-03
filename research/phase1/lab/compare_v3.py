# compare.py, unchanged except: the v3 panel, separate caches and output, and the contribution split by (day, stock) row.
from pathlib import Path
import pandas as pd
HERE = Path(__file__).resolve().parent
LABD = Path.home() / ".mnha-lab/lab/data"
K_OLD = set(map(tuple, pd.read_parquet(LABD / "lab/panel.parquet", columns=["day", "symbol"]).itertuples(index=False)))
K_V2 = set(map(tuple, pd.read_parquet(LABD / "lab_v2/panel.parquet", columns=["day", "symbol"]).itertuples(index=False)))
import numpy as np
def GROUP(T):
    DEL = {"HDFC", "MINDTREE", "IDFC", "EQUITAS", "UJJIVAN", "PEL", "GSPL"}
    return np.array(["original stocks" if (int(d), s) in K_OLD else ("added former members" if (int(d), s) in K_V2 else
                     ("delisted members" if s in DEL else "pre-rename history")) for d, s in zip(T.day, T.symbol)])
src = (HERE / "compare.py").read_text()
subs = [('".mnha-lab/lab/data/lab_v2"', '".mnha-lab/lab/data/lab_v3"'),
        ('HERE / "cache_identical"', 'HERE / "cache_identical_v3"'), ('HERE / "cache_retrained"', 'HERE / "cache_retrained_v3"'),
        ('HERE / "result.json"', 'HERE / "result_v3.json"'),
        ('T = T.assign(group=np.where(T.symbol.isin(added), "added stocks", "original stocks"))', 'T = T.assign(group=GROUP(T))'),
        ('to_new = [d for d in changed if k.get(d) in added]', 'to_new = [d for d in changed if (int(d), k.get(d)) not in K_OLD]')]
for a, b in subs:
    assert src.count(a) == 1, a
    src = src.replace(a, b)
g = {"__file__": str(HERE / "compare.py"), "__name__": "__main__", "GROUP": GROUP, "K_OLD": K_OLD}
exec(compile(src, "compare_v3", "exec"), g)
