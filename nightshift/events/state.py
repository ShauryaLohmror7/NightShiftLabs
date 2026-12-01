"""Presentation of observation age and source, independent of SSE activity."""

from datetime import datetime, timedelta
from typing import Literal

from nightshift.contracts import LabState, Origin


def observation_connection(
    state: LabState, *, now: datetime, stale_after: timedelta,
) -> Literal["connected", "stale", "disconnected"]:
    """Classify this observation against the live clock (or the replay playhead)."""
    if stale_after <= timedelta(0) or now.utcoffset() is None:
        raise ValueError("Supply a positive stale interval and a timezone-aware clock")
    if state.connection != "connected":
        return state.connection
    age = now - state.timestamp
    return "connected" if timedelta(0) <= age < stale_after else "stale"


def mode_label(source: Origin, *, replay: bool = False) -> str:
    label = {"platform": "PLATFORM SIMULATION", "local_mock": "LOCAL MOCK", "replay": "REPLAY"}[source]
    return f"REPLAY · {label}" if replay and source != "replay" else label
