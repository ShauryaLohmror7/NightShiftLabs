"""Schedule from UTC acquisition timestamps supplied by the device steps."""

import asyncio
from datetime import UTC, datetime, timedelta


def now() -> datetime:
    return datetime.now(UTC)


def utc(value: str) -> datetime:
    observed = datetime.fromisoformat(value)
    if observed.utcoffset() != timedelta(0):
        msg = "Expected an observed UTC timestamp"
        raise ValueError(msg)
    return observed


async def wait_until(target: datetime) -> None:
    # Recheck UTC after waking in case the wall clock was adjusted during the sleep.
    while (remaining := (target - now()).total_seconds()) > 0:  # noqa: ASYNC110
        await asyncio.sleep(remaining)


def check_window(at: str, origin: str, low: int, high: int) -> None:
    seconds = (utc(at) - utc(origin)).total_seconds()
    if not low <= seconds <= high:
        msg = f"Read start {seconds:.3f} s after anchor is outside [{low}, {high}] s"
        raise RuntimeError(msg)
