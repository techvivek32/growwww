# Research datasets

**v3 is the default research dataset** (approved by the owner, 3 Dec 2026). The old panel and v2 are kept unchanged to
reproduce and compare every earlier result. All three are immutable:
- on the Mac, the files carry the `uchg` flag;
- on the server, the copies under `data/phase1/` carry `chattr +i`.

A new build always goes to a new folder (`lab_v4`, …) and gets its own row below. It never goes into an existing one.

| Dataset | Contents | Stock-days (Jul 2020 – Apr 2026) | Stocks | `panel.parquet` md5 | `paths.npz` md5 |
|---|---|---:|---:|---|---|
| old | the pre-Phase-1 panel | 176,224 | 201 | 1a35b8cb857585b624d5e451064bf124 | 91459b6b49a9b1096eaf8e9dba0f7cca |
| v2 | + 53 former F&O members | 202,282 | 254 | a007897e0549e1dcd2eee80772b0eebc | 7032393fa731b1faefd0c33c3a4e3c3a |
| **v3** | + 17 renamed stocks' pre-rename history, + 5 delisted stocks | 212,287 | 263 | cc35945e54a946f22d72b208dc5ee132 | f19195b0bbe65060daae54f96e981b8e |

Locations:

| Dataset | Mac (research lab) | Server (`/opt/mnha-research/data/`) |
|---|---|---|
| old | `~/.mnha-lab/lab/data/lab/` | `phase1/lab_old/` |
| v2 | `~/.mnha-lab/lab/data/lab_v2/` | `phase1/lab_v2/` |
| v3 | `~/.mnha-lab/lab/data/lab_v3/` | `phase1/lab_v3/` |

The panel files contain every session up to their build date. Research reads only sessions before 2026-05-01; the later
sessions are sealed.

To use them in the lab: `import datasets; L = datasets.load()` gives v3. `datasets.load("old")` and
`datasets.load("v2")` give the other two. `datasets.verify(name)` re-checks the checksums.

The server's own `data/lab/` is a different thing. It is the LIVE system's working panel, rebuilt every morning by
`live-prepare`, and both the live system and the frozen forward test read it. It is not a research dataset: do not
freeze it or replace it.

The inputs to v3 are frozen with it on the server:
- the old tickers' 5-minute bars, `phase1/rename5/`;
- the delisted stocks' daily and 5-minute history, `phase1/delisted/`;
- v3's stage-1 score, `phase1/pred_v3/`;
- v2's stage-1 copy, `phase1/pred/`.

Build scripts: `research/phase1/server/build_v2.py`, `build_v3.py`.

Standing caveats that every result on these datasets must address (Phase 1 report):
- hindsight in parameter choice (report time-honest results);
- model instability (report a refit distribution);
- drawdown in rupees against the ₹5L capital;
- execution costs, which are assumed until the order-book survey report exists (show the break-even slippage).
