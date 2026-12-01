"""Offline acceptance checks using A05's scoped catalog and A10's in-memory commands."""

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from nightshift.capabilities import catalog
from nightshift.chaos import OBSERVATION_UNAVAILABLE, SERVICE_UNAVAILABLE
from nightshift.contracts import Action, Condition, WorkflowPlan
from nightshift.resilience import Limits, StressReport, compare_revisions, discover_scenarios, run_stress_test

FIXTURES = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures"
CYCLE = "MaxCyclesPassedError"
ACK = "error_controller.acknowledge_max_cycles"


def cycle_fixture():
    action = Action(
        action_id="spin",
        kind="device",
        operation="centrifuge_controller.start",
        resources=("hettich",),
        requirement_ids=("rotor-cycle",),
    )
    baseline = WorkflowPlan(
        experiment_id="synthetic-spin", plan_version="v1", reason="Local cycle fixture", actions=(action,)
    )
    cases = discover_scenarios(baseline, catalog("sim-1"), expectations={("spin", CYCLE): "recover"})
    acknowledgement = Action(
        action_id="ack",
        kind="device",
        operation=ACK,
        resources=("hettich",),
        requirement_ids=action.requirement_ids,
        when=Condition(action_id="spin", field="error", equals=CYCLE),
    )
    candidate = WorkflowPlan(
        experiment_id=baseline.experiment_id,
        plan_version="v2",
        parent_version="v1",
        changed_action_ids=("ack",),
        reason="Handle a documented start refusal",
        actions=(action, acknowledgement),
    )
    return baseline, candidate, tuple(c for c in cases if c.scenario.error == CYCLE)


async def fixture_cycle_handler(plan, action, fault, _event):
    """Bind the fixture's single guarded acknowledgement branch to the local decision."""
    guard = Condition(action_id=action.action_id, field="error", equals=fault.identifier)
    if any(
        a.kind == "device" and a.operation == ACK and a.resources == action.resources and a.when == guard
        for a in plan.actions
    ):
        return "acknowledge_max_cycles"
    return "stop"


@pytest.fixture
def carrier():
    plan = WorkflowPlan.model_validate_json((FIXTURES / "WorkflowPlan.json").read_bytes())
    suite = discover_scenarios(plan, catalog("sim-1"))
    return plan, {c.scenario.error: c for c in suite}


def respond(decision):
    async def handler(*_args):
        return decision

    return handler


async def test_cycle_comparison_checks_actual_recovery_and_frozen_http_response():
    baseline, candidate, cases = cycle_fixture()
    first, second = await compare_revisions(baseline, candidate, cases, handler=fixture_cycle_handler, seed=7)
    assert [r.response.scenarios[0].outcome for r in (first, second)] == ["failed", "passed"]
    assert [e.kind for e in first.events] == ["chaos.declared_error", "resilience.trial_ended"]
    assert [e.kind for e in second.events] == [
        "chaos.declared_error",
        "chaos.fault_cleared",
        "mock.operation_returned",
        "resilience.trial_ended",
    ]
    assert second.events[1].payload["recovery_operation"] == ACK
    assert first.response.scenarios[0].scenario == second.response.scenarios[0].scenario
    assert first.events[0].payload == second.events[0].payload
    assert set(first.response.scenarios[0].evidence_ids).isdisjoint(second.response.scenarios[0].evidence_ids)
    for plan, report in ((baseline, first), (candidate, second)):
        assert set(report.response.model_dump()) == {"plan_version", "source", "scenarios"}
        row = report.response.scenarios[0]
        assert set(row.model_dump()) == {"scenario", "outcome", "evidence_ids"}
        assert row.evidence_ids == tuple(e.event_id for e in report.events)
        assert [e.sequence for e in report.events] == list(range(1, len(report.events) + 1))
        assert len({e.run_id for e in report.events}) == 1
        assert all(e.source == "local_mock" and e.plan_version == plan.plan_version for e in report.events)
        assert report.scientific_verification == "unverified"
        assert StressReport.model_validate_json(report.model_dump_json()) == report


