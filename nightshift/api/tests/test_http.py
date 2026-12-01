"""Contract tests on the B04 database, with explicitly local service doubles."""

import json
import runpy
import sqlite3
import sys
from types import ModuleType
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import repeat
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from nightshift.api.app import create_app
from nightshift.api.foundation import CONTRACT_ROOT
from nightshift.api.models import ScenarioOutcome, StressResult
from nightshift.api.services import Services, installed_services
from nightshift.contracts import (
    ErrorEnvelope, ExecutionEvent, ExperimentResult, ExperimentSpec, FaultScenario, Schedule,
    ValidationResult, WorkflowPlan,
)
from nightshift.storage import NotFound, SQLiteStore

BASE = "http://127.0.0.1:8100"
KEY = {"Idempotency-Key": "local-request"}
VERSION = {"plan_version": "v1"}
FORM = {
    "form_id": "occupancy-1", "prompt": "Is the carrier empty?",
    "fields_schema": {"type": "object", "required": ["empty"], "additionalProperties": False,
                      "properties": {"empty": {"type": "boolean"}}},
}


def fixture(model):
    return model.model_validate_json((CONTRACT_ROOT / "fixtures" / f"{model.__name__}.json").read_bytes())


@pytest.fixture
def store(tmp_path):
    store = SQLiteStore(tmp_path / "test.sqlite3")
    yield store
    store.close()


@pytest.fixture
def services():
    def extract(experiment_id, protocol_text):
        original = fixture(ExperimentSpec)
        assert protocol_text == original.protocol_text
        return original.model_copy(update={"experiment_id": experiment_id})

    def plan(spec, previous, reason):
        original = fixture(WorkflowPlan)
        return original.model_copy(update={
            "experiment_id": spec.experiment_id, "parent_version": previous.plan_version if previous else None,
            "plan_version": "v2" if previous else "v1", "reason": reason or original.reason,
        })

    def stress(spec, plan):
        return StressResult(plan_version=plan.plan_version, source="local_mock", scenarios=(
            ScenarioOutcome(scenario=fixture(FaultScenario), outcome="blocked", evidence_ids=()),))

    def pause(store, run_id, plan):
        store.update_run(run_id, "awaiting_operator", FORM)

    return Services(extract_spec=extract, plan=plan, validate=lambda *_: fixture(ValidationResult),
                    stress_test=stress, schedule=lambda *_: fixture(Schedule), start_mock=Mock(side_effect=pause),
                    respond_mock=Mock(side_effect=lambda s, r, f, a: s.update_run(r, "running")))


@pytest.fixture
def client(store, services):
    with TestClient(create_app(store=store, services=services, platform_services=services), base_url=BASE) as client:
        yield client


def experiment(client, mode="local_mock"):
    body = {"protocol_text": fixture(ExperimentSpec).protocol_text, "mode": mode}
    response = client.post("/api/experiments", json=body)
    assert response.status_code == 201
    assert response.json() == {**body, "experiment_id": response.json()["experiment_id"]}
    return "/api/experiments/" + response.json()["experiment_id"]


def start_run(client):
    exp = experiment(client)
    assert client.post(exp + "/plan", json={}).status_code == 201
    receipt = client.post(exp + "/execute", headers=KEY, json=VERSION)
    assert receipt.status_code == 202
    return exp, "/api/runs/" + receipt.json()["run_id"], receipt.json()


def problem(response, status):
    assert response.status_code == status, response.text
    return ErrorEnvelope.model_validate_json(response.content)


def test_all_routes_and_immutable_revisions(client):
    exp = experiment(client)
    assert client.get(exp).json()["spec"] is None
    plan = client.post(exp + "/plan", json={})
    assert plan.status_code == 201
    initial = WorkflowPlan.model_validate_json(plan.content)
    assert ExperimentSpec.model_validate_json(json.dumps(client.get(exp).json()["spec"])).experiment_id == initial.experiment_id
    verdict = client.post(exp + "/validate", json=VERSION)
    assert verdict.status_code == 200 and ValidationResult.model_validate_json(verdict.content).status == "blocked"
    stress = client.post(exp + "/stress-test", json=VERSION)
    assert StressResult.model_validate_json(stress.content).source == "local_mock"
    timeline = client.get(exp + "/schedule", params=VERSION)
    assert Schedule.model_validate_json(timeline.content) == fixture(Schedule)
    revision = {"parent_version": "v1", "reason": "Review the stale occupancy reading"}
    assert client.post(exp + "/plan", json=revision).status_code == 201
    versions = client.get(exp + "/versions").json()["versions"]
    assert [p["plan_version"] for p in versions] == ["v1", "v2"]
    assert versions[0] == plan.json() and versions[1]["reason"] == revision["reason"]
    problem(client.post(exp + "/plan", json=revision), 409)
    problem(client.post(exp + "/execute", json=VERSION, headers=KEY), 409)


