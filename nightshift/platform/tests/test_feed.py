import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.platform.feed import feed_status, snapshot_root
from nightshift.platform.levels import level_router
from nightshift.platform.smoke import smoke_router

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("nightshift_evidence_feed", ROOT / "scripts/nightshift-evidence-feed.py")
feed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feed)
RUN = "00000000-0000-4000-8000-000000000022"
REL = Path(f"evidence/platform/level-2/{RUN}.json")
CAPTURE = {"schema_version": "1", "source": "platform", "level": 2, "platform_run_id": RUN,
           "team_name": "team-pipette", "device_set": "sim-1", "run_id": "test-run", "plan_version": "v1",
           "status": "completed", "verification": "passed", "events": [], "reported_result": {"value": 0.2}}


def encoded(data):
    return json.dumps(data).encode()


def test_atomic_update_serves_local_code_and_retains_verified_evidence(tmp_path):
    (tmp_path / "challenges").symlink_to(ROOT / "challenges")
    feed.publish(tmp_path, "a" * 40, {REL: encoded(CAPTURE)})
    first = snapshot_root(tmp_path)
    assert (first / "SOURCE").read_text() == "a" * 40
    development = Path("evidence/development/level-2/status.json")
    status = {"level": 2, "stage": "verified", "source": "platform", "updated_at": "2026-12-01T10:00:00Z",
              "reason": "Test fixture", "evidence_refs": ["test:captured"]}
    feed.publish(tmp_path, "b" * 40, {development: encoded(status)})
    second = snapshot_root(tmp_path)
    assert second != first and (second / REL).read_bytes() == encoded(CAPTURE)
    with pytest.raises(ValueError, match="regressed"):
        feed.publish(tmp_path, "c" * 40, {REL: encoded({**CAPTURE, "status": "running", "verification": "unverified"})})
    assert snapshot_root(tmp_path) == second
    app = FastAPI()
    app.include_router(level_router(tmp_path))
    app.include_router(smoke_router(tmp_path))
    with TestClient(app) as client:
        rows = client.get("/api/levels").json()["levels"]
        assert rows[1]["captures"][0]["verification"] == "passed"
        assert client.get(f"/api/levels/2/captures/{RUN}").json()["reported_result"] == {"value": 0.2}
        assert client.get("/api/levels/2/protocol").status_code == 200
        assert client.get("/api/platform/smoke").json() == []


def test_transport_failure_preserves_the_active_snapshot_and_redacts_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setattr(feed, "commit_sha", lambda: "d" * 40)
    monkeypatch.setattr(feed, "remote_records", lambda head, cached: {REL: encoded(CAPTURE)})
    assert feed.poll(tmp_path)["state"] == "current"
    active = snapshot_root(tmp_path)
    with patch.object(feed, "commit_sha", side_effect=OSError("private transport detail")):
        result = feed.poll(tmp_path)
    assert result["state"] == "unavailable" and result["published_commit"] == "d" * 40
    assert "private transport detail" not in str(feed_status(tmp_path))
    assert snapshot_root(tmp_path) == active


def test_rejects_another_set_and_never_fetches_unrelated_or_symlink_blobs(tmp_path):
    with pytest.raises(ValueError, match="identity"):
        feed.publish(tmp_path, "f" * 40, {REL: encoded({**CAPTURE, "device_set": "sim-2"})})
    assert snapshot_root(tmp_path) == tmp_path
    head = "b" * 40
    tree = "a" * 40
    allowed = {"name": "level-2", "type": "dir", "sha": tree}
    entries = [{"type": "blob", "mode": "100644", "path": "notes.py", "sha": "c" * 40, "size": 6},
               {"type": "blob", "mode": "120000", "path": REL.name, "sha": "c" * 40, "size": 6}]
    api = Mock(side_effect=[[{"name": "controller", "type": "dir", "sha": "c"*40}, allowed], {"tree": entries}])
    with patch.object(feed, "github", api), pytest.raises(ValueError, match="published file"):
        feed.remote_records(head, {})
    assert [c.args[0] for c in api.call_args_list] == [f"contents/evidence/platform?ref={head}", f"git/trees/{tree}"]


def test_content_addressed_source_metadata_rejects_a_modified_object(tmp_path):
    path = Path("evidence/development/objects/aa") / ("a" * 64 + ".json")
    with pytest.raises(ValueError, match="digest"):
        feed.publish(tmp_path, "a" * 40, {path: b'{"a":1}'})
    assert snapshot_root(tmp_path) == tmp_path


def test_timestamped_inventory_is_synced_as_an_immutable_separate_observation(tmp_path):
    directory = ROOT / "evidence/platform/inventory"
    file = next(directory.glob("2026-12-01T12-40-26*.json"))
    rel = file.relative_to(ROOT)
    assert feed.allowed("platform", "inventory", file.name)
    assert not feed.allowed("platform", "inventory", "latest.json")
    data = file.read_bytes()
    item = {"type": "blob", "mode": "100644", "path": file.name, "size": len(data), "sha": feed.blob_id(data)}
    tree = "a" * 40
    with patch.object(feed, "github", side_effect=[[{"name": "inventory", "type": "dir", "sha": tree}], {"tree": [item]}, []]):
        records = feed.remote_records("b" * 40, {rel: data})
    assert records == {rel: data}
    feed.publish(tmp_path, "b" * 40, records)
    changed = json.loads(data)
    changed["devices"] = []
    with pytest.raises(ValueError, match="inventory observation changed"):
        feed.publish(tmp_path, "c" * 40, {rel: encoded(changed)})
    assert feed.local_records(snapshot_root(tmp_path)) == records
