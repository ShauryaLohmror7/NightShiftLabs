"""Exercise the published A01/A15 envelope using disposable producer events."""

import json
import runpy
from shutil import copytree
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.events import platform_log_event, platform_status_event
from nightshift.platform.levels import level_router


@pytest.fixture
def register(tmp_path):
    (tmp_path / "challenges").symlink_to(Path(__file__).resolve().parents[3] / "challenges")
    app = FastAPI()
    app.include_router(level_router(tmp_path))
    with TestClient(app) as client:
        yield client, tmp_path


def export(root, platform_id):
    directory = root / "evidence/platform/level-3"
    directory.mkdir(parents=True, exist_ok=True)
    result = {"observations": {"A1": 0.0}, "passed": False}
    args = ("app-" + platform_id, "v2")
    message = "RESULT " + json.dumps(result)
    events = [
        platform_log_event(*args, 1, platform_id, {"id": "result", "loggedAt": "2026-01-01T04:05:07.5Z",
                                                   "message": message}, public_message=message),
        platform_status_event(*args, 2, platform_id, {"status": "COMPLETED", "statusSince": "2026-01-01T04:05:10Z"}),
    ]
    doc = {"schema_version": "1", "level": 3, "source": "platform", "platform_run_id": platform_id,
           "run_id": args[0], "plan_version": args[1], "status": "completed", "verification": "unverified",
           "events": [e.model_dump(mode="json") for e in events], "reported_result": result}
    path = directory / (platform_id + ".json")
    path.write_text(json.dumps(doc))
    return path, doc


def test_capture_round_trip_through_both_register_endpoints(register):
    client, root = register
    path, source = export(root, "fixture-z")
    preceding, old = export(root, "fixture-a")
    preceding.write_text(json.dumps(old | {"events": [], "status": "failed", "reported_result": None}))
    row = client.get("/api/levels").json()["levels"][2]
    assert [r["platform_run_id"] for r in row["captures"]] == [path.stem, preceding.stem]
    recorded, failed = row["captures"]
    assert row["unreadable_captures"] == 0 and row["development"] is None
    assert recorded["event_count"] == 2 and recorded["has_result"]
    assert failed["event_window"]["span_s"] is None and not failed["has_result"]
    detail = client.get("/api/levels/3/captures/" + path.stem).json()
    for key in ("events", "reported_result", "status", "verification", "run_id", "platform_run_id", "plan_version"):
        assert detail[key] == source[key]
    assert detail["event_window"] == recorded["event_window"] == {
        "earliest_at": "2026-01-01T04:05:07.500000+00:00", "latest_at": "2026-01-01T04:05:10+00:00", "span_s": 2.5,
    }
    assert "events" not in recorded and "reported_result" not in recorded


def test_development_verification_does_not_create_platform_attempt(register):
    client, root = register
    directory = root / "evidence/development/level-5"
    directory.mkdir(parents=True)
    record = {"level": 5, "stage": "verified", "source": "local_mock", "reason": "Local check only",
              "updated_at": "2026-01-02T03:04:05Z", "evidence_refs": ["local-test"]}
    (directory / "status.json").write_text(json.dumps(record))
    row = client.get("/api/levels").json()["levels"][4]
    assert row["development"] == record and row["captures"] == [] and not row["unreadable_development"]
    (directory / "status.json").write_text("{")
    row = client.get("/api/levels").json()["levels"][4]
    assert row["development"] is None and row["unreadable_development"]


@pytest.mark.parametrize("change", [
    lambda d: d["events"][0].update(run_id="other"),
    lambda d: d["events"][0]["payload"].update(sdk_run_id="other"),
    lambda d: d["events"][0].update(sequence=2),
    lambda d: d["events"][0].update(source="local_mock"),
    lambda d: d.update(reported_result={"observation": float("nan")}),
    lambda d: d.update(reported_result=None, verification="passed"),
    lambda d: d.update(events=None, timeline=[]),
])
def test_bad_exports_do_not_become_attempts_or_expose_raw_content(register, change):
    client, root = register
    path, doc = export(root, "fixture-only")
    change(doc)
    path.write_text(json.dumps(doc))
    response = client.get("/api/levels/3/captures/" + path.stem)
    assert response.status_code == 422 and "events" not in response.json()
    row = client.get("/api/levels").json()["levels"][2]
    assert not row["captures"] and row["unreadable_captures"] == 1


