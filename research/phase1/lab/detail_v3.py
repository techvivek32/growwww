# detail.py on the v3 panel (its caches, its output); "added" = any (day, stock) row that is not in the old panel.
from pathlib import Path
import pandas as pd
HERE = Path(__file__).resolve().parent
K_OLD = set(map(tuple, pd.read_parquet(Path.home() / ".mnha-lab/lab/data/lab/panel.parquet", columns=["day", "symbol"]).itertuples(index=False)))
src = (HERE / "detail.py").read_text()
subs = [('src = (HERE / "compare.py").read_text()', 'src = (HERE / "compare.py").read_text().replace(\'".mnha-lab/lab/data/lab_v2"\', \'".mnha-lab/lab/data/lab_v3"\')'),
        ('HERE / "cache_identical"', 'HERE / "cache_identical_v3"'), ('HERE / "cache_retrained"', 'HERE / "cache_retrained_v3"'),
        ('HERE / "detail.json"', 'HERE / "detail_v3.json"'),
        ('added=lambda x: x.symbol.isin(added)', 'added=lambda x: [(int(d), s) not in K_OLD for d, s in zip(x.day, x.symbol)]')]
for a, b in subs:
    assert src.count(a) == 1, a
    src = src.replace(a, b)
g = {"__file__": str(HERE / "detail.py"), "__name__": "__main__", "K_OLD": K_OLD}
exec(compile(src, "detail_v3", "exec"), g)
