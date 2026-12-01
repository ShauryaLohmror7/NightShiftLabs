"""Record observations at the operator-pause and shared reader-step boundaries."""

import json
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import Literal

from prefect.input import RunInput
from unitelabs.sdk import get_logger


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


async def record_answer[T: RunInput](steps: list[dict], step: str, pause: Awaitable[T]) -> T:
    asked_at = utc_now()
    answer = await pause
    answered_at = utc_now()
    event = {"step": step, "asked_at": asked_at, "answered_at": answered_at, "answer": answer.model_dump(mode="json")}
    steps.append(event)
    get_logger().info("MANUAL_READ_OPERATOR " + json.dumps(event))
    return answer


def carrier_returned(result: dict, action: Literal["extend", "retract"]) -> None:
    event = {"action": action, "at": utc_now()}
    result["carrier"].append(event)
    result["carrier_retracted"] = action == "retract"
    get_logger().info("MANUAL_READ_CARRIER " + json.dumps(event))
