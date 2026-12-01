"""Bounded preparation loop and a separate, single-dispatch execution path."""

from __future__ import annotations

import hashlib
import inspect
import json
import time
from collections.abc import Callable
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Never
from uuid import uuid4

from pydantic import ValidationError

from nightshift.contracts import (
    ErrorEnvelope,
    ExecutionEvent,
    ExperimentResult,
    ExperimentSpec,
    LabState,
    Schedule,
    ValidationIssue,
    ValidationResult,
    WorkflowPlan,
)

from .interfaces import Catalog, Checkpoint, ExecutionRequest, Limits, Mode, ObservationBatch, Rejection, Services
from .stress import StressReport

DEFAULT_LIMITS = Limits()


@dataclass(frozen=True)
class CallBudget:
    """Remaining preparation allowance at adapter entry, for request timeouts and model token caps."""

    timeout_s: float
    tokens_remaining: int | None


_allowance: ContextVar[CallBudget | None] = ContextVar("nightshift_preparation_allowance", default=None)


def current_budget() -> CallBudget | None:
    return _allowance.get()


OWNERS = {
    "INTAKE": "intake",
    "PLAN": "planning",
    "VALIDATE": "guardian",
    "LOCAL_MOCK": "chaos",
    "CHAOS": "chaos",
    "SCHEDULE": "scheduling",
    "REVALIDATE": "guardian",
    "COMPILE": "compiler",
    "CHECK": "compiler",
    "APPROVAL": "controller",
    "EXECUTE": "controller",
    "OBSERVE": "controller",
    "VERIFY": "verification",
}


class Failure(Exception):
    def __init__(self, owner: str, error: ErrorEnvelope, *, repairable: bool = False):
        super().__init__(error.code)
        self.owner = owner
        self.error = error
        self.repairable = repairable


def stop(owner: str, code: str, message: str) -> Never:
    raise Failure(owner, ErrorEnvelope(code=code, message=message)) from None


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def repair_owner(stage: str, issues: tuple[ValidationIssue, ...]) -> str:
    """Honor domain-qualified rules. An unknown observation always needs reconciliation."""
    domains = {issue.rule_id.split(".")[0].lower() for issue in issues if issue.severity != "warning"}
    rules = {i.rule_id for i in issues}
    if "spec.ambiguity" in rules or domains & {"ambiguity", "intake"}:
        return "intake"
    if (
        rules & {"schema.catalog", "capability.scope"}
        or domains & {"catalog", "discovery"}
        or any(i.rule_id.startswith("capability.") and i.severity == "unknown" for i in issues)
    ):
        return "capabilities"
    if domains & {"state", "workcell", "location"} and any(i.severity == "unknown" for i in issues):
        return "workcell"
    if "chaos" in domains and any(i.severity == "unknown" for i in issues):
        return "chaos"
    if stage in {"SCHEDULE", "REVALIDATE"}:
        return "scheduling"
    if stage in {"COMPILE", "CHECK"}:
        return "compiler"
    return "planning"


def adapter_failure(stage: str, error: ErrorEnvelope) -> Failure:
    if stage not in {"PLAN", "SCHEDULE", "CHECK", "COMPILE", "VALIDATE", "LOCAL_MOCK", "CHAOS", "REVALIDATE"}:
        return Failure(OWNERS[stage], error)
    external = {"state_unknown": "workcell", "missing_capability": "capabilities", "ambiguity": "intake"}
    if error.code in external:
        return Failure(external[error.code], error)
    if error.issues:
        owner = repair_owner(stage, error.issues)
        return Failure(owner, error, repairable=not any(i.severity == "unknown" for i in error.issues))
    return Failure(OWNERS[stage], error, repairable=stage in {"SCHEDULE", "CHECK", "COMPILE"})


def checked(value, cls):
    """Round-trip at module boundaries, including models built via unchecked model_copy(update=...)."""
    if not isinstance(value, cls):
        msg = f"expected {cls.__name__}"
        raise TypeError(msg)
    return cls.model_validate_json(value.model_dump_json())