@pytest.mark.parametrize("body", [
    {}, {"mode": "local_mock", "protocol_text": "  "}, {"mode": "fixture", "protocol_text": "read"},
    {"mode": "platform", "protocol_text": "read", "controller": True},
])
def test_bad_creation(client, body):
    problem(client.post("/api/experiments", json=body), 422)


def test_bad_revision_and_version_requests(client):
    exp = experiment(client)
    for body in ({"reason": "retry"}, {"parent_version": None, "reason": None}, {"parent_version": "v1"}):
        problem(client.post(exp + "/plan", json=body), 422)
    problem(client.get(exp + "/schedule"), 422)
    problem(client.post(exp + "/validate", json=VERSION), 409)
    problem(client.post(exp + "/execute", json=VERSION), 422)
    problem(client.get("/api/runs/missing"), 404)
    problem(client.get("/api/experiments/missing/versions"), 404)


def test_execute_retry_even_after_new_revision_and_restart(tmp_path, services):
    path = tmp_path / "restart.sqlite3"
    with TestClient(create_app(db_path=path, services=services), base_url=BASE) as client:
        exp, run, receipt = start_run(client)
        client.post(exp + "/plan", json={"parent_version": "v1", "reason": "A later revision"})
    with TestClient(create_app(db_path=path, services=services), base_url=BASE) as client:
        assert client.get(run).json()["pending_form"] == FORM
        assert client.post(exp + "/execute", json=VERSION, headers=KEY).json() == receipt
        problem(client.post(exp + "/execute", json={"plan_version": "v2"}, headers=KEY), 409)
        problem(client.get(run + "/report"), 409)
    assert services.start_mock.call_count == 1


def test_platform_authorization_and_local_isolation(client, services, store):
    exp = experiment(client, "platform")
    assert client.post(exp + "/plan", json={}).status_code == 201
    forged = {**KEY, "Authorization": "Bearer made-up", "X-Nightshift-Controller": "true"}
    problem(client.post(exp + "/execute", json=VERSION, headers=forged), 403)
    store.create_run("external", exp.split("/")[-1], "v1", "platform")
    store.update_run("external", "awaiting_operator", FORM)
    response = client.post("/api/runs/external/operator-responses", headers=forged,
                           json={"form_id": FORM["form_id"], "answers": {"empty": True}})
    problem(response, 403)
    exp = experiment(client)
    problem(client.post(exp + "/execute", headers=KEY, json={**VERSION, "source": "platform"}), 422)
    assert services.start_mock.call_count == services.respond_mock.call_count == 0


def test_controller_requires_queue_even_with_trusted_identity(store, services):
    app = create_app(store=store, services=services)

    @app.middleware("http")
    async def identify_controller(request, call_next):
        request.state.nightshift_caller = "controller"
        request.state.nightshift_controller = True
        return await call_next(request)

    with TestClient(app, base_url=BASE) as client:
        exp = experiment(client, "platform")
        problem(client.post(exp + "/execute", headers=KEY, json=VERSION), 503)
        assert services.start_mock.call_count == 0


def test_server_binds_to_loopback_only():
    with patch("uvicorn.run") as serve:
        runpy.run_module("nightshift.api.__main__", run_name="__main__")
    serve.assert_called_once_with("nightshift.api.app:app", host="127.0.0.1", port=8100, proxy_headers=False)


def test_receipt_scope_includes_trusted_caller_and_resource(store, services):
    def workbench(principal):
        app = create_app(store=store, services=services)

        @app.middleware("http")
        async def identify(request, call_next):
            request.state.nightshift_caller = principal
            return await call_next(request)

        return TestClient(app, base_url=BASE)

    with workbench("bench-a") as a, workbench("bench-b") as b:
        exp, _, first = start_run(a)
        url = exp + "/execute"
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: b.post(url, headers=KEY, json=VERSION), range(4)))
        assert all(r.status_code == 202 and r.json() == replies[0].json() for r in replies)
        assert replies[0].json()["run_id"] != first["run_id"]
        forged = {**KEY, "X-Nightshift-Caller": "bench-b"}
        assert a.post(url, headers=forged, json=VERSION).json() == first
        _, _, another = start_run(a)
        assert another["run_id"] != first["run_id"]
        assert services.start_mock.call_count == 3


