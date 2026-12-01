"""Exercise the actual A02 package boundary and A15 queue with an inert in-process transport."""
import json
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from nightshift.api.app import create_app
from nightshift.api.platform_host import ControllerHost, register_platform_review
from nightshift.controller.queue import Controller
from nightshift.events import stream_events
from nightshift.storage import SQLiteStore

# The starter workflow has its own top-level tests package in the combined suite.
case = run_path(str(Path(__file__).resolve().parents[3] / "tests/a02/test_platform_offer.py"))["case"]


@pytest.fixture
def host_client(case, tmp_path):
    api = Mock(source="platform", assignment=("fixture", "sim-1"))
    api.database = tmp_path / "designated-test-controller.sqlite3"
    api.start.return_value = str(uuid4())
    api.observe.return_value = {
        "verified_workflow": True, "status": "RUNNING", "pending_form": None, "evidence": [], "end_time": None,
    }
    api.observe_started = api.observe
    queue = Controller(api.database, api, case.binding)
    store = SQLiteStore(tmp_path / "workbench.sqlite3")
    register_platform_review(store, case.review)
    register_platform_review(store, case.review)
    server = SimpleNamespace(actor="operator", permit=True)
    identity = case.identity
    host = ControllerHost(queue, lambda actor, exp, ver: case.approval if server.permit else None,
                          lambda actor: [(identity.experiment_id, identity.plan_version)],
                          lambda actor, run, action: actor == "operator" and server.permit)
    app = create_app(store=store, controller_host=host, platform_root=tmp_path)

    @app.middleware("http")
    async def trusted_actor(request, call_next):
        if server.actor:
            request.state.nightshift_caller = server.actor
            request.state.nightshift_controller = True
        return await call_next(request)

    with TestClient(app, base_url="http://127.0.0.1:8100") as client:
        yield SimpleNamespace(api=api, queue=queue, store=store, case=case, server=server, client=client,
                              version={"plan_version": identity.plan_version}, exp="/api/experiments/experiment")
    store.close()


def offer(x, key="request", **more_headers):
    return x.client.post(x.exp + "/execute", json=x.version, headers={"Idempotency-Key": key, **more_headers})


def test_platform_preflight_rejects_spoofing_peer_and_revoked_approval(host_client):
    x = host_client
    caps = x.exp + "/platform-capability"
    x.server.actor = None
    headers = {"X-Nightshift-Controller": "true", "X-Nightshift-Caller": "operator"}
    assert x.client.get(caps, params=x.version, headers=headers).json()["state"] == "authentication_required"
    assert offer(x, **headers).status_code == 403
    x.server.actor = "peer"
    assert x.client.get(caps, params=x.version).json()["state"] == "not_approved"
    assert x.client.get("/api/platform/packages").json() == []
    assert offer(x).status_code == 403
    x.server.actor = "operator"
    assert x.client.get(caps, params=x.version).json()["package"] == x.case.identity.model_dump(mode="json")
    assert x.client.get("/api/platform/packages").json() == [x.case.identity.model_dump(mode="json")]
    x.api.assignment = ("fixture", "sim-2")
    assert x.client.get(caps, params=x.version).json()["available"] is False
    assert offer(x).status_code == 403
    x.api.assignment = ("fixture", "sim-1")
    x.server.permit = False
    assert offer(x).status_code == 403
    assert x.store.list_runs("experiment") == []
    x.api.start.assert_not_called()


