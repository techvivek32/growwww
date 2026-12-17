"""Incident log for the observation period (the owner's rule, 3 Dec 2026: deviations are RECORDED as incidents, never
silently corrected). Read-only checks; the only write is data/incidents/incidents.jsonl (append, one line per new incident).
It never touches the frozen forward test's files, the shadow/survey records or any trading state.

Checked every weekday after the 09:21 survey (`python -m mnha_research incidents`):
  forward      the frozen version (rules / code / models hashes) is unchanged; every completed session since the start
               has its day record; the run log shows no ERROR
  shadow       the 09:10 live decision exists for every session since 4 Dec, and its pick equals the forward replay's
               pick (a different pick is recorded, not corrected)
  survey       the 09:21 order-book survey exists for every session, covers enough stocks, few quote errors
  policy       real money follows the owner's switch on /admin/live (the owner turned it ON on 17 Dec 2026), so its mode
               is not flagged; the removed active book stays off in it; the alpha paper book and the picks paper path stay off; Book A paper trading is ON since 4 Dec 2026 (the owner's instruction), so its timers are not flagged
  datasets     the frozen research datasets (data/phase1/lab_old, lab_v2, lab_v3) still match their checksums
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

from . import config

DIR = config.DATA / "incidents"
LOG = DIR / "incidents.jsonl"
FROZEN = {"rules": "3d5d963cd2277129", "code": "cd527ec751034200", "models": "58e1de6b56434de4"}
OBSERVE_FROM = dt.date(2026, 12, 4)
SURVEY_MIN_STOCKS = 150
SURVEY_MAX_ERROR_SHARE = 0.10
# Book A paper trading: switched OFF 3 Dec, back ON by the owner's instruction on 4 Dec 2026 (paper only, no orders).
BOOK_A_PAPER_ON = True
# Real money: OFF until the owner turned it ON on 17 Dec 2026 (the switch on /admin/live is theirs alone).
REAL_MONEY_ON = True
LIVE_TRADING_FILE = Path("/opt/mnha/data/live-trading.json")  # the website executor's settings (real money)
BOOK_A_PAPER_TIMERS = ("mnha-livex-session.timer", "mnha-livex-settle.timer", "mnha-livex-decide.timer", "mnha-livex-flip.timer",
                       "mnha-livex-mark.timer", "mnha-live-decide.timer")
DATASETS = {"lab_old": ("1a35b8cb857585b624d5e451064bf124", "91459b6b49a9b1096eaf8e9dba0f7cca"),
            "lab_v2": ("a007897e0549e1dcd2eee80772b0eebc", "7032393fa731b1faefd0c33c3a4e3c3a"),
            "lab_v3": ("cc35945e54a946f22d72b208dc5ee132", "f19195b0bbe65060daae54f96e981b8e")}


def _now_ist() -> dt.datetime:
    return dt.datetime.fromtimestamp(time.time() + config.IST_OFFSET_S, dt.timezone.utc).replace(tzinfo=None)


def _known() -> set[str]:
    if not LOG.exists():
        return set()
    return {json.loads(line)["key"] for line in LOG.read_text().splitlines() if line.strip()}


def sessions(today: dt.date) -> list[dt.date]:
    """Completed NSE sessions from OBSERVE_FROM up to (not including) today, from NIFTY's daily bars."""
    from .series import load_frame
    from .sessions import ist_day

    f = load_frame("NIFTY", 1440)
    if f is None or not len(f):
        return []
    days = sorted({int(d) for d in ist_day(f["time"].to_numpy())})
    epoch = dt.date(1970, 1, 1)
    return [epoch + dt.timedelta(d) for d in days if OBSERVE_FROM <= epoch + dt.timedelta(d) < today]


def _check_forward(found: list, days: list[dt.date]) -> None:
    from . import forward

    v = forward.version()
    for k, want in FROZEN.items():
        if v.get(k) != want:
            found.append(("forward_version_changed", None, f"{k}: frozen {want}, now {v.get(k)}"))
    rec_dir = forward.DIR / "days"
    for d in days:
        if not (rec_dir / f"{d.isoformat()}.json").exists():
            found.append(("forward_day_missing", d.isoformat(), "no forward-test record for this completed session"))
    log = forward.DIR / "forward.log"
    if log.exists():
        for line in log.read_text().splitlines():
            if "ERROR" in line:
                found.append(("forward_run_error", None, line.strip()[:400]))


