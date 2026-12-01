"""Explicit offline integration gate for a checkout with the published upstream facades."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

from nightshift.capabilities import catalog
from nightshift.chaos import FaultAdapter, LocalOperation
from nightshift.contracts import FaultScenario
from nightshift.controller import Controller
from nightshift.guardian import validate
from nightshift.intake import extract_spec
from nightshift.orchestration import QueueController, observe_run, orchestrate
from nightshift.verification import verify_result

from unitelabs.sdk.core.error import OutcomeUnknownError

from test_runtime import Bench, fixture, passed


def test_published_modules_repair_and_reconcile_a_local_queue(tmp_path, monkeypatch):
    bench = Bench(tmp_path)
    protocol = "Retract the empty reader carrier. RESULT keys: carrier_retracted."
    mode = "local_mock"
    # This platform fixture only names its local SQLite queue. It has no deploy, start or device methods.
    platform = SimpleNamespace(assignment=("fixture", "sim-1"), source=mode)
    queue = Controller(tmp_path / "queue.sqlite", platform, lambda *_: ("fixture", "fixture-revision"))
    executor = QueueController(queue, "fixture-actor", lambda _: False)
    monkeypatch.delenv("DEVICE_SET", raising=False)

    def plan(spec, capabilities, *, previous, issues):
        candidate = bench.revise(previous, "carrier_controller.retract")
        action = candidate.actions[0]
        effects = {}
        if previous is not None:
            assert "result.missing" in {i.rule_id for i in issues}
            effects["output_keys"] = list(spec.output_keys)
        action = action.model_copy(
            update={
                "requirement_ids": tuple(r.requirement_id for r in spec.requirements),
                "expected_effects": effects,
            }
        )
        return candidate.model_copy(update={"experiment_id": spec.experiment_id, "actions": (action,)})

    def operation(plan, capabilities):
        (action,) = plan.actions
        (capability,) = (
            c for c in capabilities if c.operation == action.operation and c.device_type in action.resources
        )
        return LocalOperation(capability, reply=None)

    def mock(spec, plan, capabilities, state):
        command = operation(plan, capabilities)
        asyncio.run(command(**plan.actions[0].parameters))
        assert command.call_count == 1
        return passed(plan)

    escalations = []

    def stress(spec, plan, capabilities, state):
        scenario = fixture(FaultScenario)
        trial = FaultAdapter(plan, scenario, operation(plan, capabilities), seed=7)
        try:
            asyncio.run(trial(**plan.actions[0].parameters))
        except OutcomeUnknownError:
            escalations.append(trial.events[-1].event_id)
        evidence = [event.event_id for event in trial.events]
        escalated = bool(escalations and escalations[-1] in evidence)
        row = {
            "scenario": scenario.model_dump(mode="json"),
            "outcome": "passed" if escalated else "failed",
            "evidence_ids": evidence,
        }
        return {"source": mode, "plan_version": plan.plan_version, "scenarios": [row]}

    def verify(spec, plan, batch):
        return verify_result(
            spec,
            plan,
            run_id=batch.run_id,
            source=batch.source,
            run_status=batch.status,
            reported={},
            events=batch.events,
            checks={},
        )

    services = replace(
        bench.services,
        extract_spec=extract_spec,
        build_plan=plan,
        validate=validate,
        local_mock=mock,
        chaos=stress,
        local_executor=executor,
        verify=verify,
    )
    state = bench.state.model_copy(update={"plate_locations": {}, "resource_states": {"reader.carrier": "extended"}})
    pending = orchestrate(
        "carrier-check",
        protocol,
        run_id="preparation",
        services=services,
        state=state,
        capabilities=catalog("sim-1"),
        output_dir=tmp_path,
    )
    assert (pending.stage, pending.execution_status, pending.repairs) == ("OBSERVE", "queued", 1), pending.error
    assert [p.plan_version for p in pending.versions] == ["v1", "v2"]
    assert pending.observations == tuple(queue.events(pending.receipt))
    (stress_event,) = (e for e in pending.events if e.kind == "orchestration.stress_test")
    assert stress_event.payload["scenarios"][0]["evidence_ids"] == escalations
    queue.release("fixture-actor", pending.receipt, "Test withdrew the queued local job before start.")
    done = observe_run(pending, services=services)
    assert done.report.run_status == "stopped" and done.report.verification == "unverified"
    assert done.observations == tuple(queue.events(pending.receipt))
    assert {e.source for e in done.observations} == {"local_mock"}
