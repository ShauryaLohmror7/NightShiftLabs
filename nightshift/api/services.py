"""Backend composition hooks. Platform commands and credentials belong to A15."""

import os
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from nightshift.contracts import ExperimentSpec, Fields, Schedule, ValidationResult, WorkflowPlan

from .models import StressResult

if TYPE_CHECKING:
    from nightshift.storage import SQLiteStore


@dataclass(frozen=True)
class Services:
    extract_spec: Callable[[str, str], ExperimentSpec] | None = None
    plan: Callable[[ExperimentSpec, WorkflowPlan | None, str | None], WorkflowPlan] | None = None
    validate: Callable[[ExperimentSpec, WorkflowPlan], ValidationResult] | None = None
    stress_test: Callable[[ExperimentSpec, WorkflowPlan], StressResult] | None = None
    schedule: Callable[[ExperimentSpec, WorkflowPlan], Schedule] | None = None

    # These synchronous callbacks stage local mock work in the supplied B04 transaction.
    # An exception must roll back both the local operation and its idempotency receipt.
    start_mock: Callable[["SQLiteStore", str, WorkflowPlan], None] | None = None
    respond_mock: Callable[["SQLiteStore", str, str, Fields], None] | None = None


def installed_services(mode="local_mock", *, stress_events=None) -> Services:
    """Discover server-side adapters in this checkout, keeping device modes independent."""
    try:
        from nightshift.intake import extract_spec
    except ModuleNotFoundError as error:
        if error.name != "nightshift.intake":
            raise
        extract_spec = None

    services = Services(extract_spec=extract_spec)
    if mode != "local_mock":
        return services

    try:
        from nightshift.integration import configured_planning_services, local_mock_services
    except ModuleNotFoundError as error:
        if error.name != "nightshift.integration":
            raise
        return services

    # A09 binds planning, scheduling and A10 execution to one attributed
    # local bench. The catalog scope alone never opens a device connection.
    scope = os.getenv("DEVICE_SET", "sim-1")
    services = configured_planning_services(local_mock_services(device_set=scope), device_set=scope)
    if stress_events is None or services.stress_test is None:
        return services

    from nightshift.capabilities import catalog
    from nightshift.recovery import RecoveryPolicy

    def stress_test(spec, plan):
        verdict = services.validate(spec, plan)
        # Reviewed plans grant no automatic retry or maintenance permissions.
        policy = RecoveryPolicy(plan, catalog(scope), verdict)
        trial = local_mock_services(
            device_set=scope, fault_handler=policy.handle,
            record_stress_report=lambda report: stress_events.extend(report.events),
        )
        return trial.stress_test(spec, plan)

    return replace(services, stress_test=stress_test)
