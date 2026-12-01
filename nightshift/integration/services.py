"""Bind offline worker facades to B02's synchronous callback signatures."""

import asyncio
import os
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from importlib import import_module
from typing import TYPE_CHECKING

from nightshift.contracts import ErrorEnvelope, LabState, Schedule, ValidationIssue, ValidationResult

if TYPE_CHECKING:
    from nightshift.api.services import Services
    from nightshift.resilience import FaultHandler, StressReport


def _optional(package):
    """Missing workers disable their callback. Surface broken installed packages."""
    name = f"nightshift.{package}"
    try:
        return import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name and not name.startswith(f"{error.name}."):
            raise
        return None


def _reader_fixture():
    # An explicit, closed inventory for this bench fixture. No other devices,
    # masses, state or observations are implied by a protocol or proposed plan.
    return LabState(
        timestamp=datetime(2026, 12, 1, 10, tzinfo=UTC),
        source="local_mock",
        connection="connected",
        plate_locations={"fixture-plate": "IN_1"},
        resource_states={"reader.carrier": "extended"},
        evidence_ids=("local_mock:reader-bench-v1:inventory", "local_mock:reader-bench-v1:carrier"),
    )


def local_mock_services(
    *,
    device_set: str | None = None,
    state: LabState | None = None,
    fault_handler: "FaultHandler | None" = None,
    record_stress_report: "Callable[[StressReport], None] | None" = None,
) -> "Services":
    """Create B02 services for local fixture analysis and explicit, persisted mock runs.

    A caller may provide a different local snapshot for a mock bench, independent
    of the protocol. State is copied once at configuration and per evaluation.
    B02's sync routes invoke stress_test in a worker thread with no running loop.
    """
    from nightshift.api.errors import Problem
    from nightshift.api.models import StressResult
    from nightshift.api.services import Services

    snapshot = _reader_fixture() if state is None else LabState.model_validate_json(state.model_dump_json())
    if snapshot.source != "local_mock" or not snapshot.evidence_ids:
        msg = "Local services require a local_mock snapshot with fixture evidence IDs."
        raise ValueError(msg)
    scope = device_set if device_set is not None else os.environ.get("DEVICE_SET", "sim-1")

    intake = _optional("intake")
    planner = _optional("planning")
    capabilities = _optional("capabilities")
    guardian = _optional("guardian")
    resilience = _optional("resilience")
    chaos = _optional("chaos")
    scheduler = _optional("scheduling")

    def catalog():
        try:
            return capabilities.catalog(scope)
        except ValueError as exc:
            raise Problem(503, "integration.catalog", "Configure a catalog for the assigned device set.") from exc

    def validate(spec, plan, *, schedule=None):
        result = guardian.validate(spec, plan, catalog(), snapshot.model_copy(deep=True), schedule=schedule)
        provenance = ValidationIssue(
            rule_id="integration.local_mock",
            severity="warning",
            expected="local fixture validation",
            actual={
                "source": snapshot.source,
                "device_set": scope,
                "connection": snapshot.connection,
                "timestamp": snapshot.timestamp.isoformat(),
                "evidence_ids": list(snapshot.evidence_ids),
            },
            source_ref=snapshot.evidence_ids[0],
            remediation="Use current controller observations for platform review.",
        )
        return result.model_copy(update={"issues": (*result.issues, provenance)})

    def plan(spec, previous, reason):
        try:
            if previous is None:
                return planner.build_plan(spec, catalog())
            findings = validate(spec, previous)
            candidate = planner.build_plan(spec, catalog(), previous=previous, issues=findings.issues)
        except planner.PlanningError as exc:
            envelope = exc.envelope
            raise Problem(422, envelope.code, envelope.message, envelope.issues) from exc
        # A04 hashes reason with the actions and parent. B02 requires an exact
        # match to the submitted reason. Never relabel a content-addressed plan.
        if candidate.reason != reason:
            issue = ValidationIssue(
                rule_id="planning.revision_reason",
                severity="error",
                expected=candidate.reason,
                actual=reason,
                source_ref=previous.plan_version,
                remediation="Resubmit this parent with the planner's evidence-linked reason.",
            )
            raise Problem(409, issue.rule_id, issue.remediation, (issue,))
        return candidate

    def require_valid(spec, plan, *, schedule=None):
        result = validate(spec, plan, schedule=schedule)
        if result.status != "passed":
            raise Problem(422, "validation." + result.status, "Resolve the local Guardian findings.", result.issues)

    def stress_test(spec, plan):
        require_valid(spec, plan)
        try:
            cases = resilience.discover_scenarios(plan, catalog())
        except ValueError as exc:
            raise Problem(422, "stress.discovery", str(exc)) from exc
        report = asyncio.run(resilience.run_stress_test(plan, cases, handler=fault_handler))
        response = StressResult.model_validate_json(report.response.model_dump_json())
        if record_stress_report is not None:
            record_stress_report(report)
        return response

    def schedule(spec, plan):
        require_valid(spec, plan)
        state = snapshot.model_copy(deep=True)
        if "operation_duration_estimates_s" in state.resource_states:
            gate = _optional("runner._gates")
            if gate is None:
                raise Problem(503, "integration.runner", "Install the local runner for operation duration estimates.")
            # A02 projects fixture estimates onto this revision. B02 persists the returned schedule itself.
            candidate = gate.scheduled(plan, state, record=lambda *_args, **_kwargs: None)
        else:
            candidate = scheduler.schedule(plan, state)
        if isinstance(candidate, ErrorEnvelope):
            raise Problem(422, candidate.code, candidate.message, candidate.issues)
        if isinstance(candidate, ValidationResult) and candidate.status != "passed":
            raise Problem(422, "schedule." + candidate.status, "Resolve the scheduler findings.", candidate.issues)
        if not isinstance(candidate, Schedule) or candidate.basis != "estimated":
            raise Problem(503, "schedule.contract", "The local scheduler must return an estimated v1 candidate.")
        require_valid(spec, plan, schedule=candidate)
        return candidate

    can_validate = capabilities is not None and guardian is not None
    # A10 imports B04 at module load. Analysis also runs in checkouts without storage.
    execution = _optional("local_execution") if can_validate and _optional("storage") is not None else None
    return Services(
        extract_spec=intake.extract_spec if intake is not None else None,
        plan=plan if planner is not None and can_validate else None,
        validate=validate if can_validate else None,
        stress_test=stress_test if can_validate and resilience is not None and chaos is not None else None,
        schedule=schedule if can_validate and scheduler is not None else None,
        start_mock=partial(execution.start_mock, state=snapshot, device_set=scope) if execution is not None else None,
        respond_mock=execution.respond_mock if execution is not None else None,
    )


def configured_planning_services(services: "Services", *, device_set: str) -> "Services":
    """Enable model planning only under explicit server configuration from B01's local-mode branch."""
    if os.getenv("NIGHTSHIFT_OPENAI_PLANNING") != "1":
        return services

    from nightshift.api.errors import Problem

    try:
        from nightshift.evidence import ArtifactArchive
        from nightshift.model_api import Budget

        from .openai import openai_planning_services
    except ImportError:
        raise Problem(503, "model.dependencies", "Install the server model planning dependencies.") from None

    try:
        model = os.environ["NIGHTSHIFT_OPENAI_MODEL"]
        budget = Budget.model_validate_json(os.environ["NIGHTSHIFT_OPENAI_BUDGET"])
    except (KeyError, ValueError):
        raise Problem(
            503, "model.configuration", "Configure NIGHTSHIFT_OPENAI_MODEL and NIGHTSHIFT_OPENAI_BUDGET."
        ) from None
    return openai_planning_services(
        services,
        device_set=device_set,
        use_openai=True,
        model=model,
        budget=budget,
        journal=ArtifactArchive(os.getenv("NIGHTSHIFT_PLANNING_JOURNAL", "instance/planning-evidence")),
    )
