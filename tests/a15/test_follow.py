import json
import sqlite3

import pytest
from nightshift.controller import export, platform
from nightshift.platform.levels import level_router, load_capture
from test_export import JOB, REMOTE, STAMP, Records


def test_follow_publishes_live_then_stops_and_resumes_offline(tmp_path, monkeypatch, capsys):
    db = Records(tmp_path)
    monkeypatch.setattr(export, "ROOT", tmp_path)
    for dependency in ("_run", "_environment"):
        monkeypatch.setattr(platform.OfficialPlatform, dependency, lambda *_: pytest.fail("live controller called"))
    with sqlite3.connect(db.db) as source:
        source.execute("UPDATE controller_jobs SET remote=NULL,status='queued' WHERE id=?", (JOB,))

    # Use B01's actual discovery handler in-process. Its list route requires the full protocol directory.
    import shutil

    from test_export import ROOT

    shutil.copytree(ROOT / "challenges", tmp_path / "challenges", dirs_exist_ok=True)
    discover = next(r.endpoint for r in level_router(tmp_path).routes if r.name == "levels")
    directory = tmp_path / "evidence/platform/level-1"
    path = directory / (REMOTE + ".json")
    published = []
    actual = export._publish

    def write(directory, path, data):
        actual(directory, path, data)
        published.append((path.stat().st_ino, path.stat().st_mtime_ns))

    monkeypatch.setattr(export, "_publish", write)
    count = 0

    def advance(seconds):
        nonlocal count
        count += 1
        assert seconds == 1
        if count == 1:
            assert not path.exists()
            with sqlite3.connect(db.db) as source:
                source.execute("UPDATE controller_jobs SET remote=?,status='running' WHERE id=?", (REMOTE, JOB))
            db.event("started", {"platform_run_id": REMOTE})
        elif count == 2:
            assert not path.exists()
            db.event("RUNNING")
        elif count == 3:
            assert load_capture(path, 1)["status"] == "running"
            db.event(
                "instrument.measurement",
                {
                    "log_id": "log-read",
                    "read_started_at": STAMP.isoformat(),
                    "wavelength_nm": 492,
                    "readings": {"A1": 0.001},
                },
                device_id="Infinite 200 Pro - Sim 2",
            )
        elif count == 4:
            (found,) = discover()["levels"][0]["captures"]
            assert found["status"] == "running" and found["event_count"] == 3
            assert load_capture(path, 1)["events"][-1]["kind"] == "instrument.measurement"
            db.event("private_checkpoint", {"private": "not public"})
        elif count == 5:
            assert len(published) == 2
            assert published[-1] == (path.stat().st_ino, path.stat().st_mtime_ns)
        elif count == 6:
            assert len(published) == 2
            db.event("COMPLETED")
        else:
            pytest.fail("follow polled after terminal")

    monkeypatch.setattr(export.time, "sleep", advance)
    assert export.main([JOB, "--db", str(db.db), "--follow"]) == 0
    streamed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    saved = load_capture(path, 1)["events"]
    assert streamed == saved and len(published) == 3
    assert [e["sequence"] for e in saved] == [1, 2, 3, 4]
    assert len({e["event_id"] for e in saved}) == 4
    assert export.main([JOB, "--db", str(db.db), "--follow", "--after", "2"]) == 0
    assert [json.loads(s) for s in capsys.readouterr().out.splitlines()] == saved[2:]
    assert len(published) == 3


def test_reconnect_preserves_verified_capture_and_semantically_identical_json(tmp_path):
    db = Records(tmp_path)
    db.observed()
    db.event("COMPLETED")
    path = db.publish()
    previous = json.loads(path.read_bytes())
    # A separate publisher may use different whitespace and key ordering.
    path.write_text(json.dumps(previous, sort_keys=True))
    for verified in (False, True):
        if verified:
            previous.update(
                scientific_verdict="passed", verification="passed", verification_evidence={"report_sha256": "fixture"}
            )
            path.write_text(json.dumps(previous))
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        assert list(export.follow_run(db.db, JOB, root=tmp_path, update_register=verified)) == previous["events"]
        assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert not (tmp_path / "evidence/development").exists()


@pytest.mark.parametrize("difference", ["richer", "different_event", "terminal", "extra_metadata"])
def test_reconnect_fails_closed_on_incompatible_snapshot(tmp_path, difference):
    db = Records(tmp_path)
    db.observed()
    db.event("COMPLETED")
    path = db.publish()
    previous = json.loads(path.read_bytes())
    if difference == "richer":
        previous["timeline"][-1]["extra_measurement"] = 0.1
    elif difference == "different_event":
        previous["events"][0]["event_id"] = "other-controller-receipt"
    elif difference == "extra_metadata":
        previous["extra_evidence"] = {"input": "fixture"}
    else:
        previous["terminal_state"] = "FAILED"
    path.write_text(json.dumps(previous))
    before = path.read_bytes()
    with pytest.raises(export.ExportError):
        list(export.follow_run(db.db, JOB, root=tmp_path))
    assert path.read_bytes() == before


def test_follow_refuses_rebinding_local_job_before_writing_another_file(tmp_path, monkeypatch):
    db = Records(tmp_path)
    db.observed()

    def rebind(_):
        with sqlite3.connect(db.db) as source:
            source.execute("UPDATE controller_jobs SET remote=? WHERE id=?", ("different-fixture", JOB))
            (body,) = source.execute("SELECT body FROM controller_events WHERE seq=1").fetchone()
            receipt = json.loads(body)
            receipt["payload"]["platform_run_id"] = "different-fixture"
            source.execute("UPDATE controller_events SET body=? WHERE seq=1", (json.dumps(receipt),))

    monkeypatch.setattr(export.time, "sleep", rebind)
    with pytest.raises(export.ExportError, match="identity"):
        list(export.follow_run(db.db, JOB, root=tmp_path))
    assert [p.stem for p in (tmp_path / "evidence/platform/level-1").glob("*.json")] == [REMOTE]
