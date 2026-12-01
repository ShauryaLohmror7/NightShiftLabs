"""Cross-owner acceptance. Run against installed worker packages or the lead's combined checkout."""

import json
import sys
from datetime import UTC, datetime
from importlib.util import find_spec

import pytest

from nightshift.contracts import LabState
from nightshift.integration import local_mock_services


CARRIER = "Collect lot (text). Retract the empty reader carrier. RESULT keys: lot, carrier_retracted."
READ = "Read A1, H12 at 492 nm. Calculate the mean absorbance. RESULT keys: readings, mean."
RAW_READ = (
    "Collect lot (text). Run reader.measurement_controller.read_absorbance with "
    + json.dumps(
        {
            "wells": ["A1", "H12"],
            "wavelength": 492,
            "reference_wavelength": 0,
            "bandwidth": 10,
            "flashes": 10,
            "settle_time": 0,
            "plate_layout": "96",
        }
    )
    + ". RESULT keys: lot, readings."
)


def need(*packages):
    missing = [p for p in packages if find_spec(f"nightshift.{p}") is None]
    if missing:
        pytest.skip("Cross-owner packages unavailable in checkout: " + ", ".join(missing))


@pytest.fixture
def factory():
    need("api", "planning", "capabilities", "intake", "guardian")
    return local_mock_services


def loaded_state(**updates):
    return LabState(
        timestamp=datetime(2026, 12, 1, 10, tzinfo=UTC),
        **(
            {
                "source": "local_mock",
                "connection": "connected",
                "plate_locations": {"fixture-plate": "READER"},
                "resource_states": {"reader.carrier": "extended"},
                "evidence_ids": ("local_mock:test:loaded-reader",),
            }
            | updates
        ),
    )


def candidate(services, text):
    spec = services.extract_spec("demo", text)
    plan = services.plan(spec, None, None)
    return spec, plan


def test_read_and_mean_use_actual_modules_and_isolated_fixture(factory):
    state = loaded_state()
    services = factory(state=state)
    state.plate_locations["fixture-plate"] = None
    spec, plan = candidate(services, READ)
    assert spec.protocol_text == READ and spec.output_keys == ("readings", "mean")
    assert [a.operation for a in plan.actions] == [
        "carrier_controller.retract",
        "measurement_controller.read_absorbance",
        "plate_mean",
    ]
    report = services.validate(spec, plan)
    assert report.status == "passed" and report.plan_version == plan.plan_version
    provenance = next(i for i in report.issues if i.rule_id == "integration.local_mock")
    assert provenance.actual["source"] == "local_mock"
    assert provenance.actual["evidence_ids"] == ["local_mock:test:loaded-reader"]
    assert services.start_mock is services.respond_mock is None


@pytest.mark.parametrize(
    ("state", "status", "rule"),
    [
        (None, "failed", "location.required"),
        (loaded_state(plate_locations={"fixture-plate": None}), "blocked", "location.required"),
        (loaded_state(connection="stale"), "blocked", "state.observation"),
    ],
)
def test_interlocks_return_real_guardian_issues(factory, state, status, rule):
    services = factory(state=state)
    spec, plan = candidate(services, READ)
    verdict = services.validate(spec, plan)
    assert verdict.status == status
    issue = next(i for i in verdict.issues if i.rule_id == rule)
    assert issue.action_id in {a.action_id for a in plan.actions}
    assert issue.source_ref and issue.remediation


@pytest.mark.parametrize(
    "state", [loaded_state(source="platform"), loaded_state(source="replay"), loaded_state(evidence_ids=())]
)
def test_rejects_nonlocal_or_unattributed_snapshot(factory, state):
    with pytest.raises(ValueError, match="local_mock snapshot"):
        factory(state=state)


def test_native_revision_ids_and_evidence_survive_b02_reason_matching(factory):
    from nightshift.api.errors import Problem

    services = factory(state=loaded_state())
    spec, before = candidate(services, RAW_READ)
    assert services.validate(spec, before).status == "failed"
    with pytest.raises(Problem) as mismatch:
        services.plan(spec, before, "Repair carrier interlock")
    assert mismatch.value.status == 409
    (issue,) = mismatch.value.envelope.issues
    after = services.plan(spec, before, issue.expected)
    assert after.parent_version == before.plan_version and after.plan_version != before.plan_version
    assert after.reason == issue.expected and after.evidence_ids == ("local_mock:test:loaded-reader",)
    assert services.validate(spec, after).status == "passed"


def test_planning_ambiguity_preserves_a04_evidence(factory):
    from nightshift.api.errors import Problem

    services = factory()
    spec = services.extract_spec("demo", "Mix the plate briefly. RESULT keys: readings.")
    with pytest.raises(Problem) as failure:
        services.plan(spec, None, None)
    assert failure.value.status == 422 and failure.value.envelope.issues
    assert failure.value.envelope.issues[0].source_ref


