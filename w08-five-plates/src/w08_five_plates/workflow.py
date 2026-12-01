import json

from prefect import flow
from shared.steps.robot.routing import require
from unitelabs.sdk import get_logger, workflow

from . import clock
from .cell import SLOTS
from .phase_01_setup import phase_setup
from .phase_02_settle import phase_settle
from .phase_03_first_reads import phase_first_reads
from .phase_04_quick import phase_quick
from .phase_05_second_reads import phase_second_reads


@flow(name="Workflow: Five plates", retries=0)
async def five_plates_flow() -> None:
    # The tenant validates this Prefect entrypoint. Retain the native SDK runtime
    # context and stop controls around the protocol executed by its child flows.
    await _protocol.fn()


@workflow(name="Five plates")
async def _protocol() -> None:
    get_logger().info("Starting five-plate kinetic workcell run")
    cell = await phase_setup()
    occupants = [*SLOTS, "CW"]
    for first, second in zip(occupants[::2], occupants[1::2], strict=True):
        pair = first, second
        cell = await phase_settle(cell, pair)
        cell = await phase_first_reads(cell, pair)
        cell = await phase_quick(cell, pair)
        cell = await phase_second_reads(cell, pair)

    for plate, final in {**SLOTS, "CW": "IN_1"}.items():
        require(cell.locations, plate, final)
    ended = cell.history[-1]["at"]
    result = {
        "protocol": "L7",
        "plates": [cell.plates[p] for p in SLOTS],
        "history": cell.history,
        "started_at": cell.started_at,
        "ended_at": ended,
        "makespan_s": (clock.utc(ended) - clock.utc(cell.started_at)).total_seconds(),
    }
    get_logger().info("RESULT " + json.dumps(result, allow_nan=False))
