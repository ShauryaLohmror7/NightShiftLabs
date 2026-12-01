"""Assess A10 local command failures without executing recovery operations."""

from collections.abc import Collection, Mapping, Sequence
from typing import Literal

from unitelabs.sdk.core.error import ExecutionError, OutcomeUnknownError, ParameterError, TransportError

from nightshift.contracts import Action, DeviceCapability, ExecutionEvent, Model, ValidationResult, WorkflowPlan

Response = Literal["stop", "escalate", "retry", "acknowledge_max_cycles"]
Failure = Literal[
    "guard",
    "evidence_mismatch",
    "outcome_unknown",
    "parameter_error",
    "declared_error",
    "pre_dispatch_outage",
    "unclassified",
]
HETTICH_START = ("hettich", "centrifuge_controller.start")
# These individual commands can be reissued in an authorized trial *only* after
# A10 positively records that the previous invocation never reached dispatch.
PRE_DISPATCH_SITES = frozenset(
    {
        HETTICH_START,
        ("hettich", "centrifuge_controller.get_config"),
        ("reader", "carrier_controller.extend"),
        ("reader", "carrier_controller.retract"),
        ("reader", "measurement_controller.read_absorbance"),
        ("bioshake", "clamp_controller.secure"),
        ("bioshake", "clamp_controller.release"),
        ("bioshake", "shaker_controller.start_for_time"),
    }
)


class RecoveryDecision(Model):
    """Advisory response with the fault event and reason for the phase or operator."""

    response: Response
    failure: Failure
    reason: str
    evidence_ids: tuple[str, ...]
    source_refs: tuple[str, ...] = ()
    operator_prompt: str | None = None


def _classify(error: Exception, event: ExecutionEvent, capability: DeviceCapability) -> Failure:
    payload = event.payload
    if (
        isinstance(error, (OutcomeUnknownError, TimeoutError))
        or event.kind in {"connection.stale", "chaos.replay_blocked"}
        or payload.get("outcome") == "unknown"
    ):
        return "outcome_unknown"
    if isinstance(error, TransportError):
        if (
            error.status_code == 503
            and event.kind == "connection.disconnected"
            and payload.get("error") == "service_unavailable"
            and payload.get("outcome") == "not_dispatched"
        ):
            return "pre_dispatch_outage"
        return "outcome_unknown"
    if isinstance(error, ParameterError):
        return "parameter_error"
    if (
        isinstance(error, ExecutionError)
        and event.kind == "chaos.declared_error"
        and error.identifier == payload.get("error")
        and error.identifier in capability.declared_errors
        and payload.get("outcome") is None
    ):
        return "declared_error"
    return "unclassified"


