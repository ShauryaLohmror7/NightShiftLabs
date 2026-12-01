import json
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.api.errors import register_errors
from nightshift.evidence.archive import json_bytes
from nightshift.platform.practice import FILE, practice_router

ROOT = Path(__file__).resolve().parents[3]
ID = "f97cf6ff-f3da-4262-91fa-360f9eee2223"


def client(root):
    app = FastAPI()
    register_errors(app)
    app.include_router(practice_router(root))
    return TestClient(app)


def test_published_practice():
    api = client(ROOT)
    assert api.get("/api/practices").json()[0]["practice_run_id"] == ID
    response = api.get("/api/practices/" + ID)
    assert response.status_code == 200
    data = response.json()
    assert data["report"]["result"] == {"mean": 0.00485, "readings": {"A2": 0.0002, "H11": 0.0095}}
    assert [v["result"]["status"] for v in data["validations"]] == ["failed", "passed", "passed"]
    assert data["report"]["run_id"] == data["execution"]["run_id"] != data["rehearsal"]["run_id"]
    assert data["metrics"]["tokens_used"] == 11503
    assert len(data["stress"]["scenarios"]) == 5
    assert len(data["trial_events"]) == 11
    assert len(data["recovery"]) == 5
    assert "files" not in response.text and len(data["stages"]) == 18
    assert api.get("/api/practices/other").status_code == 404


@pytest.mark.parametrize("damage", ["digest", "plan_version", "result_identity", "trial_identity", "provenance"])
def test_corrupt_rows_fail_closed(tmp_path, damage):
    record = json.loads((ROOT / FILE).read_bytes())
    kind = {"digest":"metrics", "plan_version":"plan_revision", "result_identity":"scientific_verification",
            "trial_identity":"fault_trials", "provenance":"model_requests"}[damage]
    row = next(r for r in record["records"] if r["kind"] == kind)
    if damage == "digest":
        row["sha256"] = "0"*64
    elif damage == "provenance":
        row["source"] = "platform"
    else:
        if damage == "plan_version":
            row["data"]["reason"] += " changed"
        elif damage == "trial_identity":
            scenarios = row["data"]["response"]["scenarios"]
            scenarios[0]["evidence_ids"] = scenarios[1]["evidence_ids"]
        else:
            row["data"]["run_id"] = "another-run"
        row["sha256"] = sha256(json_bytes(row["data"])).hexdigest()
    dest = tmp_path.resolve() / FILE
    dest.parent.mkdir(parents=True)
    dest.write_text(json.dumps(record))
    response = client(tmp_path.resolve()).get("/api/practices/" + ID)
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_recording"


def test_empty_repository_has_no_recordings(tmp_path):
    api = client(tmp_path.resolve())
    assert api.get("/api/practices").json() == []
    assert api.get("/api/practices/" + ID).status_code == 404