def test_protocols_remain_verbatim_and_unseen_request_unavailable(register):
    client, root = register
    for level in range(1, 8):
        doc = client.get(f"/api/levels/{level}/protocol").json()
        assert doc["protocol_text"].encode() == (root / "challenges" / doc["filename"]).read_bytes()
    assert client.get("/api/levels/8/protocol").status_code == 404


def test_terminal_checkpoint_preserves_actual_end_not_observation_timestamp(register):
    client, root = register
    path, doc = export(root, "fixture-terminal")
    event = doc["events"][1]
    end = "2026-01-01T04:05:08Z"
    event.update(kind="COMPLETED", payload={"end_time": end, "pending_form": None})
    path.write_text(json.dumps(doc))
    detail = client.get("/api/levels/3/captures/" + path.stem).json()
    assert detail["end_time"] == end
    assert detail["event_window"]["latest_at"] != end


def test_published_a15_exporter_to_http(register):
    """Run on the integrated tree with A15's real producer and temporary SQLite builder."""
    pytest.importorskip("nightshift.controller.export", reason="A15 producer required for the cross-branch gate")
    client, root = register
    builder = runpy.run_path(str(Path(__file__).resolve().parents[3] / "tests/a15/test_export.py"))
    # The fixture producer copies one public protocol into its own temporary root.
    (root / "challenges").unlink()
    records = builder["Records"](root)
    copytree(Path(__file__).resolve().parents[3] / "challenges", root / "challenges", dirs_exist_ok=True)
    records.event("queued")
    records.observed()
    records.event("platform_log", {"id": "ignored", "message": "private log omitted"})
    line = 'RESULT {"mean": 0.0, "passed": false}'
    records.event("reported_result", {"log_id": "result", "message": line, "result": json.loads(line[7:])})
    records.event("COMPLETED", {"start_time": "2026-01-01T04:05:06Z", "end_time": "2026-01-01T04:05:08.5Z"})
    path = records.publish()
    producer = json.loads(path.read_text())
    response = client.get("/api/levels/1/captures/" + path.stem)
    assert response.status_code == 200
    view = response.json()
    assert view["reported_result"] == producer["reported_result"] == {"mean": 0.0, "passed": False}
    assert view["original_result_line"] == producer["original_result_line"] == line
    assert view["timeline"] == producer["timeline"]
    assert view["start_time"] == producer["start_time"] and view["end_time"] == producer["end_time"]
    assert view["duration_s"] == 2.5
    assert view["status"] == "completed" and view["verification"] == "unverified"
    assert view["run_id"] == producer.get("run_id") and view["plan_version"] == producer.get("plan_version")
    assert "private log omitted" not in response.text
    summary = client.get("/api/levels").json()["levels"][0]["captures"][0]
    assert summary["event_count"] == len(view["events"] or view["timeline"])
    assert "original_result_line" not in summary and "timeline" not in summary

    # A producer may additionally attach canonical events from the same observation.
    canonical = platform_status_event(builder["JOB"], "v1", 9, path.stem,
                                      {"status": "COMPLETED", "statusSince": producer["end_time"]})
    combined = producer | {"run_id": builder["JOB"], "plan_version": "v1", "status": "completed",
                           "verification": "unverified", "events": [canonical.model_dump(mode="json")]}
    path.write_text(json.dumps(combined))
    both = client.get("/api/levels/1/captures/" + path.stem).json()
    assert both["events"] == combined["events"] and both["timeline"] == producer["timeline"]


def test_canonical_events_keep_gaps_and_original_sequences(register):
    client, root = register
    path, data = export(root, "fixture-gap")
    data["events"][0]["sequence"] = 3
    data["events"][1]["sequence"] = 8
    path.write_text(json.dumps(data))
    detail = client.get("/api/levels/3/captures/" + path.stem)
    assert detail.status_code == 200 and detail.json()["events"] == data["events"]
