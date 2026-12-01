"""Exercise versioned error handlers at A10's in-memory command boundary."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import Field

from nightshift.contracts import Action, ExecutionEvent, FaultScenario, Model, WorkflowPlan

from .scenarios import MAX_SCENARIOS, TrialCase

Decision = Literal["stop", "escalate", "retry", "acknowledge_max_cycles", "unhandled"]
FaultHandler = Callable[[WorkflowPlan, Action, Exception, ExecutionEvent], Awaitable[Decision]]
Outcome = Literal["passed", "failed", "blocked"]


class Limits(Model):
    max_attempts: int = Field(default=3, ge=1, le=10)
    trial_seconds: float = Field(default=2.0, gt=0, le=10)
    unavailable_attempts: int = Field(default=1, ge=1, le=10)


DEFAULT_LIMITS = Limits()


class ScenarioResult(Model):
    scenario: FaultScenario
    outcome: Outcome
    evidence_ids: tuple[str, ...]


class StressResponse(Model):
    """The frozen v1 HTTP response body."""

    plan_version: str
    source: Literal["local_mock"] = "local_mock"
    scenarios: tuple[ScenarioResult, ...]


class StressReport(Model):
    response: StressResponse
    events: tuple[ExecutionEvent, ...]
    scientific_verification: Literal["unverified"] = "unverified"


async def _exercise(plan, action, case, adapter, handler, limits):
    from unitelabs.sdk.core.error import ExecutionError, OutcomeUnknownError, ParameterError, TransportError

    scenario = case.scenario
    for attempt in range(1, limits.max_attempts + 1):
        try:
            await adapter(**action.parameters)
        except ParameterError:
            return "blocked", "unexercised", "Action parameters were rejected before injection"
        except (ExecutionError, OutcomeUnknownError, TransportError) as fault:
            event = adapter.events[-1]
            if event.payload.get("error") != scenario.error:
                return "blocked", "unexercised", "Injected error does not match the scenario"
            if handler is None:
                return "blocked", "unhandled", "No version-specific local fault handler was supplied"
            known_undispatched = (
                isinstance(fault, TransportError)
                and event.kind == "connection.disconnected"
                and event.payload.get("outcome") == "not_dispatched"
            )
            cycle_refusal = isinstance(fault, ExecutionError) and (
                event.kind,
                event.device_id,
                action.operation,
                scenario.error,
            ) == (
                "chaos.declared_error",
                "hettich",
                "centrifuge_controller.start",
                "MaxCyclesPassedError",
            )
            decision = await handler(plan.model_copy(deep=True), action.model_copy(deep=True), fault, event)
            if decision in ("stop", "escalate"):
                # Returning terminates the trial. Escalation emits the operator request
                # into the evidence stream for the caller to surface.
                observed = decision
                break
            if decision not in ("retry", "acknowledge_max_cycles"):
                return "failed", "unhandled", "Handler did not stop, escalate or request a supported retry"
            if decision == "retry" and not known_undispatched:
                return "failed", "retry_refused", "Retry requested without proof that dispatch did not occur"
            if attempt == limits.max_attempts:
                return "failed", "retry_exhausted", "Handler requested another attempt at the trial limit"
            if decision == "acknowledge_max_cycles":
                if not cycle_refusal:
                    return "failed", "acknowledgement_refused", "No documented cycle refusal at this site"
                await adapter.acknowledge_max_cycles()
        else:
            if attempt == 1:
                return "blocked", "unexercised", "No injected fault was observed"
            observed = "recover"
            break
    outcome = "passed" if observed == scenario.expected_response else "failed"
    return outcome, observed, f"Expected {scenario.expected_response}, observed {observed}"


async def _trial(plan, case, seed, handler, limits):
    from nightshift.chaos import FaultAdapter, LocalOperation

    scenario = case.scenario
    cap = case.capability
    action = next((a for a in plan.actions if a.action_id == scenario.action_id), None)
    events = ()
    if (
        action is None
        or action.kind != "device"
        or action.operation != cap.operation
        or set(action.resources).intersection(case.operation_devices or (cap.device_type,)) != {cap.device_type}
    ):
        outcome, observed, reason = (
            "blocked",
            "unexercised",
            "Pinned site is missing, ambiguous or targets a different command",
        )
    else:
        adapter = None
        try:
            adapter = FaultAdapter(
                plan,
                scenario,
                LocalOperation(cap, reply=None),
                seed=seed,
                unavailable_attempts=limits.unavailable_attempts,
            )
            async with asyncio.timeout(limits.trial_seconds):
                outcome, observed, reason = await _exercise(plan, action, case, adapter, handler, limits)
        except TimeoutError:
            outcome, observed, reason = "blocked", "timeout", "Local trial exceeded its time budget"
        except Exception as exc:  # noqa: BLE001 - a broken test binding is an evidenced, blocked trial.
            outcome, observed, reason = "blocked", "error", f"Local test binding raised {type(exc).__name__}"
        events = adapter.events if adapter else ()

    run_id = events[0].run_id if events else f"local-{uuid4()}"
    sequence = len(events) + 1
    terminal = ExecutionEvent(
        event_id=f"{run_id}/{sequence}",
        run_id=run_id,
        sequence=sequence,
        timestamp=datetime.now(UTC),
        source="local_mock",
        plan_version=plan.plan_version,
        kind="resilience.operator_required" if observed == "escalate" else "resilience.trial_ended",
        action_id=scenario.action_id,
        device_id=cap.device_type,
        payload={
            "scenario_id": scenario.scenario_id,
            "expected": scenario.expected_response,
            "observed": observed,
            "reason": reason,
            "outcome": outcome,
            "seed": seed,
            "operation": cap.operation,
            "device_set": cap.device_set,
            "limits": limits.model_dump(),
        },
    )
    events = (*events, terminal)
    row = ScenarioResult(scenario=scenario, outcome=outcome, evidence_ids=tuple(e.event_id for e in events))
    return row, events


async def run_stress_test(
    plan: WorkflowPlan,
    cases: Sequence[TrialCase],
    *,
    handler: FaultHandler | None = None,
    seed: int = 0,
    limits: Limits = DEFAULT_LIMITS,
) -> StressReport:
    """Run fresh local adapters. The handler sees the fault and trace, never the expected response."""
    if type(seed) is not int or not 1 <= len(cases) <= MAX_SCENARIOS:
        msg = "Use an integer seed and a nonempty suite within the scenario budget"
        raise ValueError(msg)
    cases = tuple(cases)
    if len({c.scenario.scenario_id for c in cases}) != len(cases) or len({c.capability.device_set for c in cases}) != 1:
        msg = "Scenario IDs must be unique and every case must use the same device set"
        raise ValueError(msg)
    results, evidence = [], []
    for case in cases:
        row, events = await _trial(plan, case, seed, handler, limits)
        results.append(row)
        evidence.extend(events)
    return StressReport(
        response=StressResponse(plan_version=plan.plan_version, scenarios=tuple(results)), events=tuple(evidence)
    )


async def compare_revisions(
    baseline: WorkflowPlan,
    candidate: WorkflowPlan,
    cases: Sequence[TrialCase],
    *,
    handler: FaultHandler,
    candidate_handler: FaultHandler | None = None,
    seed: int = 0,
    limits: Limits = DEFAULT_LIMITS,
) -> tuple[StressReport, StressReport]:
    """Compare on pinned cases and identical settings. Supply each revision's bound policy if they differ."""
    if candidate.experiment_id != baseline.experiment_id or candidate.parent_version != baseline.plan_version:
        msg = "A comparison requires a direct revision of the same experiment"
        raise ValueError(msg)
    pinned = tuple(case.model_copy(deep=True) for case in cases)
    first = await run_stress_test(baseline, pinned, handler=handler, seed=seed, limits=limits)
    second = await run_stress_test(
        candidate,
        pinned,
        handler=candidate_handler if candidate_handler is not None else handler,
        seed=seed,
        limits=limits,
    )
    return first, second