def test_platform_lost_http_receipt_reuses_queue_job_and_restricts_reads(host_client):
    x = host_client
    with patch.object(x.store, "save_receipt", side_effect=RuntimeError("test client receipt loss")):
        assert offer(x).status_code == 503
    assert x.store.list_runs("experiment") == []
    accepted = offer(x)
    assert accepted.status_code == 202
    receipt = accepted.json()
    assert receipt["source"] == "platform" and receipt["status"] == "queued"
    assert offer(x).json() == receipt and offer(x, "another-browser-request").json() == receipt
    assert len(x.store.list_runs("experiment")) == 1
    assert [event.kind for event in x.queue.events(receipt["run_id"])] == ["queued"]
    x.api.start.assert_not_called()
    x.api.deploy.assert_not_called()
    run = "/api/runs/" + receipt["run_id"]
    assert x.client.get(run).json() == x.queue.get(receipt["run_id"])
    with patch("nightshift.events.stream_events", lambda read, run, cursor: stream_events(read, run, cursor, follow=False)):
        assert "id: 1" in x.client.get(run + "/events").text
    x.server.actor = "peer"
    assert x.client.get(x.exp + "/runs").json() == []
    for path in (run, run + "/context", run + "/events", run + "/report"):
        assert x.client.get(path).status_code == 403


def test_platform_operator_uncertainty_never_resends_a_lost_resume(host_client):
    x = host_client
    rid = offer(x).json()["run_id"]
    x.queue.tick()  # only this explicit test worker advances its fake transport
    form = {"form_id": "node/lot", "prompt": "Local test input", "fields_schema": {
        "type": "object", "properties": {"lot": {"type": "string"}}, "required": ["lot"]}}
    x.api.observe.return_value.update(status="PAUSED", pending_form=form)
    x.queue.tick()
    run = "/api/runs/" + rid
    assert x.client.get(run).json()["pending_form"] == form
    assert x.client.get(run + "/operator-capability").json() == {
        "run_id": rid, "available": True, "state": "ready", "form_id": "node/lot"}
    args = {"json": {"form_id": form["form_id"], "answers": {"lot": "fixture"}}, "headers": {"Idempotency-Key": "answer"}}
    url = run + "/operator-responses"
    x.server.actor = "peer"
    assert x.client.post(url, **args).status_code == 403
    assert x.client.get(run + "/operator-capability").json()["state"] == "not_authorized"
    x.api.resume.assert_not_called()
    x.server.actor = "operator"
    x.api.resume.side_effect = OSError("synthetic transport loss")
    assert x.client.post(url, **args).status_code == 503
    retry = x.client.post(url, **args)
    assert retry.status_code == 200 and retry.json()["status"] == "blocked"
    x.api.resume.assert_called_once()


def test_recording_joins_only_the_exact_authenticated_controller_receipt(host_client, tmp_path):
    x = host_client
    rid = offer(x).json()["run_id"]
    path = "/api/runs/" + rid + "/platform-recording"
    assert x.client.get(path).json() == {"run_id": rid, "platform_run_id": None, "level": None}
    x.queue.tick()
    remote = x.api.start.return_value
    pending = {"run_id": rid, "platform_run_id": remote, "level": None}
    assert x.client.get(path).json() == pending
    capture = {"schema_version": "1", "source": "platform", "platform_run_id": remote, "level": 1,
               "controller_run_id": rid, "plan_version": x.version["plan_version"], "events": [], "status": "running",
               "reported_result": None, "experiment_id": "experiment", "team_name": "fixture",
               "device_set": "sim-1", "workflow_slug": "w90-example"}
    directory = tmp_path / "evidence/platform/level-1"
    directory.mkdir(parents=True)
    other = str(uuid4())
    (directory / (other + ".json")).write_text(json.dumps({**capture, "platform_run_id": other}))
    assert x.client.get(path).json() == pending
    file = directory / (remote + ".json")
    for changed in ({"controller_run_id": "peer"}, {"plan_version": "peer"}, {"experiment_id": "peer"},
                    {"team_name": "peer"}, {"device_set": "sim-2"}, {"workflow_slug": "w91-peer"}):
        file.write_text(json.dumps({**capture, **changed}))
        assert x.client.get(path).json() == pending
    file.write_text(json.dumps(capture))
    assert x.client.get(path).json() == {**pending, "level": 1}
    x.server.actor = None
    assert x.client.get(path).status_code == 403
    x.server.actor = "peer"
    assert x.client.get(path).status_code == 403