def test_stress_response_uses_real_injections_and_accounts_for_missing_handler(factory):
    need("chaos", "resilience")
    reports = []
    services = factory(record_stress_report=reports.append)
    spec, plan = candidate(services, CARRIER)
    body = services.stress_test(spec, plan)
    (report,) = reports
    assert body.source == "local_mock" and body.plan_version == plan.plan_version
    assert {s.scenario.error for s in body.scenarios} == {"service_unavailable", "observation_unavailable"}
    assert all(s.outcome == "blocked" for s in body.scenarios)
    assert {e.event_id for e in report.events} == {eid for s in body.scenarios for eid in s.evidence_ids}
    assert all(e.source == "local_mock" for e in report.events)
    assert all(e.payload["observed"] == "unhandled" for e in report.events if e.kind == "resilience.trial_ended")


def test_b02_http_plan_validate_persist_and_decline_execution(factory, tmp_path):
    need("storage")
    from fastapi.testclient import TestClient
    from nightshift.api import create_app

    with TestClient(
        create_app(db_path=tmp_path / "demo.sqlite3", services=factory()), base_url="http://127.0.0.1:8100"
    ) as client:
        created = client.post("/api/experiments", json={"mode": "local_mock", "protocol_text": CARRIER})
        assert created.status_code == 201
        path = "/api/experiments/" + created.json()["experiment_id"]
        response = client.post(path + "/plan", json={})
        assert response.status_code == 201, response.text
        plan = response.json()
        version = {"plan_version": plan["plan_version"]}
        assert client.get(path + "/versions").json()["versions"] == [plan]
        verdict = client.post(path + "/validate", json=version)
        assert verdict.status_code == 200 and verdict.json()["status"] == "passed"
        res = client.post(path + "/execute", headers={"Idempotency-Key": "dry"}, json=version)
        assert res.status_code == 503 and res.json()["code"] == "unavailable"


def test_schedule_unavailable_without_worker(factory):
    if find_spec("nightshift.scheduling") is not None:
        pytest.skip("A13 installed; see scheduler integration test.")
    assert factory().schedule is None


def test_real_schedule_of_bounded_wait_when_worker_installed(factory):
    need("scheduling")
    from nightshift.contracts import ExperimentSpec, Requirement, Span
    from nightshift.planning import build_plan
    from nightshift.capabilities import catalog

    # This fixture has no operator timing or mechanical duration to estimate.
    # An omitted device-duration observation must never be filled to pass a demo.
    text = "Wait for 5 seconds."
    spec = ExperimentSpec(
        experiment_id="timing",
        protocol_text=text,
        output_keys=(),
        requirements=(Requirement(requirement_id="wait", source=Span(start=0, end=len(text), quote=text)),),
    )
    plan = build_plan(spec, catalog("sim-1"))
    result = factory(device_set="sim-1").schedule(spec, plan)
    assert result.basis == "estimated" and result.plan_version == plan.plan_version
    (row,) = result.intervals
    assert row.action_id == plan.actions[0].action_id and row.end_s - row.start_s >= 5


def test_schedule_rechecks_candidate_with_guardian(factory, monkeypatch):
    from types import SimpleNamespace
    from nightshift.api.errors import Problem
    from nightshift.contracts import Schedule

    def incomplete(plan, state):
        assert state.source == "local_mock"
        return Schedule(plan_version=plan.plan_version, basis="estimated", baseline=(), intervals=())

    monkeypatch.setitem(sys.modules, "nightshift.scheduling", SimpleNamespace(schedule=incomplete))
    services = factory()
    spec, plan = candidate(services, CARRIER)
    with pytest.raises(Problem) as failure:
        services.schedule(spec, plan)
    assert failure.value.status == 422
    assert any(i.rule_id == "schedule.missing" for i in failure.value.envelope.issues)


def test_explicit_local_handler_exercises_a10_and_a11(factory):
    need("chaos", "resilience")

    async def handle(plan, action, error, event):
        assert event.source == "local_mock" and event.plan_version == plan.plan_version
        assert action.action_id == event.action_id
        if event.kind == "connection.stale":
            return "escalate"
        if event.kind == "connection.disconnected" and event.payload["outcome"] == "not_dispatched":
            return "retry"
        return "stop"

    services = factory(fault_handler=handle)
    spec, plan = candidate(services, CARRIER)
    result = services.stress_test(spec, plan)
    assert len(result.scenarios) == 2
    assert all(row.outcome == "passed" and row.evidence_ids for row in result.scenarios)