def test_form_validation_and_one_time_acceptance(client, services):
    _, run, _ = start_run(client)
    url = run + "/operator-responses"
    answers = {"form_id": FORM["form_id"], "answers": {"empty": False}}
    for invalid in ({}, {"empty": "false"}, {"empty": True, "extra": 0}):
        problem(client.post(url, headers=KEY, json={**answers, "answers": invalid}), 422)
    problem(client.post(url, headers=KEY, json={**answers, "form_id": "old"}), 409)
    assert client.get(run).json()["pending_form"] == FORM
    assert services.respond_mock.call_count == 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda key: client.post(url, headers=key, json=answers), repeat(KEY, 4)))
    assert all(r.status_code == 200 and r.json() == replies[0].json() for r in replies)
    assert replies[0].json()["pending_form"] is None
    assert services.respond_mock.call_count == 1
    assert services.respond_mock.call_args.args[-1] == {"empty": False}
    problem(client.post(url, headers=KEY, json={**answers, "answers": {"empty": True}}), 409)
    problem(client.post(url, headers={"Idempotency-Key": "another-key"}, json=answers), 409)


def test_report_and_sse_use_stored_evidence(client, store):
    from nightshift.events import stream_events

    exp, run, receipt = start_run(client)
    run_id = receipt["run_id"]
    event = fixture(ExecutionEvent).model_copy(update={"run_id": run_id})
    store.append_event(event)
    store.append_event(event.model_copy(update={"event_id": "second", "sequence": 2}))
    result = fixture(ExperimentResult).model_copy(update={"run_id": run_id, "experiment_id": exp.split("/")[-1]})
    store.update_run(run_id, result.run_status)
    store.save_report(result)
    assert ExperimentResult.model_validate_json(client.get(run + "/report").content) == result
    for bad in ("-1", "3.5"):
        problem(client.get(run + "/events", headers={"Last-Event-ID": bad}), 422)
    # End the test subscription after draining available events.
    with patch("nightshift.events.stream_events", lambda read, run, cursor: stream_events(read, run, cursor, follow=False)):
        stream = client.get(run + "/events?after=0", headers={"Last-Event-ID": "1"})
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert stream.text.startswith("id: 2\ndata: ") and stream.text.count("data: ") == 1


def test_no_credentials_or_validation_echo(client, monkeypatch):
    secret = "demo-secret-material-should-stay-server-side"
    monkeypatch.setenv("CLIENT_SECRET", secret)
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    response = client.post("/api/experiments", json={"protocol_text": "read", "mode": "platform", "secret": secret})
    problem(response, 422)
    exp = experiment(client)
    for response in (response, client.get(exp), client.get("/api/openapi.json"), client.get("/api/fixtures")):
        assert secret not in response.text and secret not in str(response.headers)
    for headers in ({"Origin": "https://external.example"}, {"Origin": "http://localhost:9000"},
                    {"Host": "external.example"}, {"Sec-Fetch-Site": "cross-site"}):
        problem(client.get(exp, headers=headers), 403)
    assert client.get(exp, headers={"Origin": "http://localhost:3000"}).status_code == 200


def test_failed_dispatch_rolls_back(store, services):
    attempted_runs = []

    def fail(store, run_id, plan):
        attempted_runs.append(run_id)
        store.update_run(run_id, "awaiting_operator", FORM)
        raise RuntimeError("private diagnostic")

    app = create_app(store=store, services=replace(services, start_mock=fail))
    with TestClient(app, base_url=BASE, raise_server_exceptions=False) as client:
        exp = experiment(client)
        client.post(exp + "/plan", json={})
        response = client.post(exp + "/execute", headers=KEY, json=VERSION)
        problem(response, 503)
        assert "private diagnostic" not in response.text
        with pytest.raises(NotFound):
            store.get_run(attempted_runs[0])
    with TestClient(create_app(store=store, services=services), base_url=BASE) as client:
        assert client.post(exp + "/execute", headers=KEY, json=VERSION).status_code == 202


