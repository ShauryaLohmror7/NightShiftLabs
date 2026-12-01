"""Predict resource intervals or replan the unstarted remainder at a verified checkpoint."""

from collections.abc import Sequence

from nightshift.contracts import ErrorEnvelope, ExecutionEvent, LabState, Schedule, WorkflowPlan

from ._constraints import ZERO, Issue
from ._events import checkpoint
from ._timeline import make_schedule

__all__ = ["makespans", "replan", "schedule"]


def schedule(plan: WorkflowPlan, state: LabState) -> Schedule | ErrorEnvelope:
    """Schedule an immutable v1 plan from a connected workcell observation."""
    try:
        return make_schedule(plan, state, {}, ZERO)
    except Issue as exc:
        return exc.envelope


def replan(plan: WorkflowPlan, state: LabState, events: Sequence[ExecutionEvent]) -> Schedule | ErrorEnvelope:
    """Pin observed intervals and schedule pending actions after the checkpoint."""
    try:
        fixed, now = checkpoint(plan, state, events)
        return make_schedule(plan, state, fixed, now)
    except Issue as exc:
        return exc.envelope


def makespans(timeline: Schedule, *, action_ids: Sequence[str] | None = None) -> dict[str, float | None]:
    """Report spans between selected action boundaries; a missing comparison stays unavailable."""
    selected = None if action_ids is None else set(action_ids)
    if selected is not None and (not selected or not selected.issubset({i.action_id for i in timeline.intervals})):
        msg = "Select a nonempty subset of scheduled action IDs"
        raise ValueError(msg)

    def span(intervals):
        chosen = [i for i in intervals if selected is None or i.action_id in selected]
        if not chosen or (selected is not None and len(chosen) != len(selected)):
            return None
        return max(i.end_s for i in chosen) - min(i.start_s for i in chosen)

    estimated = timeline.basis == "estimated"
    return {
        "predicted_makespan_s": span(timeline.intervals) if estimated else None,
        "measured_makespan_s": None if estimated else span(timeline.intervals),
        "predicted_sequential_makespan_s": span(timeline.baseline) if estimated else None,
    }
