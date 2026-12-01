"""Offline behavior checks at the same async command boundary used by a phase."""

import inspect
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from unitelabs.sdk.core.error import ExecutionError, OutcomeUnknownError, ParameterError, TransportError

from nightshift.chaos import OBSERVATION_UNAVAILABLE, SERVICE_UNAVAILABLE, FaultAdapter, LocalOperation
from nightshift.contracts import (
    Action,
    Condition,
    DeviceCapability,
    ExecutionEvent,
    FaultScenario,
    OperatorForm,
    WorkflowPlan,
)

FIXTURES = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures"


def fixture(model):
    return model.model_validate_json((FIXTURES / f"{model.__name__}.json").read_bytes())


@pytest.fixture
def site():
    return fixture(WorkflowPlan), fixture(FaultScenario), fixture(DeviceCapability)


def make_trial(site, error, *, seed=42, **options):
    plan, scenario, cap = site
    if scenario.error != error:
        scenario = scenario.model_copy(update={"error": error, "source_ref": "local adapter: synthetic outage"})
    operation = LocalOperation(cap, reply={"fixture": [1]})
    return FaultAdapter(plan, scenario, operation, seed=seed, **options), operation


async def test_same_interface_result_and_validation(site):
    wrapped, operation = make_trial(site, SERVICE_UNAVAILABLE)
    assert inspect.signature(wrapped) == inspect.signature(operation)
    with pytest.raises(TransportError):
        await wrapped()
    direct = await operation()
    returned = await wrapped()
    assert returned == direct == {"fixture": [1]}
    returned["fixture"].clear()
    assert await wrapped() == direct
    for command in (operation, wrapped):
        with pytest.raises(ParameterError):
            await command(unsupported=True)


async def test_seed_replays_injection_schedule_with_distinct_evidence(site):
    async def trace(seed):
        adapter, op = make_trial(site, SERVICE_UNAVAILABLE, seed=seed, attempt_window=5, unavailable_attempts=2)
        for _ in range(7):
            try:
                await adapter()
            except TransportError as exc:
                assert exc.status_code == 503
                assert exc.data == {"code": "api/service-unavailable"}
        events = adapter.events
        assert op.call_count == 5
        assert len({e.run_id for e in events}) == 1
        assert len({e.event_id for e in events}) == 7
        assert [e.sequence for e in events] == list(range(1, 8))
        for e in events:
            assert ExecutionEvent.model_validate_json(e.model_dump_json()) == e
            assert e.source == "local_mock"
            assert (e.plan_version, e.action_id, e.device_id) == ("v1", "close-carrier", "reader")
        return [e.kind for e in events], {e.event_id for e in events}

    kinds, ids = await trace(0)
    repeated, new_ids = await trace(0)
    assert kinds == repeated
    assert ids.isdisjoint(new_ids)
    assert kinds != (await trace(1))[0]


async def test_same_loss_exposes_blind_retry_and_confirms_revised_escalation(site):
    plan, scenario, cap = site

    # Exercise just the retry limit and operator branch of these two local plan fixtures.
    async def run(version):
        adapter, op = make_trial((version, scenario, cap), OBSERVATION_UNAVAILABLE)
        handoff = AsyncMock()
        target, *followups = version.actions
        for _ in range(target.max_iterations):
            try:
                await adapter(**target.parameters)
            except OutcomeUnknownError as exc:
                assert (exc.device, exc.module, exc.command) == ("reader", "carrier_controller", "retract")
                observed = {"outcome": "unknown"}
            else:
                observed = {"outcome": "returned"}
            until = target.repeat_until
            if until and observed[until.field] == until.equals:
                break
        for action in followups:
            if action.kind == "operator" and observed[action.when.field] == action.when.equals:
                await handoff(action.form.prompt, adapter.events[-1].event_id)
        assert op.call_count <= 1
        return adapter.events, handoff

    target = plan.actions[0]
    repeat = Condition(action_id=target.action_id, field="outcome", equals="returned")
    unsafe_target = target.model_copy(update={"repeat_until": repeat, "max_iterations": 2})
    baseline = plan.model_copy(update={"actions": (unsafe_target,)})
    unsafe, ignored = await run(baseline)
    assert [e.kind for e in unsafe] == ["connection.stale", "chaos.replay_blocked"]
    ignored.assert_not_awaited()

    form = OperatorForm(prompt="Check the carrier position.", fields_schema={"type": "object"})
    inspect_carrier = Action(
        action_id="inspect",
        kind="operator",
        operation="inspect_carrier",
        requirement_ids=target.requirement_ids,
        form=form,
        when=Condition(action_id=target.action_id, field="outcome", equals="unknown"),
    )
    revised = WorkflowPlan(
        experiment_id=plan.experiment_id,
        plan_version="v2",
        parent_version=baseline.plan_version,
        actions=(target, inspect_carrier),
        changed_action_ids=(target.action_id, "inspect"),
        reason="Escalate a lost observation",
        evidence_ids=(unsafe[-1].event_id,),
    )
    safe, handoff = await run(revised)
    assert scenario.expected_response == "escalate"
    assert [e.kind for e in safe] == ["connection.stale"]
    handoff.assert_awaited_once_with(form.prompt, safe[0].event_id)
    assert unsafe[0].payload == safe[0].payload
    assert (unsafe[0].plan_version, safe[0].plan_version) == (baseline.plan_version, revised.plan_version)


