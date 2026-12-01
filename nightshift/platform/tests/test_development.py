import json
from pathlib import Path

from nightshift.platform.development import development_status


def test_development_records_stay_separate_from_platform_evidence(tmp_path: Path):
    directory = tmp_path / "evidence/development/level-2"
    assert development_status(tmp_path, 2) == (None, False)
    directory.mkdir(parents=True)
    record = {
        "level": 2, "stage": "ready", "source": "local_mock", "reason": "Validated locally",
        "updated_at": "2026-12-01T10:00:00Z", "evidence_refs": ["evidence/development/plan.json"],
    }
    path = directory / "status.json"
    path.write_text(json.dumps(record))
    assert development_status(tmp_path, 2) == (record, False)
    for alteration in ({"level": 1}, {"stage": "maybe"}, {"updated_at": "today"}, {"evidence_refs": "x"}):
        path.write_text(json.dumps(record | alteration))
        assert development_status(tmp_path, 2) == (None, True)


def test_development_reader_does_not_follow_symlink(tmp_path: Path):
    directory = tmp_path / "evidence/development/level-3"
    directory.mkdir(parents=True)
    (directory / "status.json").symlink_to(tmp_path / "outside")
    assert development_status(tmp_path, 3) == (None, True)


def test_revisioned_development_history_round_trips(tmp_path):
    parent = tmp_path / "evidence/development/level-1"
    parent.mkdir(parents=True)
    first = {"stage": "not_started", "source": "protocol", "reason": "Registered", "evidence_refs": ["public-doc"],
             "revision": 1, "platform_run_id": None, "updated_at": "2026-01-01T10:00:00Z"}
    current = {**first, "stage": "generating", "reason": "Work started", "revision": 2, "source": "development"}
    data = {"level": 1, **current, "history": [first, current]}
    path = parent / "status.json"
    path.write_text(json.dumps(data))
    assert development_status(tmp_path, 1) == (data, False)
    path.write_text(json.dumps({**data, "revision": 3}))
    assert development_status(tmp_path, 1) == (None, True)
