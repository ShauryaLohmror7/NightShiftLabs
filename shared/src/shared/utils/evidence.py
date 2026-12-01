"""Small JSON observations shipped in workflow bundles. The controller adds run identity and sequence."""
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from time import monotonic
from typing import Any, Iterator

from unitelabs.sdk import get_logger

PREFIX = "NIGHTSHIFT_EVENT "


def emit_event(kind: str, *, action_id: str | None = None, device_id: str | None = None,
               plate_id: str | None = None, payload: dict[str, Any] | None = None,
               timestamp: str | datetime | None = None) -> None:
    when = datetime.now(timezone.utc) if timestamp is None else timestamp
    if isinstance(when, datetime):
        if when.tzinfo is None:
            raise ValueError("Observation time must include a UTC offset")
        when = when.astimezone(timezone.utc).isoformat()
    record = {"kind": kind, "timestamp": when, "payload": payload or {}}
    for key, value in (("action_id", action_id), ("device_id", device_id), ("plate_id", plate_id)):
        if value is not None:
            record[key] = value
    get_logger().info(PREFIX + json.dumps(record, separators=(",", ":"), allow_nan=False))


@contextmanager
def observe_operation(device: str, operation: str) -> Iterator[None]:
    start = monotonic()
    emit_event("instrument.operation.started", device_id=device, payload={"operation": operation})
    try:
        yield
    except BaseException as error:
        emit_event("instrument.operation.interrupted", device_id=device,
                   payload={"operation": operation, "duration_s": monotonic() - start,
                            "error_type": type(error).__name__})
        raise
    else:
        emit_event("instrument.operation.completed", device_id=device,
                   payload={"operation": operation, "duration_s": monotonic() - start})


def observed_resources(device: str, **states: Any) -> None:
    emit_event("workcell.resources.observed", device_id=device, payload={"resources": states})
