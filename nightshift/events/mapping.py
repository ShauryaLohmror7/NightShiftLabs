"""Map controller evidence and local engine observations onto the frozen v1 contract."""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from nightshift.contracts import ExecutionEvent, Fields, LabState

# The organizer's scripts/run.py terminal and operator states.
RUN_STATUS = {
    "SCHEDULED": "queued",
    "RUNNING": "running",
    "PAUSED": "awaiting_operator",
    "AWAITING_INPUT": "awaiting_operator",
    "COMPLETED": "completed",
    "FAILED": "failed",
    "CRASHED": "failed",
    "CANCELLED": "stopped",
}


def _identity(*parts: str) -> str:
    if any(not isinstance(part, str) or not part.strip() for part in parts):
        raise ValueError("An event needs a stable identifier from its producer")
    return str(uuid5(NAMESPACE_URL, json.dumps(["nightshift/events/v1", *parts])))


def _text(record: Mapping[str, object], key: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid {key}")
    return value


def _timestamp(record: Mapping[str, object], key: str) -> datetime:
    value = datetime.fromisoformat(_text(record, key))
    if value.utcoffset() is None:
        raise ValueError(f"{key} needs a timezone")
    return value.astimezone(UTC)


def platform_log_event(
    run_id: str, plan_version: str, sequence: int, sdk_run_id: str, record: Mapping[str, object],
    *, public_message: str | None = None,
) -> ExecutionEvent:
    """Map one SDK log row. Only explicitly cleared log text enters the public stream."""
    log_id = _text(record, "id")
    message = record.get("message")
    if not isinstance(message, str):
        raise ValueError("Invalid log message")
    kind = "run.log"
    if message.startswith("OPERATOR ACTION REQUIRED:"):
        kind = "operator.prompt_logged"
    elif message.startswith("RESULT "):
        kind = "result.logged"
    payload: Fields = {"sdk_run_id": sdk_run_id, "log_id": log_id}
    if public_message is not None:
        payload["message"] = public_message
    return ExecutionEvent(
        event_id=_identity(run_id, sdk_run_id, "log", log_id),
        run_id=run_id, plan_version=plan_version, sequence=sequence,
        timestamp=_timestamp(record, "loggedAt"), source="platform", kind=kind, payload=payload,
    )


def platform_status_event(
    run_id: str, plan_version: str, sequence: int, sdk_run_id: str, record: Mapping[str, object],
) -> ExecutionEvent:
    """Map the status endpoint's transition time, stable across duplicate polls."""
    status = _text(record, "status")
    since = _timestamp(record, "statusSince")
    return ExecutionEvent(
        event_id=_identity(run_id, sdk_run_id, "status", status, since.isoformat()),
        run_id=run_id, plan_version=plan_version, sequence=sequence,
        timestamp=since, source="platform", kind="run.status",
        payload={"sdk_run_id": sdk_run_id, "platform_status": status, "status": RUN_STATUS.get(status)},
    )


def local_event(
    run_id: str, plan_version: str, sequence: int, *, record_id: str, timestamp: datetime,
    kind: str, payload: Fields, action_id: str | None = None, device_id: str | None = None, plate_id: str | None = None,
) -> ExecutionEvent:
    """Wrap a public engine record without promoting command intent to an observation."""
    if kind == "lab_state.observed":
        raise ValueError("Use observed_state_event for a measured workcell state")
    return ExecutionEvent(
        event_id=_identity(run_id, "local_mock", record_id),
        run_id=run_id, plan_version=plan_version, sequence=sequence, timestamp=timestamp,
        source="local_mock", kind=kind, payload=payload, action_id=action_id, device_id=device_id, plate_id=plate_id,
    )


def observed_state_event(
    run_id: str, plan_version: str, sequence: int, *, record_id: str, state: LabState,
) -> ExecutionEvent:
    """Carry the evidence producer's snapshot, including explicit unknowns and original provenance."""
    if not state.evidence_ids:
        raise ValueError("A state observation needs an evidence reference")
    return ExecutionEvent(
        event_id=_identity(run_id, state.source, "state", record_id),
        run_id=run_id, plan_version=plan_version, sequence=sequence, timestamp=state.timestamp,
        source=state.source, kind="lab_state.observed", payload=state.model_dump(mode="json"),
    )
