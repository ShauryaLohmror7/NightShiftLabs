"""Exercise only an SDK double and temporary evidence files. No device I/O."""
import importlib.util
import json
from datetime import datetime, UTC as timezone_utc
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.controller import teach_points as host
from nightshift.platform import teach_points as api


def client(root):
    app = FastAPI()
    app.include_router(api.target_router(root))
    return TestClient(app)


@pytest.fixture
def sdk(monkeypatch):
    device = SimpleNamespace(id="device-id", name=api.arm_name("sim-1"), server_uuids=["15a92da5-b2c2-42de-be8e-28fa066c475c"])
    other = SimpleNamespace(id="other", name=api.arm_name("sim-10"), server_uuids=["other"])
    point = SimpleNamespace(id="point-id", device_id=device.id, name="NEST_INFINITE 200 PRO - SIM 1 - CARRIER",
                            kind="NEST", origin="TAUGHT", joints=dict(column=10, shoulder=1, elbow=20, wrist=3,rail=2,gripper=124),
                            updated_at=datetime(2026,1,1,tzinfo=timezone_utc), created_at=None)
    mock = MagicMock()
    mock.__aenter__.return_value = mock
    mock.list_devices = AsyncMock(return_value=[other,device])
    mock.list_teach_points = AsyncMock(return_value=[point])
    check = MagicMock(return_value=device.server_uuids[0])
    monkeypatch.setattr(host,"Client",lambda:mock)
    monkeypatch.setattr(host,"check_device",check)
    monkeypatch.setattr(host,"current_device_set",lambda:"sim-1")
    monkeypatch.setenv("TEAM_NAME","team-pipette")
    return mock,check,device,point


async def test_scope_and_read_only_projection(sdk,tmp_path):
    mock,check,device,point = sdk
    record = await host.assigned_targets("team-pipette","sim-1")
    mock.list_teach_points.assert_awaited_once_with(device.id,auto=True)
    check.assert_called_once_with(device.name)
    mock.get_service.assert_not_called()
    assert record["points"][0]["station"] == "READER"
    assert record["points"][0]["joints"] == point.joints
    assert record["points"][0]["updated_at"] == "2026-01-01T00:00:00+00:00"
    assert "run_id" not in record
    assert record["device"]["id"] == device.id
    root = tmp_path.resolve()
    http = client(root)
    assert http.get("/api/workcell/teach-points").json() == {"snapshot":None}
    path = host.write_snapshot(root,record)
    assert host.write_snapshot(root,record) == path
    assert path.stem == record["snapshot_sha256"]
    assert http.get("/api/workcell/teach-points").json() == {"snapshot":record}
    assert http.get("/api/workcell/teach-points/"+path.stem).json() == record
    assert http.get("/api/workcell/teach-points/"+"0"*64).status_code == 404
    assert http.post("/api/workcell/teach-points").status_code == 405


async def test_prior_inventory_uses_observer_start_and_matched_ids(sdk,tmp_path):
    record = await host.assigned_targets("team-pipette","sim-1")
    root = tmp_path.resolve()
    route = "/api/workcell/teach-points"
    http = client(root)
    def write(at):
        doc = {**record,"observed_at":at}
        doc["snapshot_sha256"] = api.content_id({k:v for k,v in doc.items() if k != "snapshot_sha256"})
        host.write_snapshot(root,doc)
        return doc
    early = write("2026-12-01T13:24:36.903629+00:00")
    later = write("2026-12-01T13:48:00+00:00")
    query = {"at":"2026-12-01T13:40:00Z","device_id":record["device"]["id"],"service_id":record["device"]["service_id"]}
    assert http.get(route,params=query).json() == {"snapshot":early}
    assert http.get(route).json() == {"snapshot":later}
    assert http.get(route,params={**query,"at":"2026-12-01T13:24:36.903628Z"}).json() == {"snapshot":None}
    assert http.get(route,params={**query,"device_id":"other"}).json() == {"snapshot":None}
    assert http.get(route,params={**query,"service_id":"other"}).json() == {"snapshot":None}
    assert http.get(route,params={**query,"at":"2026-12-01T13:40:00"}).status_code == 422


async def test_wrong_device_scope_never_opens_other_points(sdk):
    mock,_,device,point = sdk
    with pytest.raises(PermissionError):
        await host.assigned_targets("team-pipette","sim-2")
    mock.list_devices.assert_not_called()
    mock.list_devices.return_value = [device,device]
    with pytest.raises(ValueError):
        await host.assigned_targets("team-pipette","sim-1")
    mock.list_teach_points.assert_not_called()
    mock.list_devices.return_value = [device]
    point.device_id = "other"
    with pytest.raises(ValueError):
        await host.assigned_targets("team-pipette","sim-1")


@pytest.mark.parametrize("damage",["digest","unscoped","string_axis","duplicate","extra","station","source","zone"])
async def test_corrupt_projection_fails_closed(sdk,tmp_path,damage):
    doc = await host.assigned_targets("team-pipette","sim-1")
    p = doc["points"][0]
    if damage in {"digest","string_axis"}:
        p["joints"]["shoulder"] = "23" if damage == "string_axis" else 23
    elif damage == "unscoped": doc["device"]["display_name"] = api.arm_name("sim-2")
    elif damage == "duplicate": doc["points"].append(p)
    elif damage == "extra": p["controller_note"] = "private note"
    elif damage == "station": p["station"] = "BIOSHAKE"
    elif damage == "source": doc["source"] = "local_mock"
    elif damage == "zone": doc["observed_at"] = "2026-01-01T00:00:00"
    if damage != "digest":
        doc["snapshot_sha256"] = api.content_id({k:v for k,v in doc.items() if k != "snapshot_sha256"})
    root = tmp_path.resolve()
    directory = root / api.DIRECTORY
    directory.mkdir(parents=True)
    (directory / (doc["snapshot_sha256"]+".json")).write_text(json.dumps(doc))
    response = client(root).get("/api/workcell/teach-points")
    assert response.status_code == 503
    assert "private note" not in response.text


async def test_feed_validates_snapshot_and_keeps_pinned_target(sdk,tmp_path):
    file = Path(__file__).resolve().parents[3] / "scripts/nightshift-evidence-feed.py"
    spec = importlib.util.spec_from_file_location("feed_with_targets",file)
    feed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(feed)
    doc = await host.assigned_targets("team-pipette","sim-1")
    root = tmp_path.resolve()
    rel = api.DIRECTORY / (doc["snapshot_sha256"]+".json")
    assert feed.allowed("platform","teach-points",rel.name)
    assert not feed.allowed("platform","teach-points","latest.json")
    feed.publish(root,"a"*40,{rel:json.dumps(doc).encode()})
    http = client(root)
    assert http.get("/api/workcell/teach-points").json()["snapshot"] == doc
    doc["observed_at"] = "2026-01-01T00:00:00+00:00"
    with pytest.raises(ValueError):
        feed.publish(root,"b"*40,{rel:json.dumps(doc).encode()})
    assert http.get("/api/workcell/teach-points/"+rel.stem).status_code == 200