def test_missing_dependencies_and_mismatched_results(store, services):
    with TestClient(create_app(store=store, services=Services()), base_url=BASE) as client:
        exp = experiment(client)
        problem(client.post(exp + "/plan", json={}), 503)
        assert client.get(exp + "/versions").json() == {"versions": []}
    with TestClient(create_app(store=store, services=services), base_url=BASE) as client:
        assert client.post(exp + "/plan", json={}).status_code == 201
        assert client.post(exp + "/plan", json={"parent_version": "v1", "reason": "Check evidence"}).status_code == 201
        problem(client.post(exp + "/validate", json={"plan_version": "v2"}), 503)


def test_workspace_index_and_revision_evidence_survive_restart(tmp_path, services):
    path = tmp_path / "workspace.sqlite3"
    with TestClient(create_app(db_path=path, services=services), base_url=BASE) as client:
        exp, run, receipt = start_run(client)
        other = client.post("/api/experiments", json={"protocol_text": "# Second experiment\nTwo lines",
                                                       "mode": "platform"}).json()["experiment_id"]
        eid = exp.split("/")[-1]
        index = client.get("/api/experiments", headers={"Origin": "http://127.0.0.1:3100"}).json()
        assert [row["experiment_id"] for row in index] == [other, eid]
        assert index[0] == {"experiment_id": other, "title": "Second experiment", "mode": "platform"}
        assert client.get(run + "/context").json() == {"experiment_id": eid, **receipt}
        assert client.get(run + "/platform-recording").json() == {
            "run_id": receipt["run_id"], "platform_run_id": None, "level": None}

        assert client.get(exp + "/runs").json() == [receipt]
        assert client.get(f"/api/experiments/{other}/runs").json() == []
        assert client.get(exp + "/evaluations").json() == []
        recorded = [
            ("validation", client.post(exp + "/validate", json=VERSION).json()),
            ("stress_test", client.post(exp + "/stress-test", json=VERSION).json()),
            ("schedule", client.get(exp + "/schedule", params=VERSION).json()),
            ("validation", client.post(exp + "/validate", json=VERSION).json()),
        ]

    with TestClient(create_app(db_path=path, services=Services()), base_url=BASE) as client:
        items = client.get(exp + "/evaluations", params=VERSION).json()
        assert [(row["kind"], row["result"]) for row in items] == recorded
        ids = [row["evaluation_id"] for row in items]
        assert ids == sorted(set(ids)) and len(ids) == 4
        assert all(row["recorded_at"].endswith("Z") and row["experiment_id"] == eid for row in items)
        assert client.get(exp + "/evaluations", params={"plan_version": "v2"}).json() == []
        assert client.get(f"/api/experiments/{other}/evaluations").json() == []
        with closing(sqlite3.connect(path)) as db:
            for statement in ("DELETE FROM evaluations", "UPDATE evaluations SET kind='schedule'"):
                with pytest.raises(sqlite3.IntegrityError, match="immutable record"):
                    db.execute(statement)
        for url in ("/api/experiments/absent/runs", "/api/experiments/absent/evaluations", "/api/runs/none/context"):
            problem(client.get(url), 404)


def test_platform_experiment_never_uses_local_bindings(store, services):
    with TestClient(create_app(store=store, services=services,
                               platform_services=Services()), base_url=BASE) as client:
        exp = experiment(client, "platform")
        problem(client.post(exp + "/plan", json={}), 503)
        eid = exp.split("/")[-1]
        spec = services.extract_spec(eid, fixture(ExperimentSpec).protocol_text)
        store.save_spec(spec)
        store.append_plan(services.plan(spec, None, None))
        problem(client.post(exp + "/validate", json=VERSION), 503)
        problem(client.post(exp + "/stress-test", json=VERSION), 503)
        problem(client.get(exp + "/schedule", params=VERSION), 503)
        assert client.get(exp + "/evaluations").json() == []


def test_invalid_evaluation_is_never_recorded(store, services):
    wrong_service = replace(services, validate=lambda *_: fixture(Schedule))
    with TestClient(create_app(store=store, services=wrong_service), base_url=BASE) as client:
        exp = experiment(client)
        assert client.post(exp + "/plan", json={}).status_code == 201
        problem(client.post(exp + "/validate", json=VERSION), 503)
        assert client.get(exp + "/evaluations").json() == []


