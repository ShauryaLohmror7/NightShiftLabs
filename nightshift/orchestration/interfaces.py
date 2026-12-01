"""In-process bindings for the frozen v1 facades. Only A15 supplies a platform controller."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field, PositiveFloat, PositiveInt

from nightshift.contracts import (
    DeviceCapability,
    Document,
    ErrorEnvelope,
    ExecutionEvent,
    ExperimentResult,
    ExperimentSpec,
    LabState,
    Schedule,
    Text,
    ValidationIssue,
    ValidationResult,
    WorkflowPlan,
)

Mode = Literal["local_mock", "platform"]
RunStatus = Literal["queued", "running", "awaiting_operator", "blocked", "completed", "stopped", "failed"]
Catalog = tuple[DeviceCapability, ...]
Issues = tuple[ValidationIssue, ...]
Gate = ValidationResult | ErrorEnvelope
StressCheck = Callable[[ExperimentSpec, WorkflowPlan, Catalog, LabState], Gate | dict]
LocalCheck = Callable[[ExperimentSpec, WorkflowPlan, Catalog, LabState], Gate]


class Planner(Protocol):
    def __call__(
        self, spec: ExperimentSpec, capabilities: Catalog, *, previous: WorkflowPlan | None, issues: Issues
    ) -> WorkflowPlan | ErrorEnvelope: ...


class Guardian(Protocol):
    def __call__(
        self,
        spec: ExperimentSpec,
        plan: WorkflowPlan,
        capabilities: Catalog,
        state: LabState,
        *,
        schedule: Schedule | None = None,
    ) -> Gate: ...


class Limits(Document):
    max_plans: PositiveInt = 3
    max_repairs: int = Field(default=3, ge=0)
    max_seconds: PositiveFloat = 120.0
    max_tokens: PositiveInt | None = None


class Rejection(Document):
    stage: str
    plan_version: str | None
    owner: str
    error: ErrorEnvelope


class Checkpoint(Document):
    """Serializable snapshot for storage and reconciliation. The terminal report carries the scientific verdict."""

    run_id: Text
    experiment_id: Text
    mode: Mode
    stage: str = "INTAKE"
    spec: ExperimentSpec | None = None
    versions: tuple[WorkflowPlan, ...] = ()
    schedule: Schedule | None = None
    validation: ValidationResult | None = None
    plan_attempts: int = 0
    repairs: int = 0
    rejections: tuple[Rejection, ...] = ()
    tokens_used: int | None = None
    owner: str | None = None
    error: ErrorEnvelope | None = None
    blocked_at: str | None = None
    execution_key: str | None = None
    receipt: str | None = None
    execution_status: RunStatus | None = None
    events: tuple[ExecutionEvent, ...] = ()
    observations: tuple[ExecutionEvent, ...] = ()
    report: ExperimentResult | None = None


@dataclass(frozen=True)
class ExecutionRequest:
    run_id: str
    mode: Mode
    idempotency_key: str
    spec: ExperimentSpec
    plan: WorkflowPlan
    schedule: Schedule
    artifact: object


class ObservationBatch(Document):
    run_id: Text
    plan_version: Text
    source: Mode
    status: RunStatus
    events: tuple[ExecutionEvent, ...]


class Executor(Protocol):
    def submit(self, request: ExecutionRequest) -> str: ...

    def observe(self, receipt: str, after: int) -> ObservationBatch: ...


class Controller(Executor, Protocol):
    def authorize(self, request: ExecutionRequest) -> bool: ...


class ScheduledCompiler(Protocol):
    def __call__(
        self, spec: ExperimentSpec, plan: WorkflowPlan, verdict: ValidationResult, out: Path, /, *, schedule: Schedule
    ) -> object: ...


class ScheduledCompilerRepair(Protocol):
    def __call__(
        self,
        spec: ExperimentSpec,
        plan: WorkflowPlan,
        verdict: ValidationResult,
        out: Path,
        error: ErrorEnvelope,
        /,
        *,
        schedule: Schedule,
    ) -> object: ...


@dataclass(frozen=True, kw_only=True)
class Services:
    extract_spec: Callable[[str, str], ExperimentSpec | ErrorEnvelope]
    build_plan: Planner
    validate: Guardian
    local_mock: LocalCheck
    chaos: StressCheck
    schedule: Callable[[WorkflowPlan, LabState], Schedule | ErrorEnvelope]
    compile_plan: Callable[[ExperimentSpec, WorkflowPlan, ValidationResult, Path], object] | ScheduledCompiler
    check: Callable[[ExperimentSpec, WorkflowPlan, Schedule, object], Gate]
    local_executor: Executor
    verify: Callable[[ExperimentSpec, WorkflowPlan, ObservationBatch], ExperimentResult | ErrorEnvelope]
    controller: Controller | None = None
    repair_schedule: (
        Callable[[WorkflowPlan, LabState, Schedule | None, ErrorEnvelope], Schedule | ErrorEnvelope] | None
    ) = None
    repair_compilation: (
        Callable[[ExperimentSpec, WorkflowPlan, ValidationResult, Path, ErrorEnvelope], object]
        | ScheduledCompilerRepair
        | None
    ) = None