def _compiler_options(compiler, args, schedule):
    """Pass the selected schedule to adapters that explicitly accept it as an extra keyword."""
    try:
        bound = inspect.signature(compiler).bind_partial(*args)
    except (TypeError, ValueError):
        return {}  # Some existing positional callables have opaque signatures.
    parameter = bound.signature.parameters.get("schedule")
    if (
        parameter
        and parameter.kind in (inspect.Parameter.KEYWORD_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        and "schedule" not in bound.arguments
    ):
        return {"schedule": schedule}
    return {}


class _Run:
    def __init__(self, snapshot, services, limits, save, clock, tokens):
        self.s = snapshot
        self.services = services
        self.limits = limits
        self.save = save
        self.clock = clock
        self.tokens = tokens
        self.deadline = clock() + limits.max_seconds
        self.fingerprints = set()
        self.failures = set()

    def update(self, **fields):
        self.s = self.s.model_copy(update=fields)

    def persist(self):
        if self.save is not None:
            self.save(self.s.model_copy(deep=True))

    def event(self, kind, **payload):
        if not self.s.versions:
            # Wire events require a real plan version. Pre-plan state is recorded by the checkpoint sink.
            return
        event = ExecutionEvent(
            event_id=str(uuid4()),
            run_id=self.s.run_id,
            sequence=len(self.s.events) + 1,
            timestamp=datetime.now(UTC),
            source="local_mock",
            kind="orchestration." + kind,
            plan_version=self.s.versions[-1].plan_version,
            payload=payload,
        )
        self.update(events=(*self.s.events, event))

    def enter(self, stage):
        self.update(stage=stage)
        self.event("stage", stage=stage)
        self.persist()

    def budget(self):
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            stop("orchestration", "time_budget", "Preparation deadline reached.")
        if self.tokens is None:
            if self.limits.max_tokens is not None:
                stop("orchestration", "usage_unavailable", "Provide a run-scoped token meter.")
            return CallBudget(remaining, None)
        try:
            used = self.tokens()
        except Exception:  # noqa: BLE001 - A failed meter must close the budget gate.
            used = None
        if type(used) is not int or used < (self.s.tokens_used or 0):
            stop("orchestration", "usage_unavailable", "Run token usage must be a nondecreasing count.")
        self.update(tokens_used=used)
        if self.limits.max_tokens is not None and used >= self.limits.max_tokens:
            stop("orchestration", "token_budget", "Run token budget reached.")
        return CallBudget(remaining, self.limits.max_tokens - used if self.limits.max_tokens is not None else None)

    def call(self, fn, *args, expected=None, **kwargs):
        # Adapters can mutate nested dicts in frozen v1 models. Give each one detached inputs and outputs.
        stage = self.s.stage
        allowance = None if stage in {"EXECUTE", "OBSERVE", "VERIFY"} else self.budget()
        token = _allowance.set(allowance)
        try:
            value = fn(*deepcopy(args), **deepcopy(kwargs))
            if isinstance(value, ErrorEnvelope):
                raise adapter_failure(stage, checked(value, ErrorEnvelope))
            return checked(value, expected) if expected is not None else deepcopy(value)
        except Failure:
            raise
        except PermissionError:
            if stage in {"APPROVAL", "EXECUTE", "OBSERVE"}:
                stop("controller", "unauthorized", "Controller access to this version was denied.")
            stop(OWNERS[stage], "access_denied", f"{stage} requires access from its owner.")
        except ValidationError as exc:
            if stage != "PLAN":
                stop(OWNERS[stage], "invalid_document", f"{stage} returned invalid v1 data.")
            issues = tuple(
                ValidationIssue(
                    rule_id="plan.schema",
                    severity="error",
                    expected="valid v1 WorkflowPlan",
                    actual={"path": list(item["loc"]), "violation": item["type"]},
                    source_ref="contracts/v1/schema.json",
                    remediation="Correct the indicated plan field.",
                )
                for item in exc.errors(include_input=False, include_context=False)
            )
            raise Failure(
                OWNERS[stage],
                ErrorEnvelope(code="invalid_plan", message="Invalid candidate plan.", issues=issues),
                repairable=True,
            ) from None
        except Exception as exc:  # noqa: BLE001 - Unknown adapter outcomes are terminal.
            # External exception messages can contain credentials. Never copy them into the event stream.
            stop(OWNERS[stage], "adapter_error", f"{stage} raised {type(exc).__name__}. Inspect its owner logs.")
        finally:
            _allowance.reset(token)

    def gate(self, fn, *args, **kwargs):
        plan = self.s.versions[-1]
        value = self.call(fn, *args, **kwargs)
        try:
            if self.s.stage == "CHAOS" and isinstance(value, dict):
                stress = StressReport.from_wire(value)
                result = stress.verdict({a.action_id for a in plan.actions})
                if stress.plan_version == plan.plan_version:
                    self.event("stress_test", **stress.model_dump(mode="json"))
            else:
                result = checked(value, ValidationResult)
        except (ValueError, TypeError):
            stop(OWNERS[self.s.stage], "invalid_document", "Gate returned invalid v1 evidence.")
        if result.plan_version != plan.plan_version:
            stop(OWNERS[self.s.stage], "version_mismatch", "Gate verdict belongs to a different plan.")
        self.event("verdict", stage=self.s.stage, **result.model_dump(mode="json"))
        if result.status != "passed":
            owner = repair_owner(self.s.stage, result.issues)
            error = ErrorEnvelope(
                code="gate_" + result.status, message=f"{self.s.stage} {result.status}.", issues=result.issues
            )
            repairable = result.status == "failed" and not any(i.severity == "unknown" for i in result.issues)
            raise Failure(owner, error, repairable=repairable)
        return result

    def plan(self, catalog, issues):
        if self.s.plan_attempts >= self.limits.max_plans:
            stop("planning", "plan_budget", "Candidate plan limit reached. Review the rejected revisions.")
        self.update(plan_attempts=self.s.plan_attempts + 1)
        previous = self.s.versions[-1] if self.s.versions else None
        plan = self.call(
            self.services.build_plan, self.s.spec, catalog, previous=previous, issues=issues, expected=WorkflowPlan
        )
        if (
            plan.experiment_id != self.s.experiment_id
            or plan.parent_version != (previous.plan_version if previous else None)
            or any(p.plan_version == plan.plan_version for p in self.s.versions)
        ):
            stop("planning", "invalid_lineage", "Return a new version of this experiment with the current parent.")
        self.update(versions=(*self.s.versions, plan), schedule=None, validation=None)
        actions = sorted((a.model_dump(mode="json") for a in plan.actions), key=lambda a: a["action_id"])
        for action in actions:
            for field in ("resources", "requirement_ids", "depends_on"):
                action[field].sort()
        fingerprint = digest(actions)
        before = {a.action_id: a for a in previous.actions} if previous else {}
        after = {a.action_id: a for a in plan.actions}
        changed = sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))
        self.event(
            "revision",
            parent_version=plan.parent_version,
            reason=plan.reason,
            action_hash=fingerprint,
            changed_action_ids=changed,
            evidence_ids=list(plan.evidence_ids),
        )
        if fingerprint in self.fingerprints:
            stop("planning", "repeated_plan", "Candidate repeats a prior action graph. Review repair evidence.")
        self.fingerprints.add(fingerprint)
        return plan

    def retry(self, failure):
        stage = self.s.stage
        rejection = Rejection(
            stage=stage,
            plan_version=self.s.versions[-1].plan_version if self.s.versions else None,
            owner=failure.owner,
            error=failure.error,
        )
        self.update(rejections=(*self.s.rejections, rejection))
        self.event("rejection", stage=stage, owner=failure.owner, error=failure.error.model_dump(mode="json"))
        repair_stages = {"planning": "PLAN"}
        if self.services.repair_schedule:
            repair_stages["scheduling"] = "SCHEDULE"
        if self.services.repair_compilation:
            repair_stages["compiler"] = "COMPILE"
        if not failure.repairable or failure.owner not in repair_stages:
            raise failure
        # Different revision IDs or source citations can describe the same unresolved violation.
        violations = sorted(
            digest(i.model_dump(include={"rule_id", "action_id", "severity", "expected", "actual"}))
            for i in failure.error.issues
        )
        fingerprint = digest([stage, failure.owner, failure.error.code, violations])
        if fingerprint in self.failures:
            raise Failure(
                failure.owner,
                ErrorEnvelope(code="repeated_failure", message=failure.error.message, issues=failure.error.issues),
            )
        if self.s.repairs >= self.limits.max_repairs:
            raise Failure(
                failure.owner,
                ErrorEnvelope(code="repair_budget", message=failure.error.message, issues=failure.error.issues),
            )
        self.failures.add(fingerprint)
        self.update(repairs=self.s.repairs + 1)
        return repair_stages[failure.owner]

    def prepare(self, catalog, state, output_dir):
        stage = "PLAN"
        error = None
        while True:
            self.enter(stage)
            try:
                if stage == "PLAN":
                    plan = self.plan(catalog, error.issues if error else ())
                    stage = "VALIDATE"
                elif stage in {"VALIDATE", "LOCAL_MOCK", "CHAOS"}:
                    fn, following = {
                        "VALIDATE": (self.services.validate, "LOCAL_MOCK"),
                        "LOCAL_MOCK": (self.services.local_mock, "CHAOS"),
                        "CHAOS": (self.services.chaos, "SCHEDULE"),
                    }[stage]
                    self.gate(fn, self.s.spec, plan, catalog, state)
                    stage = following
                elif stage == "SCHEDULE":
                    if error:
                        scheduled = self.call(
                            self.services.repair_schedule, plan, state, self.s.schedule, error, expected=Schedule
                        )
                    else:
                        scheduled = self.call(self.services.schedule, plan, state, expected=Schedule)
                    if scheduled.plan_version != plan.plan_version:
                        stop("scheduling", "version_mismatch", "Schedule belongs to a different plan.")
                    self.update(schedule=scheduled, validation=None)
                    stage = "REVALIDATE"
                elif stage == "REVALIDATE":
                    verdict = self.gate(
                        self.services.validate, self.s.spec, plan, catalog, state, schedule=self.s.schedule
                    )
                    self.update(validation=verdict)
                    stage = "COMPILE"
                elif stage == "COMPILE":
                    args = self.s.spec, plan, self.s.validation, output_dir
                    compiler = self.services.compile_plan
                    if error:
                        compiler = self.services.repair_compilation
                        args = (*args, error)
                    artifact = self.call(compiler, *args, **_compiler_options(compiler, args, self.s.schedule))
                    if artifact is None:
                        stop("compiler", "missing_artifact", "Compiler returned no artifact to check.")
                    stage = "CHECK"
                elif stage == "CHECK":
                    self.gate(self.services.check, self.s.spec, plan, self.s.schedule, artifact)
                    self.budget()
                    return artifact
                else:
                    msg = f"Unknown preparation stage {stage}"
                    raise ValueError(msg)
                error = None
            except Failure as failure:
                stage = self.retry(failure)
                error = failure.error

    def execute(self, artifact, state):
        plan = self.s.versions[-1]
        key = digest([self.s.experiment_id, self.s.run_id, self.s.mode, plan.plan_version])
        self.update(execution_key=key)
        request = ExecutionRequest(self.s.run_id, self.s.mode, key, self.s.spec, plan, self.s.schedule, artifact)
        self.enter("APPROVAL")
        executor = self.services.local_executor
        if self.s.mode == "platform":
            executor = self.services.controller
            if executor is None:
                stop("controller", "unauthorized", "An A15 controller must authorize this version.")
            if state.source != "platform" or state.connection != "connected":
                stop("workcell", "state_unknown", "Supply connected, platform-observed workcell state.")
            if self.call(executor.authorize, request) is not True:
                stop("controller", "unauthorized", "Controller declined this version.")
        self.enter("EXECUTE")
        self.budget()
        receipt = self.call(executor.submit, request)
        if not isinstance(receipt, str) or not receipt.strip():
            stop("controller", "unknown_receipt", "Reconcile the submission using its idempotency key.")
        self.update(receipt=receipt)
        self.enter("OBSERVE")
        self.observe(executor)

    def observe(self, executor):
        plan = self.s.versions[-1]
        previous = self.s.observations
        batch = self.call(executor.observe, self.s.receipt, len(previous), expected=ObservationBatch)
        identity = (self.s.receipt, plan.plan_version, self.s.mode)
        if (batch.run_id, batch.plan_version, batch.source) != identity or self.s.receipt == self.s.run_id:
            stop("controller", "invalid_observation", "Check execution stream identity and provenance.")
        ids = {e.event_id for e in previous}
        for seq, event in enumerate(batch.events, len(previous) + 1):
            if (
                (event.run_id, event.plan_version, event.source) != identity
                or event.sequence != seq
                or event.event_id in ids
            ):
                stop("controller", "invalid_observation", "Check observation identity, sequence and provenance.")
            ids.add(event.event_id)
        observations = (*previous, *batch.events)
        self.update(observations=observations, execution_status=batch.status)
        if batch.status not in {"completed", "stopped", "failed"}:
            self.persist()
            return
        if not observations:
            stop("controller", "missing_observations", "Collect evidence from the terminal execution receipt.")
        self.enter("VERIFY")
        evidence = batch.model_copy(update={"events": observations})
        report = self.call(self.services.verify, self.s.spec, plan, evidence, expected=ExperimentResult)
        if (report.experiment_id, report.run_id, report.plan_version, report.source, report.run_status) != (
            self.s.experiment_id,
            *identity,
            batch.status,
        ):
            stop("verification", "invalid_report", "Report must match the observed run, version and terminal status.")
        # A03 output_keys is a union across protocol branches. A14 checks the applicable result shape.
        if report.verification == "passed" and (
            set(report.evidence_by_requirement) != {r.requirement_id for r in self.s.spec.requirements}
            or any(set(refs) - ids for refs in report.evidence_by_requirement.values())
        ):
            stop("verification", "missing_evidence", "A pass needs run observations for each requirement.")
        self.update(report=report)
        self.enter("REPORT")

    def block(self, failure):
        self.update(blocked_at=self.s.stage, owner=failure.owner, error=failure.error)
        self.event("blocked", stage=self.s.stage, owner=failure.owner, error=failure.error.model_dump(mode="json"))
        self.enter("BLOCKED")


