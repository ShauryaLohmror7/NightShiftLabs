"""Test doubles exercise the observer. No test initializes credentials or moves hardware."""
import asyncio
import copy
import importlib.util
import json
import shutil
import sqlite3
from datetime import datetime, timedelta, UTC
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.controller import joint_positions as host
from nightshift.platform import joint_positions as api

ROOT = Path(__file__).resolve().parents[3]
CAPTURE = next((ROOT/"evidence/platform/level-6").glob("*.json"))
REAL = json.loads(CAPTURE.read_bytes())
AXES = {"column":1., "elbow":2., "shoulder":3., "wrist":4., "gripper":125., "rail":-11.}
NATIVE = {k.title():v for k,v in AXES.items()}
SESSION = "78556257-ee58-4df2-afbb-7e6bf1987713"
DEVICE = {"id":"test-device","service_id":"8845f30c-7014-4630-9e5a-135e6d24a0d5",
          "display_name":"PF400 750 mm, extended reach, on rail - Sim 1"}


def seed():
    started = datetime.fromisoformat(REAL["start_time"])
    return {**{k:REAL[k] for k in ("source","team_name","device_set","platform_run_id","controller_run_id","experiment_id","plan_version","workflow_slug")},
            "session_id":SESSION, "schema_version":"1", "kind":"pf400.joint_positions", "device":DEVICE,
            "start_event_id":REAL["events"][0]["event_id"], "started_at":started.isoformat(),
            "updated_at":(started+timedelta(seconds=150)).isoformat(), "status":"observing","stale_after_ms":3000,
            "samples":[{"sequence":n,"received_at":(started+timedelta(seconds=t)).isoformat(),
                        "sensor_at":None,"joints":AXES} for n,t in enumerate([1,2,130],1)]}


def endpoint(root):
    path = root / CAPTURE.relative_to(ROOT)
    path.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(CAPTURE,path)
    app = FastAPI()
    app.include_router(api.joint_router(root))
    return TestClient(app),"/api/workcell/runs/"+REAL["platform_run_id"]+"/joint-positions"


def test_replay_join_and_append_only(tmp_path):
    root = tmp_path.resolve()
    http,url = endpoint(root)
    assert http.get(url).json() == {"sessions":[]}
    original = seed()
    host.write(original,root)
    result = http.get(url).json()["sessions"]
    assert result[0]["samples"] == original["samples"][:2]  # Third SDK frame arrived after authoritative run end.
    assert result[0]["start_event_id"] == REAL["events"][0]["event_id"]
    assert http.post(url).status_code == 405
    modified = copy.deepcopy(original)
    modified["samples"][0]["joints"]["shoulder"] += 1
    with pytest.raises(ValueError): host.write(modified,root)
    final = {**original,"status":"stream_closed"}
    host.write(final,root)
    with pytest.raises(ValueError): host.write(original,root)


@pytest.mark.parametrize("field",["start_event_id","controller_run_id","plan_version","workflow_slug"])
def test_other_attempt_never_returns_samples(tmp_path,field):
    root = tmp_path.resolve()
    http,url = endpoint(root)
    doc = seed()
    doc[field] = SESSION if field != "workflow_slug" else "w88-other"
    host.write(doc,root)
    assert http.get(url).json() == {"sessions":[]}


@pytest.mark.parametrize("field,value",[("sensor_at","2026-01-01T00:00:00Z"),("sequence",3),("joints",{"rail":2})])
def test_invalid_or_partial_frame_fails_validation(field,value):
    doc = seed()
    doc["samples"][0][field] = value
    with pytest.raises(ValueError):
        api.validate_session(json.dumps(doc).encode(),SESSION+".json")


class Frames:
    def __init__(self,frames):
        self.frames = frames
    async def __aenter__(self): return self
    async def __aexit__(self,*args): return None
    def __aiter__(self):
        async def values():
            for value in self.frames: yield value
        return values()


