"""The research datasets (approved by the owner on 3 Dec 2026).

  load()        -> v3, the DEFAULT research dataset: point-in-time F&O universe with former members, renamed stocks'
                   pre-rename history and delisted stocks (98.7% of eligible F&O stock-days; audit clean).
  load("v2")    -> v2 (former members only); kept to reproduce Phase 1.
  load("old")   -> the pre-Phase-1 panel (201 stocks); kept to reproduce every earlier result.

All three are IMMUTABLE (macOS uchg flag here; chattr +i on the server copies under data/phase1/). Never rebuild into
them: a new build goes to a new folder (lab_v4, ...) with its own checksums in research/phase1/DATASETS.md.
`lab.load()` on its own still reads the old panel, so earlier scripts reproduce unchanged.
Sealed sessions (2026-05-01 on) stay out, exactly as in lab.load()."""
from pathlib import Path
from mnha_research import lab

ROOT = Path.home() / ".mnha-lab/lab/data"
DATASETS = {"old": "lab", "v2": "lab_v2", "v3": "lab_v3"}
DEFAULT = "v3"
MD5 = {"old": ("1a35b8cb857585b624d5e451064bf124", "91459b6b49a9b1096eaf8e9dba0f7cca"),
       "v2": ("a007897e0549e1dcd2eee80772b0eebc", "7032393fa731b1faefd0c33c3a4e3c3a"),
       "v3": ("cc35945e54a946f22d72b208dc5ee132", "f19195b0bbe65060daae54f96e981b8e")}


def load(name: str = DEFAULT) -> lab.Lab:
    if name not in DATASETS:
        raise ValueError(f"unknown dataset {name!r}; one of {sorted(DATASETS)}")
    before = lab.LAB
    lab.LAB = ROOT / DATASETS[name]
    try:
        return lab.load()
    finally:
        lab.LAB = before


def verify(name: str = DEFAULT) -> bool:
    """True when the dataset's files still match the checksums recorded at approval."""
    import hashlib
    d = ROOT / DATASETS[name]
    got = tuple(hashlib.md5((d / f).read_bytes()).hexdigest() for f in ("panel.parquet", "paths.npz"))
    return got == MD5[name]
