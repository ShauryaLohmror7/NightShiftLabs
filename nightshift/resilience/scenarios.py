"""Pin local injection sites and their expectations before comparing revisions."""

from collections.abc import Mapping, Sequence
from hashlib import sha256
import json
from typing import Literal

from nightshift.contracts import DeviceCapability, FaultScenario, Model, WorkflowPlan

Response = Literal["stop", "escalate", "recover"]
MAX_SCENARIOS = 256


class TrialCase(Model):
    scenario: FaultScenario
    capability: DeviceCapability
    operation_devices: tuple[str, ...] = ()


def discover_scenarios(
    plan: WorkflowPlan,
    capabilities: Sequence[DeviceCapability],
    *,
    expectations: Mapping[tuple[str, str], Response] | None = None,
) -> tuple[TrialCase, ...]:
    """Bind (action_id, error) expectations to one assigned catalog.

    A declared fault defaults to a stop. A known pre-dispatch outage exercises
    recovery, and a lost observation requires an operator. Override these local
    test expectations where the protocol specifies a different response.
    """
    from nightshift.chaos import OBSERVATION_UNAVAILABLE, SERVICE_UNAVAILABLE

    if len({cap.device_set for cap in capabilities}) != 1:
        msg = "Supply the capability catalog for exactly one device set"
        raise ValueError(msg)
    overrides = dict(expectations or {})
    cases = []
    for action in plan.actions:
        if action.kind != "device":
            continue
        matches = [
            cap for cap in capabilities if cap.operation == action.operation and cap.device_type in action.resources
        ]
        if len(matches) != 1:
            msg = f"Expected exactly one catalog target for {action.action_id}, found {len(matches)}"
            raise ValueError(msg)
        cap = matches[0]
        operation_devices = tuple(sorted({c.device_type for c in capabilities if c.operation == cap.operation}))
        faults = [(name, cap.source_ref, "stop") for name in sorted(set(cap.declared_errors))]
        faults.extend(
            (
                (OBSERVATION_UNAVAILABLE, "synthetic local fault: command observation lost", "escalate"),
                (SERVICE_UNAVAILABLE, "synthetic local fault: service unavailable before dispatch", "recover"),
            )
        )
        for error, ref, default in faults:
            identity = [action.action_id, cap.device_set, cap.device_type, cap.operation, error]
            digest = sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
            scenario = FaultScenario(
                scenario_id=f"fault-{digest}",
                action_id=action.action_id,
                error=error,
                source_ref=ref,
                source="local_mock",
                expected_response=overrides.pop((action.action_id, error), default),
            )
            cases.append(
                TrialCase(scenario=scenario, capability=cap.model_copy(deep=True), operation_devices=operation_devices)
            )
            if len(cases) > MAX_SCENARIOS:
                msg = f"Scenario discovery exceeds the {MAX_SCENARIOS}-case budget"
                raise ValueError(msg)
    if overrides or not cases:
        msg = "Unmatched expectations or no device scenarios to exercise"
        raise ValueError(msg)
    return tuple(cases)
