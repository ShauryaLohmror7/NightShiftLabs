from datetime import timedelta

from prefect import flow

from . import clock
from .acquisition import first_read, second_read
from .cell import Cell
from .centrifuges import during_settle, load_position, quick_spin


@flow(retries=0, name="04: Interleave first and second acquisitions")
async def phase_quick(cell: Cell) -> Cell:
    started = clock.now()
    await first_read(cell, "P3", 1)
    first_cycle = (clock.now() - started).total_seconds()
    # Admit optional loading before P1 only when its observed read window has room.
    deadline = clock.utc(cell.plates["P1"]["read_1"]["at"]) + timedelta(seconds=660)
    remaining = (deadline - clock.now()).total_seconds()
    # Seconds beyond arm travel: STX and Hettich door/index, or loader and reader carrier.
    load_budget = cell.arm_seconds + 28
    pickup_budget = cell.arm_seconds + 17
    if remaining >= first_cycle + load_budget + pickup_budget + 10:
        await load_position(cell, "P5", 1)
        await first_read(cell, "P4", 2)
        if (deadline - clock.now()).total_seconds() >= load_budget + pickup_budget + 10:
            await load_position(cell, "CW", 2)
            async with during_settle(cell, ("P5", "CW")):
                await second_read(cell, "P1")
                await second_read(cell, "P2")
            await first_read(cell, "P5", 1)
            await quick_spin(cell, ("P3", "P4"))
        else:
            await second_read(cell, "P1")
            await load_position(cell, "CW", 2)
            async with during_settle(cell, ("P5", "CW")):
                await second_read(cell, "P2")
                await quick_spin(cell, ("P3", "P4"))
            await first_read(cell, "P5", 1)
        await second_read(cell, "P3")
    else:
        await second_read(cell, "P1")
        await first_read(cell, "P4", 2)
        await second_read(cell, "P2")
        await load_position(cell, "P5", 1)
        await load_position(cell, "CW", 2)
        async with during_settle(cell, ("P5", "CW")):
            await quick_spin(cell, ("P3", "P4"))
            await second_read(cell, "P3")
        await first_read(cell, "P5", 1)
    await second_read(cell, "P4")
    return cell
