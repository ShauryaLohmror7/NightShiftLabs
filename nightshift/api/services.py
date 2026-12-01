"""Backend composition hooks. Platform commands and credentials belong to A15."""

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


def installed_services(mode="local_mock") -> Services:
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
        from nightshift.local_execution import respond_mock, start_mock
    except ModuleNotFoundError as error:
        if error.name != "nightshift.local_execution":
            raise
    else:
        services = replace(services, start_mock=start_mock, respond_mock=respond_mock)
    return services
