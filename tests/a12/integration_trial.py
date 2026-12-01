"""Run explicitly once A05, A10 and A11 are present in the integration checkout."""

import asyncio

from nightshift.capabilities import lookup
from nightshift.contracts import Action, ValidationResult, WorkflowPlan
from nightshift.recovery import RecoveryPolicy
from nightshift.resilience import Limits, discover_scenarios, run_stress_test


def test_recovery_against_seeded_fault_adapter():
    cap = lookup("sim-1", "hettich", "centrifuge_controller.start")
    action = Action(
        action_id="spin-fixture",
        kind="device",
        operation=cap.operation,
        resources=(cap.device_type,),
        requirement_ids=("fixture-maintenance-permission",),
    )
    plan = WorkflowPlan(experiment_id="local-policy-trial", plan_version="v1", reason="fixture", actions=(action,))
    verdict = ValidationResult(plan_version="v1", status="passed", issues=())
    limits = Limits(max_attempts=2)
    policy = RecoveryPolicy(
        plan,
        [cap],
        verdict,
        pre_dispatch_actions=[action.action_id],
        cycle_requirements={action.action_id: action.requirement_ids[0]},
        max_attempts=limits.max_attempts,
    )
    cases = discover_scenarios(plan, [cap], expectations={(action.action_id, "MaxCyclesPassedError"): "recover"})
    report = asyncio.run(run_stress_test(plan, cases, handler=policy.handle, limits=limits))
    events = {e.event_id: e for e in report.events}
    assert report.scientific_verification == "unverified"
    for row in report.response.scenarios:
        assert row.outcome == "passed", row.scenario.error
        trace = [events[eid] for eid in row.evidence_ids]
        assert all(e.source == "local_mock" for e in trace)
        if row.scenario.error == "MaxCyclesPassedError":
            assert [e.kind for e in trace[:-1]] == [
                "chaos.declared_error",
                "chaos.fault_cleared",
                "mock.operation_returned",
            ]
        elif row.scenario.error == "observation_unavailable":
            assert [e.kind for e in trace] == ["connection.stale", "resilience.operator_required"]
    assert {row.scenario.error for row in report.response.scenarios} == {
        *cap.declared_errors,
        "service_unavailable",
        "observation_unavailable",
    }


def test_persistent_outage_stops_on_last_allowed_attempt():
    cap = lookup("sim-1", "reader", "carrier_controller.retract")
    action = Action(
        action_id="close",
        kind="device",
        operation=cap.operation,
        resources=(cap.device_type,),
        requirement_ids=("fixture-close",),
    )
    plan = WorkflowPlan(experiment_id="outage-trial", plan_version="v1", reason="fixture", actions=(action,))
    limits = Limits(max_attempts=2, unavailable_attempts=3)
    policy = RecoveryPolicy(
        plan,
        [cap],
        ValidationResult(plan_version="v1", status="passed", issues=()),
        pre_dispatch_actions=[action.action_id],
        max_attempts=limits.max_attempts,
    )
    cases = discover_scenarios(plan, [cap], expectations={(action.action_id, "service_unavailable"): "stop"})
    outage_cases = tuple(c for c in cases if c.scenario.error == "service_unavailable")
    report = asyncio.run(run_stress_test(plan, outage_cases, handler=policy.handle, limits=limits))
    assert report.response.scenarios[0].outcome == "passed"
    assert [e.kind for e in report.events] == [
        "connection.disconnected",
        "connection.disconnected",
        "resilience.trial_ended",
    ]
    assert report.events[-1].payload["observed"] == "stop"