def test_installation_resolves_local_factories_only_for_local_mode(monkeypatch, services):
    integrations = ModuleType("nightshift.integration")
    integrations.local_mock_services = Mock(return_value=services)
    integrations.configured_planning_services = Mock(return_value=services)
    monkeypatch.setitem(sys.modules, integrations.__name__, integrations)
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    assert installed_services("platform").start_mock is None
    integrations.local_mock_services.assert_not_called()
    integrations.configured_planning_services.assert_not_called()
    actual = installed_services("local_mock")
    integrations.local_mock_services.assert_called_once_with(device_set="sim-4")
    integrations.configured_planning_services.assert_called_once_with(services, device_set="sim-4")
    assert actual is services


def test_real_fault_events_and_rejections_are_scoped_to_the_reviewed_plan(tmp_path, monkeypatch):
    pytest.importorskip("nightshift.integration")
    pytest.importorskip("nightshift.resilience")
    pytest.importorskip("nightshift.recovery")
    monkeypatch.setenv("DEVICE_SET", "sim-1")
    path = tmp_path / "fault-evidence.sqlite3"
    with TestClient(create_app(db_path=path), base_url=BASE) as client:
        good = "Collect lot (text). Retract the empty reader carrier. RESULT keys: lot, carrier_retracted."
        blocked = "Read A1, H12 at 492 nm. Calculate the mean absorbance. RESULT keys: readings, mean."
        def create_plan(protocol):
            experiment = client.post("/api/experiments", json={"mode": "local_mock", "protocol_text": protocol})
            url = "/api/experiments/" + experiment.json()["experiment_id"]
            plan = client.post(url + "/plan", json={})
            assert plan.status_code == 201
            return url, {"plan_version": plan.json()["plan_version"]}

        good_url, version = create_plan(good)
        stress = client.post(good_url + "/stress-test", json=version)
        assert stress.status_code == 200 and stress.json()["scenarios"]
        latest = client.get(good_url + "/evaluations", params=version).json()[-1]
        event_path = f'/evaluations/{latest["evaluation_id"]}/events'
        events = client.get(good_url + event_path).json()
        ids = {e["event_id"] for e in events}
        assert all(e["source"] == "local_mock" and e["plan_version"] == version["plan_version"] for e in events)
        assert "resilience.operator_required" in {e["kind"] for e in events}
        assert all(eid in ids for trial in stress.json()["scenarios"] for eid in trial["evidence_ids"])
        blocked_url, other_version = create_plan(blocked)
        problem(client.get(blocked_url + event_path), 404)
        refused = client.post(blocked_url + "/stress-test", json=other_version)
        problem(refused, 422)
        records = client.get(blocked_url + "/evaluations", params=other_version).json()
        assert records[-1]["result"] == {**other_version, "http_status": 422, "error": refused.json()}
        assert refused.json()["code"] == "validation.failed"
    with TestClient(create_app(db_path=path), base_url=BASE) as client:
        assert client.get(good_url + event_path).json() == events

@pytest.mark.parametrize("level", range(1, 8))
def test_official_package_reviews_do_not_create_local_action_runs(tmp_path, level):
    from pathlib import Path
    from nightshift.planning import reviewed_plan_verdict

    root = Path(__file__).resolve().parents[3]
    text = next((root / "challenges").glob(f"level-{level}-*.md")).read_text()
    with TestClient(create_app(db_path=tmp_path / "review.db"), base_url=BASE) as client:
        exp = client.post("/api/experiments", json={"mode": "local_mock", "protocol_text": text}).json()
        url = "/api/experiments/" + exp["experiment_id"]
        response = client.post(url + "/plan", json={})
        assert response.status_code == 201
        plan = WorkflowPlan.model_validate_json(response.content)
        detail = ExperimentSpec.model_validate_json(json.dumps(client.get(url).json()["spec"]))
        expected = reviewed_plan_verdict(detail, plan)
        assert expected.status == "blocked"
        version = {"plan_version": plan.plan_version}
        assert client.post(url + "/validate", json=version).json() == expected.model_dump(mode="json")
        result = client.post(url + "/execute", headers=KEY, json=version)
        problem(result, 422)
        assert result.json()["issues"] == [issue.model_dump(mode="json") for issue in expected.issues]
        assert client.get(url + "/runs").json() == []
