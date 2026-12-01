"""Model intake and revision contracts through real B02 routes and B04 storage."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
import json
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from nightshift.api import create_app
from nightshift.api.errors import Problem
from nightshift.contracts import LabState
from nightshift.evidence import ArtifactArchive
from nightshift.integration import local_mock_services
from nightshift.integration.openai import openai_planning_services
from nightshift.model_api import Budget


TEXT = "Read A1 at 492 nm. RESULT keys: readings."
REVIEW = {"questions": [], "evidence": []}
PROPOSAL = {
    "questions": [],
    "nodes": [
        {
            "id": "read",
            "command": "reader.measurement_controller.read_absorbance",
            "sources": ["r1", "r2"],
            "after": [],
            "emit": ["readings"],
            "details_json": None,
        }
    ],
}


def reply(stage, payload):
    return SimpleNamespace(
        status="completed",
        model="fixture-response-model",
        id="fixture-" + stage,
        output_text=json.dumps(payload),
        usage=SimpleNamespace(input_tokens=35, output_tokens=12),
    )


def fixture_client(*replies):
    client = Mock()
    client.with_options.return_value.responses.create.side_effect = replies
    return client


@pytest.fixture
def config(monkeypatch, tmp_path):
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    state = LabState(
        source="local_mock",
        timestamp=datetime(2026, 12, 1, tzinfo=UTC),
        connection="connected",
        plate_locations={"fixture-plate": "READER"},
        resource_states={"reader.carrier": "extended"},
        evidence_ids=("local_mock:synthetic-reader:carrier",),
    )
    return dict(
        services=local_mock_services(state=state, device_set="sim-4"),
        journal=ArtifactArchive(tmp_path / "evidence"),
        device_set="sim-4",
        model="test-model",
        budget=Budget(max_requests=2, max_tokens=96000, max_output_tokens=4096, request_timeout=5, wall_seconds=15),
    )


@contextmanager
def backend(tmp_path, **options):
    services = openai_planning_services(**options, use_openai=True)
    with TestClient(
        create_app(db_path=tmp_path / "store.sqlite3", services=services), base_url="http://127.0.0.1:8100"
    ) as api:
        yield api


def experiment(api, mode="local_mock"):
    response = api.post("/api/experiments", json={"protocol_text": TEXT, "mode": mode})
    assert response.status_code == 201
    return "/api/experiments/" + response.json()["experiment_id"]


def post(api, path, body, status):
    response = api.post(path, json=body)
    assert response.status_code == status, response.text
    return response.json()


def provenance(verdict):
    return next(i for i in verdict["issues"] if i["rule_id"] == "integration.model_provenance")


def test_canonical_repair_receipts_and_explicit_mock_run_after_restart(config, tmp_path):
    client = fixture_client(reply("intake", REVIEW), reply("planning", PROPOSAL))
    with backend(tmp_path, **config, client=client) as api:
        path = experiment(api)
        initial = post(api, path + "/plan", {}, 201)["plan_version"]
        assert api.get(path + "/runs").json() == []
        verdict = post(api, path + "/validate", {"plan_version": initial}, 200)
        assert verdict["status"] == "failed"
        assert any(i["rule_id"] == "state.interlock" for i in verdict["issues"])
        evidence = provenance(verdict)
        actual = evidence["actual"]
        assert (actual["transport"], actual["source"], actual["origin"]) == (
            "injected",
            "development",
            "a05_event_planner",
        )
        assert actual["status"] == "candidate" and actual["plan_version"] == initial
        receipts = actual["initial_requests"]
        assert [
            (r["stage"], r["response_id"], r["response_model"], r["input_tokens"], r["output_tokens"]) for r in receipts
        ] == [(s, "fixture-" + s, "fixture-response-model", 35, 12) for s in ("intake", "planning")]
        assert all(r["prompt_sha256"] and r["response_status"] == "completed" for r in receipts)
    client.with_options.assert_called_once_with(max_retries=0, timeout=5)
    assert client.with_options.return_value.responses.create.call_count == 2

    fresh = fixture_client()
    with backend(tmp_path, **config, client=fresh) as api:
        mismatch = post(api, path + "/plan", {"parent_version": initial, "reason": "repair"}, 409)
        reason = mismatch["issues"][0]["expected"]
        repaired = post(api, path + "/plan", {"parent_version": initial, "reason": reason}, 201)
        version = {"plan_version": repaired["plan_version"]}
        assert repaired["parent_version"] == initial and repaired["evidence_ids"] == [
            "local_mock:synthetic-reader:carrier"
        ]
        assert [p["plan_version"] for p in api.get(path + "/versions").json()["versions"]] == [
            initial,
            version["plan_version"],
        ]
        verified = post(api, path + "/validate", version, 200)
        assert verified["status"] == "passed"
        revised = provenance(verified)
        assert revised["source_ref"] == evidence["source_ref"] and revised["actual"]["initial_requests"] == receipts
        assert (revised["actual"]["source"], revised["actual"]["origin"], revised["actual"]["parent_version"]) == (
            "local_mock",
            "a04_guardian_repair",
            initial,
        )
        assert api.get(path + "/evaluations").json()[-1]["result"] == verified
        assert api.get(path + "/runs").json() == []
        start = api.post(path + "/execute", headers={"Idempotency-Key": "local-review"}, json=version)
        assert start.status_code == 202, start.text
        run = start.json()
        assert (run["source"], run["status"]) == ("local_mock", "completed")
        report = api.get("/api/runs/" + run["run_id"] + "/report").json()
        assert (report["source"], report["verification"], report["result"]) == (
            "local_mock",
            "passed",
            {"readings": {"A1": 0.0001}},
        )
        platform = experiment(api, mode="platform")
        post(api, platform + "/plan", {}, 503)
        denied = api.post(platform + "/execute", headers={"Idempotency-Key": "no-controller"}, json=version)
        assert denied.status_code == 403 and api.get(platform + "/runs").json() == []
    fresh.with_options.return_value.responses.create.assert_not_called()
    stream = evidence["source_ref"].split("/")[0]
    records = list(config["journal"].read(stream))
    assert [(e["kind"], e["source"]) for e, _ in records] == [
        ("model.started", "development"),
        ("model.composition", "development"),
        ("model.revision_candidate", "local_mock"),
    ]
    assert records[2][1]["composition_sha256"] == records[1][0]["sha256"]
    assert records[2][1]["plan_version"] == repaired["plan_version"] and records[2][1]["reason"] == reason


@pytest.mark.parametrize(
    ("budget", "first", "status", "code", "calls"),
    [
        (Budget(max_requests=0), None, 422, "budget.requests", 0),
        (Budget(max_requests=1), reply("intake", REVIEW), 422, "budget.requests", 1),
        (Budget(), RuntimeError("private transport diagnostics"), 503, "model.transport", 1),
        (Budget(), reply("intake", {"evidence": [], "questions": ["Which plate?"]}), 422, "intake.ambiguity", 1),
    ],
)
def test_failure_receipts_are_replayed_without_respending(config, tmp_path, budget, first, status, code, calls):
    config["budget"] = budget
    client = fixture_client(first)
    with backend(tmp_path, **config, client=client) as api:
        path = experiment(api)
        failure = post(api, path + "/plan", {}, status)
        assert failure["code"] == code
        actual = provenance(failure)["actual"]
        assert actual["status"] == "blocked" and actual["source"] == "development"
        assert len(actual["initial_requests"]) == calls
        if code == "model.transport":
            receipt = actual["initial_requests"][0]
            assert receipt["input_tokens"] is receipt["response_id"] is None
            assert "private transport diagnostics" not in json.dumps(failure)
        if code == "intake.ambiguity":
            assert actual["questions"] == ["Which plate?"]
        assert api.get(path + "/versions").json()["versions"] == []
    with backend(tmp_path, **config, client=client) as api:
        assert post(api, path + "/plan", {}, status) == failure
    assert client.with_options.return_value.responses.create.call_count == calls


def test_concurrent_intake_cannot_spend_second_attempt(config):
    entered, finish = Event(), Event()

    def intake(**kwargs):
        entered.set()
        assert finish.wait(5)
        return reply("intake", REVIEW)

    client = fixture_client()
    client.with_options.return_value.responses.create.side_effect = intake
    config["budget"] = Budget(max_requests=1)
    first, second = [openai_planning_services(**config, use_openai=True, client=client) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(first.extract_spec, "race", TEXT)
        try:
            assert entered.wait(5)
            with pytest.raises(Problem) as failure:
                second.extract_spec("race", TEXT)
            assert failure.value.envelope.code == "model.pending"
        finally:
            finish.set()
        assert future.result().protocol_text == TEXT
    client.with_options.return_value.responses.create.assert_called_once()


def test_server_opt_in_and_sdk_dependency_error(config, tmp_path, monkeypatch):
    client = Mock()
    assert openai_planning_services(**config, client=client) is config["services"]
    assert openai_planning_services(**config, use_openai="false", client=client) is config["services"]
    client.with_options.assert_not_called()
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with backend(tmp_path, **config) as api:
        failure = post(api, experiment(api) + "/plan", {}, 503)
        assert failure["code"] == "model.client"
        actual = provenance(failure)["actual"]
        assert actual["initial_requests"] == [] and actual["source"] == "development"


def test_real_sdk_injected_http_transport(config, tmp_path):
    OpenAI = pytest.importorskip(
        "openai", reason="Install the server Responses SDK to run the HTTP transport check"
    ).OpenAI

    received = []

    def respond(request):
        body = json.loads(request.content)
        assert request.url.path == "/v1/responses" and body["store"] is False
        assert body["model"] == config["model"] and 0 < body["max_output_tokens"] <= 4096
        assert 0 < request.extensions["timeout"]["read"] <= 5
        stage = body["text"]["format"]["name"]
        received.append(stage)
        payload = {"protocol_evidence": REVIEW, "workflow_graph": PROPOSAL}[stage]
        return httpx.Response(
            200,
            json={
                "id": "sdk-fixture-" + stage,
                "object": "response",
                "model": "injected-sdk-model",
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": json.dumps(payload)}],
                    }
                ],
                "usage": {"input_tokens": 19, "output_tokens": 4, "total_tokens": 23},
            },
        )

    with (
        OpenAI(
            api_key="fixture",
            base_url="https://fixture.invalid/v1",
            http_client=httpx.Client(transport=httpx.MockTransport(respond)),
        ) as client,
        backend(tmp_path, **config, client=client) as api,
    ):
        path = experiment(api)
        plan = post(api, path + "/plan", {}, 201)
        verdict = post(api, path + "/validate", {"plan_version": plan["plan_version"]}, 200)
        actual = provenance(verdict)["actual"]
        assert received == ["protocol_evidence", "workflow_graph"]
        assert actual["source"] == "development" and actual["transport"] == "injected"
        assert [r["response_id"] for r in actual["initial_requests"]] == ["sdk-fixture-" + s for s in received]


def test_b01_configuration_through_official_client_factory(config, tmp_path, monkeypatch):
    from nightshift.integration import configured_planning_services
    from nightshift.api.services import installed_services

    monkeypatch.delenv("NIGHTSHIFT_OPENAI_PLANNING", raising=False)
    base = config["services"]
    assert configured_planning_services(base, device_set="sim-4") is base
    monkeypatch.setenv("NIGHTSHIFT_OPENAI_PLANNING", "1")
    monkeypatch.delenv("NIGHTSHIFT_OPENAI_BUDGET", raising=False)
    with pytest.raises(Problem) as failure:
        configured_planning_services(base, device_set="sim-4")
    assert failure.value.envelope.code == "model.configuration"

    monkeypatch.setenv("NIGHTSHIFT_OPENAI_BUDGET", config["budget"].model_dump_json())
    monkeypatch.setenv("NIGHTSHIFT_OPENAI_MODEL", config["model"])
    monkeypatch.setenv("NIGHTSHIFT_PLANNING_JOURNAL", str(tmp_path / "journal"))
    # Simulate the official constructor path. The sole transport consumes these fixture replies.
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    create = Mock(
        side_effect=[
            reply("intake", REVIEW),
            reply("planning", PROPOSAL),
            reply("intake", REVIEW),
            RuntimeError("fixture transport interruption"),
        ]
    )

    @contextmanager
    def constructor(**kwargs):
        assert kwargs["max_retries"] == 0 and kwargs["base_url"] == "https://api.openai.com/v1"
        yield SimpleNamespace(responses=SimpleNamespace(create=create))

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=constructor))
    services = configured_planning_services(base, device_set="sim-4")
    assert services.start_mock is base.start_mock and services.respond_mock is base.respond_mock

    def installed(mode, *, stress_events=None):
        services = installed_services(mode, stress_events=stress_events)
        if mode != "local_mock":
            return services
        return configured_planning_services(services, device_set="sim-4")

    monkeypatch.setattr("nightshift.api.app.installed_services", installed)
    with TestClient(create_app(db_path=tmp_path / "env.sqlite"), base_url="http://127.0.0.1:8100") as api:
        path = experiment(api)
        plan = post(api, path + "/plan", {}, 201)
        verdict = post(api, path + "/validate", {"plan_version": plan["plan_version"]}, 200)
        actual = provenance(verdict)["actual"]
        assert (actual["source"], actual["transport"], actual["provider_evidence"]) == (
            "openai",
            "openai_responses",
            "response_received",
        )
        assert (
            next(i for i in verdict["issues"] if i["rule_id"] == "integration.local_mock")["actual"]["source"]
            == "local_mock"
        )
        assert api.get(path + "/runs").json() == []
        partial = post(api, experiment(api) + "/plan", {}, 503)
        receipts = provenance(partial)["actual"]["initial_requests"]
        assert [r["provider_evidence"] for r in receipts] == ["response_received", "unconfirmed"]
        assert receipts[1]["response_id"] is receipts[1]["input_tokens"] is None
    assert create.call_count == 4


def test_rejected_proposal_keeps_receipts_and_native_spec(config, tmp_path):
    client = fixture_client(
        reply("intake", REVIEW), reply("planning", {"questions": ["Which position holds the plate?"]})
    )
    with backend(tmp_path, **config, client=client) as api:
        path = experiment(api)
        error = post(api, path + "/plan", {}, 422)
        assert error["code"] == "planning.ambiguity"
        assert error["issues"][0]["actual"] == ["Which position holds the plate?"]
        actual = provenance(error)["actual"]
        assert actual["stage"] == "planning" and actual["initial_plan_version"] is None
        assert [r["response_id"] for r in actual["initial_requests"]] == ["fixture-intake", "fixture-planning"]
        assert api.get(path).json()["spec"]["protocol_text"] == TEXT
        assert api.get(path + "/versions").json()["versions"] == [] and api.get(path + "/runs").json() == []
        assert post(api, path + "/plan", {}, 422) == error
    assert client.with_options.return_value.responses.create.call_count == 2


@pytest.mark.parametrize(
    ("timing", "expected"),
    [
        ({}, 2.0),
        ({"duration_estimates_s": {"abs_read-retract-carrier": 6.25}}, 6.25),
        (
            {"operation_duration_estimates_s": {"measurement_controller.read_absorbance": 3.5}},
            "schedule.duration_unknown",
        ),
        ({"operation_duration_estimates_s": {"carrier_controller.retract": "2"}}, "schedule.number"),
        ({"duration_estimates_s": {"abs_read-retract-carrier": 0}}, "schedule.duration"),
        ({"operation_duration_estimates_s": []}, "schedule.estimates"),
        ({"duration_estimates_s": None}, "schedule.estimates"),
    ],
)
def test_repaired_reader_mean_schedule_via_http(config, tmp_path, timing, expected):
    practice = Path(__file__).resolve().parents[1] / "a02" / "practice"
    text = (practice / "reader-mean.txt").read_text()
    state = LabState.model_validate_json((practice / "reader-state.json").read_bytes())
    state.resource_states.update(timing)
    config["services"] = local_mock_services(state=state, device_set=config["device_set"])
    nodes = [
        {
            "id": "abs_read",
            "command": "reader.measurement_controller.read_absorbance",
            "sources": ["r1", "r3"],
            "after": [],
            "emit": ["readings"],
            "details_json": None,
        },
        {
            "id": "calc_mean",
            "command": "plate_mean",
            "sources": ["r2", "r3"],
            "after": ["abs_read"],
            "emit": ["mean"],
            "details_json": None,
        },
    ]
    client = fixture_client(reply("intake", REVIEW), reply("planning", {"nodes": nodes, "questions": []}))
    with backend(tmp_path, **config, client=client) as api:
        created = post(api, "/api/experiments", {"mode": "local_mock", "protocol_text": text}, 201)
        path = "/api/experiments/" + created["experiment_id"]
        initial = post(api, path + "/plan", {}, 201)["plan_version"]
        failed = api.get(path + "/schedule", params={"plan_version": initial})
        assert failed.status_code == 422 and any(i["rule_id"] == "state.interlock" for i in failed.json()["issues"])
        mismatch = post(api, path + "/plan", {"parent_version": initial, "reason": "repair"}, 409)
        repaired = post(
            api, path + "/plan", {"parent_version": initial, "reason": mismatch["issues"][0]["expected"]}, 201
        )
        version = {"plan_version": repaired["plan_version"]}
        assert repaired["parent_version"] == initial
        review = post(api, path + "/validate", version, 200)
        assert review["status"] == "passed" and provenance(review)["actual"]["transport"] == "injected"
        response = api.get(path + "/schedule", params=version)
        result = response.json()
        evaluation = api.get(path + "/evaluations", params=version).json()[-1]
        assert evaluation["plan_version"] == version["plan_version"] and evaluation["kind"] == "schedule"
        assert api.get(path + f"/evaluations/{evaluation['evaluation_id']}/events").json() == []
        assert api.get(path + "/runs").json() == []
        if isinstance(expected, str):
            assert response.status_code == 422 and result["code"] == expected, result
            assert evaluation["result"]["error"] == result
            if expected != "schedule.estimates":
                issue = result["issues"][0]
                assert issue["action_id"] == "abs_read-retract-carrier" and issue["source_ref"] and issue["remediation"]
        else:
            assert response.status_code == 200 and result["basis"] == "estimated", result
            assert result["plan_version"] == version["plan_version"] and evaluation["result"] == result
            for rows in (result["intervals"], result["baseline"]):
                assert {r["action_id"]: (r["start_s"], r["end_s"]) for r in rows} == {
                    "abs_read-retract-carrier": (0, expected),
                    "abs_read": (expected, expected + 3.5),
                    "calc_mean": (expected + 3.5, expected + 3.5),
                }
    assert client.with_options.return_value.responses.create.call_count == 2


def test_operation_timing_dependency_is_local_to_fixtures_that_use_it(monkeypatch, config):
    from nightshift.api.services import installed_services

    state = LabState.model_validate_json(
        (Path(__file__).resolve().parents[1] / "a02/practice/reader-state.json").read_bytes()
    )
    monkeypatch.setitem(sys.modules, "nightshift.runner", None)
    monkeypatch.delitem(sys.modules, "nightshift.runner._gates", raising=False)
    services = local_mock_services(state=state, device_set=config["device_set"])
    spec = services.extract_spec(
        "scope", "Read A2 at 492 nm. Calculate the mean absorbance. RESULT keys: readings, mean."
    )
    plan = services.plan(spec, None, None)
    with pytest.raises(Problem) as failure:
        services.schedule(spec, plan)
    assert (failure.value.status, failure.value.envelope.code) == (503, "integration.runner")

    by_operation = state.resource_states.pop("operation_duration_estimates_s")
    state.resource_states["duration_estimates_s"] = {
        a.action_id: by_operation[a.operation] for a in plan.actions if a.operation in by_operation
    }
    services = local_mock_services(state=state, device_set=config["device_set"])
    assert services.schedule(spec, plan).basis == "estimated"
    assert installed_services("platform").schedule is None