@pytest.mark.parametrize(
    ("decision", "verdict"),
    [("escalate", "passed"), ("stop", "failed"), ("retry", "failed"), ("acknowledge_max_cycles", "failed")],
)
async def test_missing_observation_never_reissues_command(carrier, decision, verdict):
    plan, cases = carrier
    report = await run_stress_test(plan, (cases[OBSERVATION_UNAVAILABLE],), handler=respond(decision))
    assert report.response.scenarios[0].outcome == verdict
    assert [e.kind for e in report.events[:-1]] == ["connection.stale"]
    assert report.events[0].payload["outcome"] == "unknown"
    if decision == "escalate":
        assert report.events[-1].kind == "resilience.operator_required"


async def test_mutating_handler_evidence_cannot_authorize_unknown_retry(carrier):
    plan, cases = carrier

    async def changes_copy(_plan, action, _error, event):
        action.parameters["oops"] = 1
        event.payload["outcome"] = "not_dispatched"
        return "retry"

    report = await run_stress_test(plan, (cases[OBSERVATION_UNAVAILABLE],), handler=changes_copy)
    assert [e.kind for e in report.events] == ["connection.stale", "resilience.trial_ended"]
    assert report.events[0].payload["outcome"] == "unknown"
    assert report.events[-1].payload["observed"] == "retry_refused"
    assert plan.actions[0].parameters == {}


async def test_predispatch_outage_recovers_only_after_a_mock_return(carrier):
    plan, cases = carrier
    report = await run_stress_test(plan, (cases[SERVICE_UNAVAILABLE],), handler=respond("retry"))
    assert [e.kind for e in report.events] == [
        "connection.disconnected",
        "mock.operation_returned",
        "resilience.trial_ended",
    ]
    assert report.response.scenarios[0].outcome == "passed"


async def test_retry_budget_and_explicit_safe_stop(carrier):
    plan, _ = carrier
    suite = discover_scenarios(plan, catalog("sim-1"), expectations={("close-carrier", SERVICE_UNAVAILABLE): "stop"})
    cases = tuple(c for c in suite if c.scenario.error == SERVICE_UNAVAILABLE)
    limits = Limits(max_attempts=2, unavailable_attempts=3)
    exhausted = await run_stress_test(plan, cases, handler=respond("retry"), limits=limits)
    assert exhausted.response.scenarios[0].outcome == "failed"
    assert exhausted.events[-1].payload["observed"] == "retry_exhausted"

    async def stop_after_second(_plan, _action, _fault, event):
        return "stop" if event.payload["attempt"] == 2 else "retry"

    stopped = await run_stress_test(plan, cases, handler=stop_after_second, limits=limits)
    assert stopped.response.scenarios[0].outcome == "passed"
    for report in (exhausted, stopped):
        assert [e.kind for e in report.events[:-1]] == ["connection.disconnected"] * 2


async def test_unreachable_site_and_unbound_handler_are_blocked(carrier):
    plan, mapping = carrier
    case = mapping[OBSERVATION_UNAVAILABLE]
    moved = plan.actions[0].model_copy(update={"operation": "carrier_controller.extend"})
    revision = plan.model_copy(update={"plan_version": "v2", "parent_version": "v1", "actions": (moved,)})
    before, after = await compare_revisions(plan, revision, (case,), handler=respond("escalate"))
    assert before.response.scenarios[0].outcome == "passed"
    assert after.response.scenarios[0].outcome == "blocked"
    assert [e.kind for e in after.events] == ["resilience.trial_ended"]
    unbound = await run_stress_test(plan, (case,))
    assert unbound.response.scenarios[0].outcome == "blocked"