async def test_stream_header_rate_bound_and_loss():
    rows = []
    assert await host.receive(Frames([{},NATIVE,NATIVE]),rows,lambda:True,1) == "stream_closed"
    assert len(rows)==1 and rows[0]["joints"] == AXES and rows[0]["sensor_at"] is None
    assert await host.receive(Frames([NATIVE,{"Rail":8}]),[],lambda:True,1) == "invalid_sample"
    assert await host.receive(Frames([NATIVE]),[],lambda:False,1) == "scope_lost"
    assert await host.receive(Frames([NATIVE]),[],lambda:True,1,max_samples=1) == "sample_limit"


def test_exact_readonly_reservation(tmp_path):
    file = tmp_path/"db.sqlite3"
    doc = seed()
    with sqlite3.connect(file) as db:
        db.execute("CREATE TABLE controller_identity(singleton INTEGER,identity TEXT)")
        db.execute("INSERT INTO controller_identity VALUES(1,?)",(json.dumps(["platform","team-pipette","sim-1"]),))
        db.execute("CREATE TABLE controller_jobs(id TEXT,remote TEXT,version TEXT,experiment TEXT,slug TEXT,status TEXT,checkpoint TEXT,form TEXT)")
        db.execute("INSERT INTO controller_jobs VALUES(?,?,?,?,?,'running','RUNNING',NULL)",
                   tuple(doc[k] for k in ("controller_run_id","platform_run_id","plan_version","experiment_id","workflow_slug")))
    assert host.reserved(file,doc)
    assert not host.reserved(file,{**doc,"platform_run_id":SESSION})
    with sqlite3.connect(file) as db:
        db.execute("UPDATE controller_jobs SET status='completed',checkpoint='COMPLETED'")
    assert not host.reserved(file,doc)


@pytest.mark.parametrize("lost",[False,True])
async def test_observer_confirms_remote_after_last_sample(tmp_path,monkeypatch,lost):
    root = tmp_path.resolve()
    doc = seed()
    client = MagicMock()
    client.__aenter__.return_value = client
    client.list_devices = AsyncMock(return_value=[type("Arm",(),{"name":DEVICE["display_name"],"id":DEVICE["id"],
                                                               "server_uuids":[DEVICE["service_id"]]})()])
    arm = MagicMock()
    arm.joint_movement_controller.subscribe_joint_positions_with_rail = AsyncMock(return_value=Frames([{},NATIVE]))
    client.get_service = AsyncMock(return_value=arm)
    api_client = MagicMock()
    active = {"id":doc["platform_run_id"],"status":"RUNNING","startTime":REAL["start_time"]}
    api_client.get.side_effect = [active,{**active,"status":"COMPLETED"} if lost else active]
    monkeypatch.setattr(host,"Client",lambda:client)
    monkeypatch.setattr(host,"current_device_set",lambda:"sim-1")
    monkeypatch.setattr(host,"check_device",lambda n:DEVICE["service_id"])
    monkeypatch.setattr(host,"reserved",lambda *a:True)
    result = api.read_session(root/await host.observe(doc,None,root,api_client,10))
    assert result["status"] == ("scope_lost" if lost else "stream_closed")
    assert len(result["samples"]) == (0 if lost else 1)
    assert api_client.get.call_count == 2
    assert arm.mock_calls == [("joint_movement_controller.subscribe_joint_positions_with_rail",(),{})]


def test_feed_accepts_prefix_and_rejects_rewrites(tmp_path):
    path = ROOT/"scripts/nightshift-evidence-feed.py"
    spec = importlib.util.spec_from_file_location("feed_with_measured_axes",path)
    feed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(feed)
    doc = seed()
    rel = api.GROUP/(SESSION+".json")
    assert feed.allowed("platform","joint-positions",rel.name)
    root = tmp_path.resolve()
    feed.publish(root,"a"*40,{rel:json.dumps({**doc,"samples":doc["samples"][:1]}).encode()})
    feed.publish(root,"b"*40,{rel:json.dumps(doc).encode()})
    with pytest.raises(ValueError):
        feed.publish(root,"c"*40,{rel:json.dumps({**doc,"samples":[]}).encode()})