def _check_shadow_and_survey(found: list, days: list[dt.date]) -> None:
    from . import shadow

    fwd = config.DATA / "forward" / "days"
    for d in days:
        iso = d.isoformat()
        s = shadow.DIR / f"{iso}.json"
        if not s.exists():
            found.append(("shadow_missing", iso, "no 09:10 live-decision snapshot"))
        else:
            rec = json.loads(s.read_text())
            f = fwd / f"{iso}.json"
            if rec.get("status") == "decided" and f.exists():
                replay = json.loads(f.read_text()).get("book_a", {}).get("pick")
                if replay and rec.get("pick") != replay:
                    found.append(("live_vs_replay_pick", iso, f"live 09:20 pick {rec.get('pick')}, forward replay pick {replay}"))
        sv = shadow.DIR / f"survey-{iso}.json"
        if not sv.exists():
            found.append(("survey_missing", iso, "no 09:21 order-book survey"))
        else:
            r = json.loads(sv.read_text())
            n, err = len(r.get("rows") or {}), int(r.get("errors") or 0)
            if n < SURVEY_MIN_STOCKS or err > SURVEY_MAX_ERROR_SHARE * max(1, n + err):
                found.append(("survey_incomplete", iso, f"{n} stocks surveyed, {err} quote errors"))


def _check_policy(found: list) -> None:
    from . import daylists, db

    with db.tx() as con:
        active = [r[0] for r in con.execute("SELECT id FROM paper_books WHERE active=1")]
    if active:
        found.append(("paper_book_active", None, f"active alpha paper book(s) {active}; policy: paper trading OFF"))
    if getattr(daylists, "PICKS_ON", False):
        found.append(("picks_paper_on", None, "daylists.PICKS_ON is True; policy: paper trading OFF"))
    if LIVE_TRADING_FILE.exists():
        st = json.loads(LIVE_TRADING_FILE.read_text())
        st = st.get("settings", st)
        if (st.get("mode", "off") != "off" and not REAL_MONEY_ON) or st.get("activeMode", "off") != "off":
            policy = "real money ON for Book A only" if REAL_MONEY_ON else "real money OFF"
            found.append(("real_money_not_off", None, f"website executor mode {st.get('mode')!r}, active {st.get('activeMode')!r}; policy: {policy}"))
    if shutil.which("systemctl") and not BOOK_A_PAPER_ON:
        for t in BOOK_A_PAPER_TIMERS:
            r = subprocess.run(["systemctl", "is-enabled", t], capture_output=True, text=True)
            if r.stdout.strip() == "enabled":
                found.append(("book_a_paper_timer_enabled", None, f"{t} is enabled; policy: paper trading OFF"))


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_datasets(root: Path | None = None) -> dict:
    """{dataset: 'ok' | 'mismatch: …' | 'absent'} for the frozen research datasets under data/phase1/."""
    root = root or config.DATA / "phase1"
    out = {}
    for name, (panel, paths) in DATASETS.items():
        d = root / name
        if not d.exists():
            out[name] = "absent"
            continue
        got = (_md5(d / "panel.parquet"), _md5(d / "paths.npz"))
        out[name] = "ok" if got == (panel, paths) else f"mismatch: {got[0][:12]} {got[1][:12]}"
    return out


def check(today: dt.date | None = None) -> dict:
    """Run every check; append the incidents not recorded before. Returns the new ones and the open total."""
    today = today or _now_ist().date()
    days = sessions(today)
    found: list = []
    for part in (lambda: _check_forward(found, days), lambda: _check_shadow_and_survey(found, days), lambda: _check_policy(found)):
        try:
            part()
        except Exception as e:  # noqa: BLE001  a failing check is itself an incident
            found.append(("check_failed", None, f"{type(e).__name__}: {e}"[:400]))
    for name, st in verify_datasets().items():
        if st.startswith("mismatch"):
            found.append(("dataset_checksum_mismatch", None, f"{name}: {st}"))
    known, new = _known(), []
    for kind, day, detail in found:
        key = hashlib.sha256(f"{kind}|{day}|{detail}".encode()).hexdigest()[:16]
        if key in known:
            continue
        known.add(key)
        new.append({"key": key, "kind": kind, "day": day, "detail": detail, "recorded_at": _now_ist().isoformat(timespec="seconds") + " IST"})
    if new:
        DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a") as fh:
            for r in new:
                fh.write(json.dumps(r) + "\n")
    return {"checked": today.isoformat(), "sessions_observed": len(days), "new": new, "total_recorded": len(known)}


def summary() -> dict:
    """Every recorded incident, grouped by kind (for the January review)."""
    rows = [json.loads(line) for line in LOG.read_text().splitlines() if line.strip()] if LOG.exists() else []
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r["kind"], []).append(r)
    return {"total": len(rows), "by_kind": {k: len(v) for k, v in sorted(by.items())}, "incidents": rows}
