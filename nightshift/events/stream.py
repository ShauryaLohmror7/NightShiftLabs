"""Frame committed v1 events for the B01 EventSource client."""

import asyncio
import math
import re
from collections.abc import AsyncIterator, Callable, Sequence

from nightshift.contracts import ExecutionEvent

ReadAfter = Callable[[str, int], Sequence[ExecutionEvent]]
MAX_CURSOR = (1 << 53) - 1  # Browser Number.MAX_SAFE_INTEGER


def parse_cursor(last_event_id: str | None) -> int:
    """Parse the proxy's Last-Event-ID. A new subscription starts before sequence one."""
    if last_event_id is None:
        return 0
    if not re.fullmatch(r"[0-9]+", last_event_id):
        raise ValueError("Last-Event-ID must be an unsigned decimal sequence")
    digits = last_event_id.lstrip("0") or "0"
    if len(digits) > 16 or int(digits) > MAX_CURSOR:
        raise ValueError("Sequence exceeds the browser's exact integer range")
    return int(digits)


async def stream_events(
    read_after: ReadAfter,
    run_id: str,
    after: int = 0,
    *,
    follow: bool = True,
    poll_seconds: float = 0.5,
    heartbeat_seconds: float = 15,
) -> AsyncIterator[str]:
    """Drain committed pages, then follow new appends or end a finite replay."""
    if type(after) is not int or not 0 <= after <= MAX_CURSOR:
        raise ValueError("Invalid event cursor")
    if any(not math.isfinite(s) or s <= 0 for s in (poll_seconds, heartbeat_seconds)):
        raise ValueError("Stream intervals must be finite and positive")

    clock = asyncio.get_running_loop().time
    last_frame = clock()
    cursor = after
    previous = None
    while True:
        page = await asyncio.to_thread(read_after, run_id, cursor)
        page_start = cursor
        for event in page:
            if event == previous:
                continue
            if event.run_id != run_id or event.sequence != cursor + 1 or event.sequence > MAX_CURSOR:
                raise ValueError("Event reader returned the wrong run or a non-contiguous sequence")
            yield f"id: {event.sequence}\ndata: {event.model_dump_json(exclude_none=True)}\n\n"
            cursor = event.sequence
            previous = event
            last_frame = clock()

        if cursor != page_start:
            continue  # There's potentially another committed page ready.
        if not follow:
            return
        if clock() - last_frame >= heartbeat_seconds:
            yield "event: heartbeat\ndata: {}\n\n"
            last_frame = clock()
        await asyncio.sleep(min(poll_seconds, heartbeat_seconds))
