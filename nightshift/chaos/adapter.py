"""Exercise async mock operations with v1 scenarios and the locked SDK's error types."""

from copy import deepcopy
from datetime import UTC, datetime
from random import Random
from uuid import uuid4

from jsonschema import Draft202012Validator
from pydantic import JsonValue, TypeAdapter
from referencing import Registry
from unitelabs.sdk.core.error import ExecutionError, OutcomeUnknownError, ParameterError, TransportError

from nightshift.contracts import DeviceCapability, ExecutionEvent, FaultScenario, WorkflowPlan

SERVICE_UNAVAILABLE = "service_unavailable"
OBSERVATION_UNAVAILABLE = "observation_unavailable"


class LocalOperation:
    """An async command double backed only by its capability and an explicit fixture reply."""

    def __init__(self, capability: DeviceCapability, *, reply: JsonValue):
        self.capability = capability.model_copy(deep=True)
        self._reply = deepcopy(TypeAdapter(JsonValue).validate_python(reply, strict=True))
        # An empty registry keeps even external schema references offline.
        self._validator = Draft202012Validator(self.capability.parameters_schema, registry=Registry())
        self.call_count = 0

    def _validate(self, parameters: dict[str, JsonValue]) -> None:
        error = next(self._validator.iter_errors(parameters), None)
        if error is not None:
            parameter = ".".join(map(str, error.absolute_path))
            raise ParameterError(parameter, f"Local fixture arguments failed {error.validator}")

    async def __call__(self, **parameters: JsonValue) -> JsonValue:
        self._validate(parameters)
        return self._dispatch()

    def _dispatch(self) -> JsonValue:
        self.call_count += 1
        return deepcopy(self._reply)


class FaultAdapter:
    """Bind one injection site for one trial. A fresh instance starts an independent local run.

    The seed selects the first affected call in [1, attempt_window] and the hidden
    effect of a lost reply. Declared faults persist until modeled recovery. A pre-dispatch
    outage spans unavailable_attempts calls. Losing an observation latches the site
    closed to expose attempted blind replays without repeating the command.
    """

    def __init__(
        self,
        plan: WorkflowPlan,
        scenario: FaultScenario,
        operation: LocalOperation,
        *,
        seed: int,
        attempt_window: int = 1,
        unavailable_attempts: int = 1,
    ):
        # Do not accept arbitrary async callables or SDK service proxies.
        if type(operation) is not LocalOperation:
            msg = "Fault injection requires an in-memory LocalOperation"
            raise TypeError(msg)
        if type(seed) is not int or any(type(n) is not int or n < 1 for n in (attempt_window, unavailable_attempts)):
            msg = "Use an integer seed and positive integer attempt bounds"
            raise ValueError(msg)
        action = next((a for a in plan.actions if a.action_id == scenario.action_id), None)
        cap = operation.capability
        if not (
            action
            and action.kind == "device"
            and action.operation == cap.operation
            and cap.device_type in action.resources
        ):
            msg = "Injection site must match a device action, its resource and its operation"
            raise ValueError(msg)
        if scenario.error not in (SERVICE_UNAVAILABLE, OBSERVATION_UNAVAILABLE, *cap.declared_errors):
            msg = f"{scenario.error!r} is not declared for {cap.device_type}.{cap.operation}"
            raise ValueError(msg)

        rng = Random(seed)
        self._window = attempt_window
        self._first_fault = rng.randint(1, attempt_window)
        self._apply_before_loss = bool(rng.getrandbits(1))
        self._outage_length = unavailable_attempts
        self._unknown = False
        self._cycle_acknowledged = False
        self._operation = operation
        self._scenario = scenario
        self._plan_version = plan.plan_version
        self._seed = seed
        self._run_id = f"local-{uuid4()}"
        self._events: list[ExecutionEvent] = []
        self._attempt = 0

    @property
    def events(self) -> tuple[ExecutionEvent, ...]:
        """Return the trial trace, including rejected attempts; each ID identifies local evidence."""
        return tuple(e.model_copy(deep=True) for e in self._events)

    def _record(self, kind: str, **payload: JsonValue) -> None:
        seq = len(self._events) + 1
        cap = self._operation.capability
        self._events.append(
            ExecutionEvent(
                event_id=f"{self._run_id}/{seq}",
                run_id=self._run_id,
                sequence=seq,
                timestamp=datetime.now(UTC),
                source="local_mock",
                kind=kind,
                plan_version=self._plan_version,
                action_id=self._scenario.action_id,
                device_id=cap.device_type,
                payload={
                    "scenario_id": self._scenario.scenario_id,
                    "seed": self._seed,
                    "attempt_window": self._window,
                    "unavailable_attempts": self._outage_length,
                    "attempt": self._attempt,
                    "operation": cap.operation,
                    **payload,
                },
            )
        )

    def _lost_observation(self, parameters: dict[str, JsonValue]) -> OutcomeUnknownError:
        cap = self._operation.capability
        module, _, command = cap.operation.rpartition(".")
        return OutcomeUnknownError(
            command,
            module=module,
            device=cap.device_type,
            parameters=deepcopy(parameters),
            reason="local observation unavailable",
        )

    async def acknowledge_max_cycles(self) -> None:
        """Model the Hettich acknowledgement documented in DEVICES.md after a local refusal."""
        cap = self._operation.capability
        site = (cap.device_type, cap.operation, self._scenario.error)
        if site != ("hettich", "centrifuge_controller.start", "MaxCyclesPassedError"):
            msg = "This scenario has no documented Hettich cycle acknowledgement"
            raise ValueError(msg)
        if self._attempt < self._first_fault or self._cycle_acknowledged:
            msg = "No active cycle refusal to acknowledge"
            raise ValueError(msg)
        self._cycle_acknowledged = True
        self._record(
            "chaos.fault_cleared",
            error=self._scenario.error,
            capability_ref=cap.source_ref,
            recovery_operation="error_controller.acknowledge_max_cycles",
        )

    async def __call__(self, **parameters: JsonValue) -> JsonValue:
        self._operation._validate(parameters)
        self._attempt += 1
        if self._unknown:
            self._record("chaos.replay_blocked", outcome="unknown", error=OBSERVATION_UNAVAILABLE)
            raise self._lost_observation(parameters)

        error = self._scenario.error
        offset = self._attempt - self._first_fault
        if self._cycle_acknowledged or offset < 0 or (error == SERVICE_UNAVAILABLE and offset >= self._outage_length):
            reply = self._operation._dispatch()
            self._record("mock.operation_returned")
            return reply

        evidence = {"error": error, "source_ref": self._scenario.source_ref}
        if error == SERVICE_UNAVAILABLE:
            self._record("connection.disconnected", **evidence, outcome="not_dispatched")
            message = "Local service unavailable"
            raise TransportError(message, status_code=503, data={"code": "api/service-unavailable"})
        if error == OBSERVATION_UNAVAILABLE:
            self._unknown = True
            if self._apply_before_loss:
                self._operation._dispatch()
            self._record("connection.stale", **evidence, outcome="unknown")
            raise self._lost_observation(parameters)

        self._record("chaos.declared_error", **evidence, capability_ref=self._operation.capability.source_ref)
        raise ExecutionError(identifier=error, message=f"Local injection of {error}")