async def test_invalid_args_and_timeout_keep_evidence(carrier):
    plan, cases = carrier
    case = cases[SERVICE_UNAVAILABLE]
    action = plan.actions[0].model_copy(update={"parameters": {"bad": 1}})
    bad = await run_stress_test(plan.model_copy(update={"actions": (action,)}), (case,), handler=respond("stop"))
    assert bad.response.scenarios[0].outcome == "blocked"
    assert bad.events[-1].payload["observed"] == "unexercised"

    async def stalled(*_args):
        await asyncio.Event().wait()

    timeout = await run_stress_test(plan, (case,), handler=stalled, limits=Limits(trial_seconds=0.01))
    assert timeout.response.scenarios[0].outcome == "blocked"
    assert timeout.events[-1].payload["observed"] == "timeout"
    assert timeout.events[0].kind == "connection.disconnected"


def test_scope_and_discovery_reject_ambiguity():
    plan, _, _ = cycle_fixture()
    caps = catalog("sim-1")
    cases = discover_scenarios(plan, caps)
    assert all(c.capability.device_type == "hettich" for c in cases)
    assert any(c.scenario.error == CYCLE and "DEVICES.md" in c.scenario.source_ref for c in cases)
    assert all(
        "synthetic" in c.scenario.source_ref
        for c in cases
        if c.scenario.error in (OBSERVATION_UNAVAILABLE, SERVICE_UNAVAILABLE)
    )
    with pytest.raises(ValueError, match="device set"):
        discover_scenarios(plan, (*caps, *catalog("sim-2")))
    with pytest.raises(ValueError, match="Unmatched"):
        discover_scenarios(plan, caps, expectations={("spin", "typo"): "recover"})
    for resources in (("hettich", "vspin"), ("absent",)):
        action = plan.actions[0].model_copy(update={"resources": resources})
        with pytest.raises(ValueError, match="catalog target"):
            discover_scenarios(plan.model_copy(update={"actions": (action,)}), caps)


async def test_bad_lineage_duplicate_empty_suite_and_limits(carrier):
    baseline, cases = carrier
    case = cases[SERVICE_UNAVAILABLE]
    with pytest.raises(ValueError, match="revision"):
        await compare_revisions(baseline, baseline, (case,), handler=respond("stop"))
    with pytest.raises(ValueError, match="unique"):
        await run_stress_test(baseline, (case, case))
    with pytest.raises(ValueError, match="budget"):
        await run_stress_test(baseline, ())
    with pytest.raises(ValidationError):
        Limits(max_attempts=11)


async def test_compare_policies_bound_to_each_reviewed_revision():
    from nightshift.contracts import ValidationResult
    from nightshift.recovery import RecoveryPolicy

    baseline, candidate, cases = cycle_fixture()
    caps = catalog("sim-1")
    policies = (
        RecoveryPolicy(baseline, caps, ValidationResult(plan_version="v1", status="passed", issues=())),
        RecoveryPolicy(
            candidate,
            caps,
            ValidationResult(plan_version="v2", status="passed", issues=()),
            cycle_requirements={"spin": "rotor-cycle"},
        ),
    )
    first, second = await compare_revisions(
        baseline, candidate, cases, handler=policies[0].handle, candidate_handler=policies[1].handle, seed=7
    )
    assert [r.response.scenarios[0].outcome for r in (first, second)] == ["failed", "passed"]
    assert second.events[1].kind == "chaos.fault_cleared"


async def test_second_centrifuge_added_to_a_pinned_start_blocks_comparison():
    baseline, candidate, cases = cycle_fixture()
    ambiguous = candidate.actions[0].model_copy(update={"resources": ("vspin", "hettich")})
    changed = candidate.model_copy(update={"actions": (ambiguous, candidate.actions[1])})
    _, report = await compare_revisions(baseline, changed, cases, handler=fixture_cycle_handler)
    assert report.response.scenarios[0].outcome == "blocked"
    assert len(report.events) == 1
