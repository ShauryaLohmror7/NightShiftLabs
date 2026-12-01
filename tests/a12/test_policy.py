import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
from unitelabs.sdk.core.error import ExecutionError, OutcomeUnknownError, ParameterError, TransportError

from nightshift.contracts import (
    Action,
    DeviceCapability,
    ExecutionEvent,
    FaultScenario,
    LabState,
    ValidationResult,
    WorkflowPlan,
)
from nightshift.recovery import RecoveryPolicy

FIXTURES = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures"
CYCLE = "MaxCyclesPassedError"
START = "centrifuge_controller.start"
REQUIREMENT = "reviewed-maintenance-instruction"


def fixture(cls):
    return cls.model_validate_json((FIXTURES / f"{cls.__name__}.json").read_bytes())


def binding(device="hettich", operation=START):
    cap = DeviceCapability(
        device_set="sim-1",
        device_type=device,
        operation=operation,
        parameters_schema={},
        declared_errors=(CYCLE, "DoorOpenError"),
        source_ref="DEVICES.md#hettich-sbs-300-centrifuge",
    )
    action = Action(
        action_id="test-command",
        kind="device",
        operation=operation,
        resources=(device,),
        requirement_ids=(REQUIREMENT,),
    )
    plan = WorkflowPlan(experiment_id="test-fixture", plan_version="rev-a", reason="local trial", actions=(action,))
    validation = ValidationResult(plan_version=plan.plan_version, status="passed", issues=())
    return plan, action, cap, validation


def observed(plan, action, kind, **payload):
    return ExecutionEvent(
        event_id="test-failure",
        run_id="trial",
        sequence=1,
        timestamp=datetime.now(UTC),
        source="local_mock",
        kind=kind,
        plan_version=plan.plan_version,
        action_id=action.action_id,
        device_id=action.resources[0],
        payload={"operation": action.operation, "attempt": 1, **payload},
    )


def cycle_event(plan, action, **payload):
    return observed(plan, action, "chaos.declared_error", error=CYCLE, **payload)


def outage(plan, action, **payload):
    return observed(
        plan, action, "connection.disconnected", error="service_unavailable", outcome="not_dispatched", **payload
    )


def test_documented_cycle_refusal_is_scoped_to_authorized_start_and_first_refusal():
    plan, action, cap, validation = binding()
    policy = RecoveryPolicy(plan, [cap], validation, cycle_requirements={action.action_id: REQUIREMENT}, max_attempts=4)
    fault = ExecutionError(identifier=CYCLE)
    event = cycle_event(plan, action)
    decision = policy.decide(plan, action, fault, event)
    assert decision.response == "acknowledge_max_cycles"
    assert decision.failure == "declared_error"
    assert decision.source_refs == (cap.source_ref, REQUIREMENT)
    assert decision.evidence_ids == (event.event_id,)
    assert "warning" in decision.reason
    assert asyncio.run(policy.handle(plan, action, fault, event)) == decision.response
    assert policy.decide(plan, action, fault, cycle_event(plan, action, attempt=2)).response == "stop"


def test_identical_cycle_name_does_not_authorize_recovery_for_other_devices_or_protocols():
    for device in ("hettich", "vspin"):
        plan, action, cap, validation = binding(device=device)
        policy = RecoveryPolicy(plan, [cap], validation, pre_dispatch_actions=[action.action_id])
        assert policy.decide(plan, action, ExecutionError(CYCLE), cycle_event(plan, action)).response == "stop"
    with pytest.raises(ValueError, match="Hettich start"):
        RecoveryPolicy(plan, [cap], validation, cycle_requirements={action.action_id: REQUIREMENT})


def test_declared_error_or_message_cannot_substitute_for_cycle_identifier():
    plan, action, cap, validation = binding()
    policy = RecoveryPolicy(plan, [cap], validation, cycle_requirements={action.action_id: REQUIREMENT})
    fault = ExecutionError(identifier="DoorOpenError", message=CYCLE)
    event = observed(plan, action, "chaos.declared_error", error="DoorOpenError")
    assert policy.decide(plan, action, fault, event).failure == "declared_error"
    assert policy.decide(plan, action, fault, event).response == "stop"
    for other in (fault, RuntimeError(CYCLE), ParameterError("speed", CYCLE)):
        assert policy.decide(plan, action, other, cycle_event(plan, action)).response == "stop"


def test_fixture_missing_observation_requests_operator_with_evidence():
    plan, cap = fixture(WorkflowPlan), fixture(DeviceCapability)
    state, event, scenario = fixture(LabState), fixture(ExecutionEvent), fixture(FaultScenario)
    validation = ValidationResult(plan_version=plan.plan_version, status="passed", issues=())
    policy = RecoveryPolicy(plan, [cap], validation, pre_dispatch_actions=[scenario.action_id])
    decision = policy.decide(plan, plan.actions[0], OutcomeUnknownError("retract"), event)
    assert decision.response == scenario.expected_response == "escalate"
    assert decision.evidence_ids == state.evidence_ids
    assert "reader" in decision.operator_prompt and "close-carrier" in decision.operator_prompt
    assert "location" in decision.operator_prompt and "Record" in decision.operator_prompt