class RecoveryPolicy:
    """Bind the plan, checkpoint verdict and protocol permissions for a local trial.

    cycle_requirements maps a start action to its reviewed requirement permitting
    maintenance acknowledgement. pre_dispatch_actions names reviewed sites where
    the protocol permits another invocation after positive non-dispatch evidence.
    """

    def __init__(
        self,
        plan: WorkflowPlan,
        capabilities: Sequence[DeviceCapability],
        validation: ValidationResult,
        *,
        cycle_requirements: Mapping[str, str] | None = None,
        pre_dispatch_actions: Collection[str] = (),
        max_attempts: int = 2,
    ) -> None:
        if type(max_attempts) is not int or not 1 <= max_attempts <= 10:
            msg = "max_attempts must be an integer from 1 to 10, including the initial attempt"
            raise ValueError(msg)
        if validation.plan_version != plan.plan_version:
            msg = "Validation must belong to this plan version"
            raise ValueError(msg)
        self._plan = plan.model_copy(deep=True)
        self._validation = validation.model_copy(deep=True)
        self._capabilities = {(c.device_type, c.operation): c.model_copy(deep=True) for c in capabilities}
        if len({c.device_set for c in capabilities}) > 1 or len(self._capabilities) != len(capabilities):
            msg = "Use unique capabilities from one device set"
            raise ValueError(msg)
        self._cycles = dict(cycle_requirements or {})
        self._pre_dispatch = frozenset(pre_dispatch_actions)
        self._max_attempts = max_attempts
        self._actions = {a.action_id: a for a in self._plan.actions}
        if (self._pre_dispatch | self._cycles.keys()) - self._actions.keys():
            msg = "Recovery permissions must refer to actions in the bound plan"
            raise ValueError(msg)
        for action_id, requirement in self._cycles.items():
            action = self._actions[action_id]
            if (
                action.operation != HETTICH_START[1]
                or HETTICH_START[0] not in action.resources
                or requirement not in action.requirement_ids
            ):
                msg = "Cycle acknowledgement requires a Hettich start with a linked protocol requirement"
                raise ValueError(msg)

    def decide(self, plan: WorkflowPlan, action: Action, error: Exception, event: ExecutionEvent) -> RecoveryDecision:
        """Evaluate the latest local fault. A10 supplies a one-based attempt count."""
        evidence = (event.event_id,)
        action_id = action.action_id
        if plan != self._plan or self._actions.get(action_id) != action or event.plan_version != plan.plan_version:
            return RecoveryDecision(
                response="stop",
                failure="evidence_mismatch",
                evidence_ids=evidence,
                reason="The fault, action and reviewed plan must refer to the same revision.",
            )
        if self._validation.status != "passed":
            issues = self._validation.issues
            return RecoveryDecision(
                response="stop",
                failure="guard",
                evidence_ids=evidence,
                reason="Recovery blocked by validation. " + " ".join(i.remediation for i in issues),
                source_refs=tuple(i.source_ref for i in issues),
            )
        site = (event.device_id, action.operation)
        cap = self._capabilities.get(site)
        if (
            event.source != "local_mock"
            or event.action_id != action_id
            or action.kind != "device"
            or cap is None
            or event.device_id not in action.resources
        ):
            return RecoveryDecision(
                response="stop",
                failure="evidence_mismatch",
                evidence_ids=evidence,
                reason="Bind the observed local fault to its planned device and capability.",
            )

        operation = event.payload.get("operation")
        if operation is not None and operation != action.operation:
            return RecoveryDecision(
                response="stop",
                failure="evidence_mismatch",
                evidence_ids=evidence,
                reason="The fault event identifies a different operation.",
            )
        failure = _classify(error, event, cap)
        if failure == "outcome_unknown":
            object_id = f"plate {event.plate_id}" if event.plate_id else "any affected labware"
            return RecoveryDecision(
                response="escalate",
                failure=failure,
                evidence_ids=evidence,
                reason="The command may already have taken effect.",
                operator_prompt=(
                    f"Pause at {action_id}. Check the state of {event.device_id}, the location of "
                    f"{object_id}, and whether {action.operation} completed. Record the observations "
                    "for the phase before resuming."
                ),
            )
        if operation is None:
            return RecoveryDecision(
                response="stop",
                failure="evidence_mismatch",
                evidence_ids=evidence,
                reason="The event does not identify the planned operation.",
            )
        cycle_refusal = (
            failure == "declared_error" and site == HETTICH_START and event.payload["error"] == "MaxCyclesPassedError"
        )
        if cycle_refusal and action_id in self._cycles:
            response = "acknowledge_max_cycles"
            sources = (cap.source_ref, self._cycles[action_id])
            reason = (
                "Log the maintenance warning. After verifying the spin guards, acknowledge the cycle refusal. "
                "Start the spin once only after the acknowledgement returns successfully."
            )
        elif failure == "pre_dispatch_outage" and site in PRE_DISPATCH_SITES and action_id in self._pre_dispatch:
            response = "retry"
            sources = ("nightshift/chaos/adapter.py",)
            reason = "The adapter confirmed non-dispatch. Recheck the phase guards before the next invocation."
        else:
            if failure == "declared_error":
                explanation = f"{event.device_id} reported {event.payload['error']} on {action.operation}."
            elif failure == "pre_dispatch_outage":
                explanation = f"The policy has no approved pre-dispatch retry for {action_id}."
            elif failure == "parameter_error":
                explanation = f"Validate the parameters for {action_id} before revising the plan."
            else:
                explanation = f"The observed failure at {action_id} has no documented recovery."
            return RecoveryDecision(
                response="stop",
                failure=failure,
                evidence_ids=evidence,
                reason=f"{explanation} Stop at the phase checkpoint and apply its verified safe-state procedure.",
                source_refs=(cap.source_ref,) if failure == "declared_error" else (),
            )

        attempt = event.payload.get("attempt")
        if type(attempt) is not int or attempt < 1:
            return RecoveryDecision(
                response="stop",
                failure="evidence_mismatch",
                evidence_ids=evidence,
                reason="The failed invocation needs a positive integer attempt number.",
            )
        if attempt >= self._max_attempts or (cycle_refusal and attempt > 1):
            return RecoveryDecision(
                response="stop",
                failure=failure,
                evidence_ids=evidence,
                source_refs=sources,
                reason="Retry budget exhausted. Stop the phase and verify the safe state.",
            )
        return RecoveryDecision(
            response=response, failure=failure, evidence_ids=evidence, source_refs=sources, reason=reason
        )

    async def handle(self, plan: WorkflowPlan, action: Action, error: Exception, event: ExecutionEvent) -> Response:
        """Implement A11's asynchronous FaultHandler callback."""
        return self.decide(plan, action, error, event).response