async def test_lost_reply_looks_unknown_for_both_possible_effects(site):
    counts = set()
    for seed in range(12):
        adapter, op = make_trial(site, OBSERVATION_UNAVAILABLE, seed=seed)
        with pytest.raises(OutcomeUnknownError):
            await adapter()
        counts.add(op.call_count)
        with pytest.raises(ValueError, match="no documented"):
            await adapter.acknowledge_max_cycles()
        assert [e.kind for e in adapter.events] == ["connection.stale"]
        assert adapter.events[0].payload["outcome"] == "unknown"
    assert counts == {0, 1}


async def test_declared_cycle_error_carries_sdk_identifier_and_stays_active(site):
    plan, scenario, cap = site
    # Capability values follow A05's operation-scoped Hettich catalog entry.
    hettich = cap.model_copy(
        update={
            "device_type": "hettich",
            "operation": "centrifuge_controller.start",
            "declared_errors": ("DoorOpenError", "RunInProgressError", "NoRotorError", "MaxCyclesPassedError"),
            "source_ref": "DEVICES.md#hettich-sbs-300-centrifuge",
        }
    )
    action = plan.actions[0].model_copy(
        update={
            "action_id": "spin",
            "operation": hettich.operation,
            "resources": ("hettich",),
            "expected_effects": {},
        }
    )
    plan = plan.model_copy(update={"actions": (action,)})
    scenario = scenario.model_copy(
        update={
            "action_id": "spin",
            "error": "MaxCyclesPassedError",
            "source_ref": hettich.source_ref,
        }
    )
    adapter, op = make_trial((plan, scenario, hettich), scenario.error)
    with pytest.raises(ValueError, match="No active cycle refusal"):
        await adapter.acknowledge_max_cycles()
    for _ in range(2):
        with pytest.raises(ExecutionError) as fault:
            await adapter()
        assert fault.value.identifier == scenario.error
    assert op.call_count == 0
    assert all(
        e.kind == "chaos.declared_error" and e.payload["capability_ref"] == hettich.source_ref for e in adapter.events
    )

    await adapter.acknowledge_max_cycles()
    assert await adapter() == {"fixture": [1]}
    assert op.call_count == 1
    assert [e.kind for e in adapter.events[-2:]] == ["chaos.fault_cleared", "mock.operation_returned"]
    assert adapter.events[-2].payload["recovery_operation"] == "error_controller.acknowledge_max_cycles"
    with pytest.raises(ValueError, match="No active cycle refusal"):
        await adapter.acknowledge_max_cycles()


async def test_invalid_arguments_do_not_consume_seeded_fault(site):
    plan, scenario, cap = site
    cap = cap.model_copy(
        update={
            "parameters_schema": {
                "type": "object",
                "properties": {"x": {"type": "integer"}},
                "required": ["x"],
                "additionalProperties": False,
            }
        }
    )
    wrapped, op = make_trial((plan, scenario, cap), SERVICE_UNAVAILABLE)
    for command in (op, wrapped):
        with pytest.raises(ParameterError) as fault:
            await command(x="invalid")
        assert fault.value.parameter == "x"
    assert not wrapped.events
    with pytest.raises(TransportError):
        await wrapped(x=1)
    assert wrapped.events[0].payload["attempt"] == 1
    assert await wrapped(x=1) == await op(x=1)


@pytest.mark.parametrize("change", ["wrong_device", "wrong_action", "wrong_command", "undeclared", "live_callable"])
def test_invalid_bindings_fail_closed(site, change):
    plan, scenario, cap = site
    if change == "wrong_device":
        cap = cap.model_copy(update={"device_type": "hettich"})
    elif change == "wrong_command":
        cap = cap.model_copy(update={"operation": "carrier_controller.extend"})
    elif change == "wrong_action":
        scenario = scenario.model_copy(update={"action_id": "other-site"})
    elif change == "undeclared":
        scenario = scenario.model_copy(update={"error": "MaxCyclesPassedError"})
    op = LocalOperation(cap, reply=None)
    if change == "live_callable":
        sentinel = AsyncMock()
        with pytest.raises(TypeError, match="in-memory"):
            FaultAdapter(plan, scenario, sentinel, seed=1)
        sentinel.assert_not_called()
    else:
        with pytest.raises(ValueError):
            FaultAdapter(plan, scenario, op, seed=1)
    assert op.call_count == 0


@pytest.mark.parametrize("options", [{"seed": True}, {"attempt_window": 0}, {"unavailable_attempts": -1}])
def test_bad_trial_bounds_rejected(site, options):
    with pytest.raises(ValueError, match="attempt bounds"):
        make_trial(site, OBSERVATION_UNAVAILABLE, **options)


async def test_transient_exhaustion_stops_without_dispatch(site):
    adapter, op = make_trial(site, SERVICE_UNAVAILABLE, unavailable_attempts=3)
    for _ in range(3):
        with pytest.raises(TransportError):
            await adapter()
    assert op.call_count == 0
    assert [e.payload["outcome"] for e in adapter.events] == ["not_dispatched"] * 3
