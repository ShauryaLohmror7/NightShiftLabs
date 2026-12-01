import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.platform.inventory import read_inventory
from nightshift.platform.smoke import smoke_router

ROOT = Path(__file__).resolve().parents[3]
PUBLISHED = next((ROOT / "evidence/platform/inventory").glob("2026-12-01T12-40-26*.json"))


def client(root):
    app = FastAPI()
    app.include_router(smoke_router(root))
    return TestClient(app)


def test_published_inventory_uses_only_readonly_evidence_and_selects_the_latest_utc_observation(tmp_path):
    api = client(tmp_path)
    assert api.get("/api/platform/inventory").json() == {"inventory": None, "history": []}
    directory = tmp_path / "evidence/platform/inventory"
    directory.mkdir(parents=True)
    actual = read_inventory(PUBLISHED)
    earlier = {**actual, "observed_at": "2026-12-01T10:00:00+00:00", "devices": []}
    (directory / "2026-12-01T10-00-00+00-00.json").write_text(json.dumps(earlier))
    (directory / PUBLISHED.name).write_bytes(PUBLISHED.read_bytes())
    response = api.get("/api/platform/inventory")
    assert response.status_code == 200 and response.json()["inventory"] == actual
    assert response.json()["history"] == [{"observed_at": earlier["observed_at"], "total": 0, "available": 0, "failures": []}]
    rows = [(d["display_name"], s) for d in actual["devices"] for s in d["services"]]
    assert sum(s["status"] == "available" for _, s in rows) == 5
    failed = [(name, s["error_type"]) for name, s in rows if s["status"] == "lookup_failed"]
    assert failed == [("PF400 750 mm, extended reach, on rail - Sim 1", "ExecutionError")]
    assert api.post("/api/platform/inventory").status_code == 405


@pytest.mark.parametrize("change", ["wrong_set", "message", "date", "oversize", "link"])
def test_inventory_rejects_bad_attribution_and_never_relays_unverified_fields(tmp_path, change):
    directory = tmp_path / "evidence/platform/inventory"
    directory.mkdir(parents=True)
    file = directory / PUBLISHED.name
    doc = json.loads(PUBLISHED.read_bytes())
    if change == "wrong_set":
        doc["devices"][0]["display_name"] = "Reader - Sim 2"
    elif change == "message":
        doc["devices"][0]["services"][0]["message"] = "private-error-detail"
    elif change == "date":
        doc["observed_at"] = "2026-12-01T10:00:00+00:00"
    if change == "oversize":
        file.write_bytes(b" " * (64 * 1024 + 1))
    elif change == "link":
        file.symlink_to(PUBLISHED)
    else:
        file.write_text(json.dumps(doc))
    response = client(tmp_path).get("/api/platform/inventory")
    assert response.status_code == 503 and "private-error-detail" not in response.text
