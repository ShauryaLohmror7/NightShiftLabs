import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.platform.levels import level_router


def test_catalog_separates_packages_completed_recordings_and_missing_evidence(tmp_path):
    root = Path(__file__).resolve().parents[3]
    (tmp_path / "challenges").symlink_to(root / "challenges")
    copied = tmp_path / "w02-example"
    copied.mkdir()
    (copied / "pyproject.toml").write_text('[tool.unitelabs.workflow]\ndisplay_name="Level 1"')
    capture_dir = tmp_path / "evidence/platform/level-1"
    capture_dir.mkdir(parents=True)
    data = {"schema_version": "1", "level": 1, "source": "platform", "platform_run_id": "test-run",
            "run_id": "local-test", "plan_version": "v1", "status": "COMPLETED", "events": [],
            "reported_result": None, "verification": "unverified"}
    path = capture_dir / "test-run.json"
    path.write_text(json.dumps(data))
    app = FastAPI()
    app.include_router(level_router(tmp_path))
    with TestClient(app) as client:
        rows = client.get("/api/levels").json()["levels"]
        assert len(rows) == 8
        assert rows[0]["workflows"] == ["w02-example"]
        assert rows[0]["captures"][0]["status"] == "completed"
        assert rows[0]["captures"][0]["verification"] == "unverified"
        assert all(not row["captures"] for row in rows[1:])
        assert client.get("/api/levels/1/captures/test-run").status_code == 200
        path.write_text(json.dumps({**data, "source": "local_mock"}))
        assert client.get("/api/levels/1/captures/test-run").status_code == 422
        first = client.get("/api/levels").json()["levels"][0]
        assert first["captures"] == [] and first["unreadable_captures"] == 1
        assert client.get("/api/levels/5/captures/test-run").status_code == 404
