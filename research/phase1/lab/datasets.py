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


_VERIFIED: set[str] = set()


def load(name: str = DEFAULT) -> lab.Lab:
    """The dataset, after checking its files against the checksums recorded at approval (once per process)."""
    if name not in DATASETS:
        raise ValueError(f"unknown dataset {name!r}; one of {sorted(DATASETS)}")
    if name not in _VERIFIED:
        if not verify(name):
            raise RuntimeError(f"dataset {name} no longer matches its recorded checksums: it was modified. Do not use it; report it.")
        _VERIFIED.add(name)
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
    def md5(p):
        h = hashlib.md5()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 22), b""):
                h.update(chunk)
        return h.hexdigest()
    got = tuple(md5(d / f) for f in ("panel.parquet", "paths.npz"))
    return got == MD5[name]
