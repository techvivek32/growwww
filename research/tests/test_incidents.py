"""The incident log records deviations once and never changes the records it reads."""
import datetime as dt
import json

from mnha_research import daylists, db, forward, incidents, shadow


def _setup(tmp_path, monkeypatch, version=None):
    monkeypatch.setattr(incidents, "DIR", tmp_path / "incidents")
    monkeypatch.setattr(incidents, "LOG", tmp_path / "incidents" / "incidents.jsonl")
    monkeypatch.setattr(incidents.config, "DATA", tmp_path)
    monkeypatch.setattr(forward, "DIR", tmp_path / "forward")
    monkeypatch.setattr(shadow, "DIR", tmp_path / "shadow")
    monkeypatch.setattr(forward, "version", lambda: version or dict(incidents.FROZEN))
    monkeypatch.setattr(incidents, "sessions", lambda today: [dt.date(2026, 12, 4), dt.date(2026, 12, 7)])
    (tmp_path / "shadow").mkdir()
    (tmp_path / "forward" / "days").mkdir(parents=True)


def test_records_each_deviation_once_and_leaves_the_records_alone(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, version={**incidents.FROZEN, "code": "0000000000000000"})
    monkeypatch.setattr(incidents, "_check_policy", lambda found: None)
    for d, live_pick, replay_pick in (("2026-12-04", "PAYTM", "PAYTM"), ("2026-12-07", "PAYTM", "KALYANKJIL")):
        (tmp_path / "shadow" / f"{d}.json").write_text(json.dumps({"date": d, "status": "decided", "pick": live_pick}))
        (tmp_path / "forward" / "days" / f"{d}.json").write_text(json.dumps({"book_a": {"pick": replay_pick}}))
    (tmp_path / "shadow" / "survey-2026-12-04.json").write_text(json.dumps({"rows": {f"S{i}": {} for i in range(219)}, "errors": 0}))
    (tmp_path / "forward" / "forward.log").write_text("[2026-12-08 08:45:10 IST] forward: []; ERROR 2026-12-07: no bars\n")
    before = {p: p.read_text() for p in (tmp_path / "forward").rglob("*.json")}

    r = incidents.check(dt.date(2026, 12, 8))
    kinds = sorted(x["kind"] for x in r["new"])
    assert kinds == ["forward_run_error", "forward_version_changed", "live_vs_replay_pick", "survey_missing"]
    assert any(x["day"] == "2026-12-07" and "KALYANKJIL" in x["detail"] for x in r["new"])
    assert incidents.check(dt.date(2026, 12, 8))["new"] == []  # recorded once
    assert {p: p.read_text() for p in (tmp_path / "forward").rglob("*.json")} == before  # nothing corrected
    assert incidents.summary()["total"] == 4


def test_paper_policy_breaches_are_recorded(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(incidents, "_check_forward", lambda found, days: None)
    monkeypatch.setattr(incidents, "_check_shadow_and_survey", lambda found, days: None)
    monkeypatch.setattr(daylists, "PICKS_ON", True)
    monkeypatch.setattr(incidents.shutil, "which", lambda name: None)  # no systemctl here
    db.migrate()
    with db.tx() as con:
        con.execute("UPDATE paper_books SET active=0")
        con.execute("INSERT INTO paper_books(variant, created_at, model_id, artifact, active) VALUES('monthly', 0, 5, '', 1)")
    kinds = sorted(x["kind"] for x in incidents.check(dt.date(2026, 12, 8))["new"])
    assert kinds == ["paper_book_active", "picks_paper_on"]


def test_dataset_checksums(tmp_path, monkeypatch):
    monkeypatch.setattr(incidents, "DATASETS", {"lab_x": ("d41d8cd98f00b204e9800998ecf8427e", "d41d8cd98f00b204e9800998ecf8427e")})
    (tmp_path / "lab_x").mkdir()
    (tmp_path / "lab_x" / "panel.parquet").write_bytes(b"")
    (tmp_path / "lab_x" / "paths.npz").write_bytes(b"")
    assert incidents.verify_datasets(tmp_path) == {"lab_x": "ok"}
    (tmp_path / "lab_x" / "paths.npz").write_bytes(b"changed")
    assert incidents.verify_datasets(tmp_path)["lab_x"].startswith("mismatch")


def test_real_money_switched_on_is_recorded(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(incidents, "_check_forward", lambda found, days: None)
    monkeypatch.setattr(incidents, "_check_shadow_and_survey", lambda found, days: None)
    monkeypatch.setattr(incidents.shutil, "which", lambda name: None)
    db.migrate()
    with db.tx() as con:
        con.execute("UPDATE paper_books SET active=0")
    f = tmp_path / "live-trading.json"
    monkeypatch.setattr(incidents, "LIVE_TRADING_FILE", f)
    f.write_text(json.dumps({"settings": {"mode": "off", "activeMode": "off"}}))
    assert incidents.check(dt.date(2026, 12, 8))["new"] == []
    # the owner's switch (ON since 17 Dec 2026) is not an incident; the removed active book coming on is
    f.write_text(json.dumps({"settings": {"mode": "live"}}))
    assert incidents.check(dt.date(2026, 12, 8))["new"] == []
    f.write_text(json.dumps({"settings": {"mode": "live", "activeMode": "live"}}))
    assert [x["kind"] for x in incidents.check(dt.date(2026, 12, 8))["new"]] == ["real_money_not_off"]
    monkeypatch.setattr(incidents, "REAL_MONEY_ON", False)
    f.write_text(json.dumps({"settings": {"mode": "live"}}))
    assert [x["kind"] for x in incidents.check(dt.date(2026, 12, 8))["new"]] == ["real_money_not_off"]