@pytest.mark.parametrize(
    "attempt,expected",
    [(1, "retry"), (2, "retry"), (3, "stop"), (4, "stop"), (False, "stop"), (0, "stop"), (-1, "stop"), ("1", "stop")],
)
def test_pre_dispatch_budget(attempt, expected):
    plan, action, cap, validation = binding()
    policy = RecoveryPolicy(plan, [cap], validation, max_attempts=3, pre_dispatch_actions=[action.action_id])
    event = outage(plan, action, attempt=attempt)
    decision = policy.decide(plan, action, TransportError(status_code=503), event)
    assert decision.response == expected
    if attempt == 3:
        assert "exhausted" in decision.reason


@pytest.mark.parametrize(
    "kind,outcome",
    [
        ("connection.disconnected", None),
        ("connection.disconnected", "unknown"),
        ("connection.stale", "not_dispatched"),
        ("unrelated", "not_dispatched"),
    ],
)
def test_transport_error_alone_cannot_authorize_retry(kind, outcome):
    plan, action, cap, validation = binding()
    policy = RecoveryPolicy(plan, [cap], validation, pre_dispatch_actions=[action.action_id])
    event = observed(plan, action, kind, error="service_unavailable", outcome=outcome)
    decision = policy.decide(plan, action, TransportError(status_code=503), event)
    assert decision.response == "escalate" and decision.operator_prompt


def test_unknown_sdk_outcome_overrides_apparent_refusal_and_retry_estimates():
    plan, action, cap, validation = binding()
    policy = RecoveryPolicy(plan, [cap], validation, cycle_requirements={action.action_id: REQUIREMENT})
    event = cycle_event(plan, action, predicted_response="recover", estimated_retry_success=1.0)
    decision = policy.decide(plan, action, OutcomeUnknownError("start"), event)
    assert decision.response == "escalate"


def test_hard_guard_vetoes_protocol_permission_even_with_estimated_success():
    plan, action, cap, _ = binding()
    blocked = fixture(ValidationResult).model_copy(update={"plan_version": plan.plan_version})
    policy = RecoveryPolicy(plan, [cap], blocked, cycle_requirements={action.action_id: REQUIREMENT})
    decision = policy.decide(plan, action, ExecutionError(CYCLE), cycle_event(plan, action, estimated_retry_success=1))
    assert decision.response == "stop" and decision.failure == "guard"
    assert blocked.issues[0].remediation in decision.reason
    assert blocked.issues[0].source_ref in decision.source_refs


@pytest.mark.parametrize(
    "changes",
    [
        {"source": "platform"},
        {"source": "replay"},
        {"device_id": "vspin"},
        {"plan_version": "old"},
        {"action_id": "different"},
        {"device_id": None},
    ],
)
def test_mismatched_event_cannot_authorize_recovery(changes):
    plan, action, cap, validation = binding()
    policy = RecoveryPolicy(plan, [cap], validation, cycle_requirements={action.action_id: REQUIREMENT})
    event = cycle_event(plan, action).model_copy(update=changes)
    assert policy.decide(plan, action, ExecutionError(CYCLE), event).response == "stop"


def test_mismatched_plan_action_and_operation_cannot_authorize_recovery():
    plan, action, cap, validation = binding()
    policy = RecoveryPolicy(plan, [cap], validation, cycle_requirements={action.action_id: REQUIREMENT})
    event = cycle_event(plan, action)
    changed_action = action.model_copy(update={"parameters": {"extra": "different"}})
    same_version = plan.model_copy(update={"experiment_id": "different-experiment"})
    for p, a, e in (
        (plan, changed_action, event),
        (same_version, action, event),
        (plan, action, cycle_event(plan, action, operation="other")),
    ):
        assert policy.decide(p, a, ExecutionError(CYCLE), e).response == "stop"


@pytest.mark.parametrize("operation", ["pipettes.aspirate", "pipettes.dispense", "unknown.command"])
def test_unreviewed_commands_and_liquid_transfers_stop_even_before_dispatch(operation):
    plan, action, cap, validation = binding(device="liquid_handler", operation=operation)
    policy = RecoveryPolicy(plan, [cap], validation, pre_dispatch_actions=[action.action_id])
    assert policy.decide(plan, action, TransportError(status_code=503), outage(plan, action)).response == "stop"


def test_permissions_budgets_and_catalog_must_bind_to_reviewed_inputs():
    plan, action, cap, validation = binding()
    for kwargs in (
        {"max_attempts": True},
        {"max_attempts": 0},
        {"max_attempts": 11},
        {"pre_dispatch_actions": ["other"]},
        {"cycle_requirements": {action.action_id: "missing"}},
    ):
        with pytest.raises(ValueError):
            RecoveryPolicy(plan, [cap], validation, **kwargs)
    with pytest.raises(ValueError, match="device set"):
        RecoveryPolicy(plan, [cap, cap.model_copy(update={"device_set": "sim-2"})], validation)
    with pytest.raises(ValueError, match="plan version"):
        RecoveryPolicy(plan, [cap], validation.model_copy(update={"plan_version": "old"}))
    policy = RecoveryPolicy(plan, [cap], validation)
    decision = policy.decide(plan, action, TransportError(status_code=503), outage(plan, action))
    assert decision.response == "stop"


def test_timeout_without_dispatch_evidence_asks_for_state_reconciliation():
    plan, action, cap, validation = binding()
    policy = RecoveryPolicy(plan, [cap], validation, pre_dispatch_actions=[action.action_id])
    event = observed(plan, action, "connection.disconnected", error="timeout")
    decision = policy.decide(plan, action, TimeoutError(), event)
    assert decision.response == "escalate"
    assert decision.operator_prompt and cap.device_type in decision.operator_prompt
