# vintage.py with the v3 stage-1 score (a fresh whole walk-forward fit): the old panel, its stocks and its models, only
# s1_raw (and its day rank s1) taken from v3. Its own cache and output.
from pathlib import Path
HERE = Path(__file__).resolve().parent
src = (HERE / "vintage.py").read_text()
subs = [('".mnha-lab/lab/data/lab_v2/panel.parquet"', '".mnha-lab/lab/data/lab_v3/panel.parquet"'),
        ('HERE / "cache_vintage"', 'HERE / "cache_vintage_v3"'), ('HERE / "vintage.json"', 'HERE / "vintage_v3.json"'),
        # v3 adds liquid delisted stocks to the daily top-150 cut, so a few old rows are not in v3: they keep their old score
        ('assert np.isfinite(new).sum() == np.isfinite(df.s1_raw.to_numpy()).sum()', 'new = np.where(np.isfinite(new), new, df.s1_raw.to_numpy())')]
for a, b in subs:
    assert src.count(a) == 1, a
    src = src.replace(a, b)
exec(compile(src, "vintage_v3", "exec"), {"__file__": str(HERE / "vintage.py"), "__name__": "__main__"})