def orchestrate(
    experiment_id: str,
    protocol_text: str,
    *,
    run_id: str,
    services: Services,
    capabilities: Catalog,
    state: LabState,
    output_dir: Path,
    mode: Mode = "local_mock",
    limits: Limits = DEFAULT_LIMITS,
    checkpoint: Callable[[Checkpoint], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    tokens_used: Callable[[], int] | None = None,
) -> Checkpoint:
    """Run a new experiment. Use one run-scoped usage meter and an atomic checkpoint sink in the backend.

    Synchronous adapters must bound their own I/O. Time and usage are checked between preparation
    calls and before dispatch. After dispatch, reconcile by receipt/key and never automatically resubmit.
    A failing checkpoint sink propagates to the caller before any further side effect.
    """
    s = Checkpoint(run_id=run_id, experiment_id=experiment_id, mode=mode)
    run = _Run(s, services, limits, checkpoint, clock, tokens_used)
    state, capabilities = deepcopy((state, capabilities))
    try:
        run.enter("INTAKE")
        spec = run.call(services.extract_spec, experiment_id, protocol_text, expected=ExperimentSpec)
        if (spec.experiment_id, spec.protocol_text) != (experiment_id, protocol_text):
            stop("intake", "changed_input", "Intake must preserve the original experiment and protocol.")
        run.update(spec=spec)
        if spec.ambiguities:
            stop("intake", "ambiguity", "Clarify the unresolved requirements: " + " ".join(spec.ambiguities))
        artifact = run.prepare(capabilities, state, Path(output_dir))
        run.execute(artifact, state)
    except Failure as failure:
        run.block(failure)
    return run.s


def observe_run(
    snapshot: Checkpoint,
    *,
    services: Services,
    checkpoint: Callable[[Checkpoint], None] | None = None,
) -> Checkpoint:
    """Poll an existing receipt once, using a trusted backend snapshot and authenticated read access.

    Storage serializes polling by run and commits the snapshot before publishing new events.
    Re-reading an earlier cursor retrieves the same execution evidence from the controller.
    """
    snapshot = checked(snapshot, Checkpoint)
    if snapshot.stage != "OBSERVE" or not snapshot.receipt or not snapshot.versions or not snapshot.spec:
        msg = "observation requires a pending execution checkpoint"
        raise ValueError(msg)
    run = _Run(snapshot, services, Limits(), checkpoint, time.monotonic, None)
    executor = services.controller if snapshot.mode == "platform" else services.local_executor
    try:
        if executor is None:
            stop("controller", "unauthorized", "An authenticated controller binding is required.")
        run.observe(executor)
    except Failure as failure:
        run.block(failure)
    return run.s
