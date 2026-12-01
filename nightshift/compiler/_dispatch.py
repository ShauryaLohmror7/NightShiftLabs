"""Workflow-local completion dispatcher. Copied into each compiled package."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from graphlib import TopologicalSorter


@dataclass(frozen=True)
class PhaseCall:
    key: str
    run: Callable[[dict], Awaitable[dict]]
    after: tuple[str, ...]
    when: Callable[[dict], bool] | None = None


async def dispatch(calls, logger):
    """Launch ready phases. Only a successful phase publishes observations."""
    calls = {call.key: call for call in calls}
    graph = TopologicalSorter({key: call.after for key, call in calls.items()})
    graph.prepare()
    running, observed = {}, {}

    async def invoke(call, snapshot):
        logger.info("Starting phase %r", call.key)
        records = await call.run(snapshot)
        logger.info("Finished phase %r", call.key)
        return records

    try:
        while graph.is_active():
            # A skipped branch may immediately unlock other work.
            while ready := graph.get_ready():
                for key in ready:
                    call = calls[key]
                    if call.when is not None and not call.when(observed):
                        graph.done(key)
                    else:
                        running[key] = asyncio.create_task(invoke(call, observed.copy()))
            if running:
                await asyncio.wait(running.values(), return_when=asyncio.FIRST_COMPLETED)
                # Process all known outcomes in launch order before dispatching again.
                for key, task in list(running.items()):
                    if task.done():
                        del running[key]
                        observed.update(task.result())
                        graph.done(key)
    finally:
        if running:
            # A fault or caller cancellation stops admission. Allow acquired devices
            # to finish their phases, including cleanup, even on repeated cancellation.
            drained = asyncio.gather(*running.values(), return_exceptions=True)
            while not drained.done():
                try:
                    await asyncio.shield(drained)
                except asyncio.CancelledError:
                    # The original failure or cancellation propagates after cleanup.
                    continue
    return observed
