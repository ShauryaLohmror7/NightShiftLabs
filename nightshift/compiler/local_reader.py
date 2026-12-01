"""Explicit reader boundary for in-process, local-mock compiler runs."""

from collections.abc import Callable, Awaitable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from nightshift.contracts import ExperimentSpec, LabState, WorkflowPlan
from nightshift.guardian import guard_action


@dataclass(frozen=True)
class LocalReader:
    """Supply a fresh snapshot and the reader steps bound to that same mock workcell."""

    observe: Callable[[], LabState]
    extend_carrier: Callable[[str], Awaitable[None]]
    retract_carrier: Callable[[str], Awaitable[None]]
    read_absorbance: Callable[..., Awaitable[dict[str, float]]]


_reader: ContextVar[LocalReader] = ContextVar("nightshift_compiler_local_reader")


@contextmanager
def bind_local_reader(reader: LocalReader) -> Iterator[None]:
    """Bind the reader fixture for one run and its child phases."""
    token = _reader.set(reader)
    try:
        yield
    finally:
        _reader.reset(token)


def checked_reader(spec: ExperimentSpec, plan: WorkflowPlan, action_id: str) -> LocalReader:
    """Recheck the action with Guardian immediately before dispatch to the bound fixture."""
    reader = _reader.get(None)
    if reader is None:
        msg = "Local reader workflow requires an explicitly bound fixture"
        raise RuntimeError(msg)
    snapshot = reader.observe()
    if not isinstance(snapshot, LabState) or snapshot.source != "local_mock":
        msg = "Local reader workflow requires a local_mock observation"
        raise RuntimeError(msg)
    issues = guard_action(spec, plan, action_id, snapshot)
    if issues:
        msg = f"Stopped before {action_id}: " + ", ".join(issue.rule_id for issue in issues)
        raise RuntimeError(msg)
    return reader


def checked_reader_json(spec_json: str, plan_json: str, action_id: str) -> LocalReader:
    """Resolve the mock-only bundle's immutable wire documents at the bound host."""
    spec = ExperimentSpec.model_validate_json(spec_json)
    plan = WorkflowPlan.model_validate_json(plan_json)
    return checked_reader(spec, plan, action_id)
