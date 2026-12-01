"""Guarded rotor loading, balanced cycles and disjoint Hettich command lifetimes."""

import asyncio
from contextlib import asynccontextmanager

from shared.steps import hettich, vspin
from shared.steps.robot.routing import require
from shared.utils.evidence import emit_event

from .cell import PORT, SLOTS, STAGE, Cell


async def load_position(cell, plate, position):
    require(cell.locations, plate, "IN_1" if plate == "CW" else SLOTS[plate])
    if plate != "CW":
        await cell.move(plate, PORT, "stx")
    await cell.door(position)
    await cell.move(plate, f"HETTICH_POSITION_{position}")
    await cell.door(None)


async def settle_loaded(cell, pair):
    with cell.claim("hettich"):
        cell.verify_pair(pair, "HETTICH_POSITION")
        require(cell.resources, "hettich.door", "closed")
        require(cell.resources, "hettich.standstill", True)
        cell.resources.pop("hettich.standstill")  # Re-established only by the standstill acknowledgement.
        receipt = await hettich.spin_plates(
            cell.devices["hettich"],
            position_1=pair[0],
            position_2=pair[1],
            balanced=True,
            rcf_mode=True,
            target_rcf=300,
            target_speed=1600,
            runtime_s=60,
            ramp=9,
            brake=9,
            brake_cutoff_speed=50,
            time_at_speed=True,
        )
        cell.observe("hettich", {"hettich.standstill": True})
    sent = receipt["settings"]
    settings = {key: sent[key] for key in ("target_speed", "ramp", "brake", "time_at_speed", "brake_cutoff_speed")}
    settings.update(rcf=sent["target_rcf"], runtime_s=sent["runtime"])
    for index, plate in enumerate(pair):
        if plate != "CW":
            record = {
                "position": f"HETTICH_POSITION_{index + 1}",
                "partner": pair[1 - index],
                "settings": settings,
                "started_at": receipt["started_at"],
                "ended_at": receipt["ended_at"],
            }
            cell.plates[plate]["settle_spin"] = record
            emit_event("plate.spin.observed", plate_id=plate, device_id=cell.devices["hettich"], payload=record)


async def quick_spin(cell: Cell, pair: tuple[str, str]):
    if "CW" in pair:
        require(cell.locations, "CW", "HETTICH_POSITION_2")
        await cell.door(2)
        await cell.move("CW", STAGE)
        await cell.door(None)
        await cell.move("CW", "VSPIN_BUCKET_2", "vspin")
    for bucket, plate in enumerate(pair, 1):
        if plate != "CW":
            require(cell.locations, plate, SLOTS[plate])
            await cell.move(plate, PORT, "stx")
            await cell.move(plate, STAGE)
            await cell.move(plate, f"VSPIN_BUCKET_{bucket}", "vspin")

    with cell.claim("vspin"):
        cell.verify_pair(pair, "VSPIN_BUCKET")
        require(cell.resources, "vspin.homed", True)
        require(cell.resources, "vspin.standstill", True)
        cell.resources.pop("vspin.standstill")  # Re-established only by the standstill acknowledgement.
        receipt = await vspin.spin_plates(
            cell.devices["vspin"],
            bucket_1=pair[0],
            bucket_2=pair[1],
            balanced=True,
            speed_rpm=1000,
            duration_s=20,
            acceleration=1.0,
            deceleration=1.0,
        )
        cell.observe("vspin", {"vspin.homed": True, "vspin.standstill": True})
    for index, plate in enumerate(pair):
        if plate != "CW":
            record = {
                "started_at": receipt["started_at"],
                "ended_at": receipt["ended_at"],
                "duration_s": receipt["duration_s"],
                "speed_rpm": receipt["speed_rpm"],
                "bucket": f"VSPIN_BUCKET_{index + 1}",
                "partner": pair[1 - index],
            }
            cell.plates[plate]["quick_spin"] = record
            emit_event("plate.spin.observed", plate_id=plate, device_id=cell.devices["vspin"], payload=record)


@asynccontextmanager
async def during_hettich_command(command):
    operation = asyncio.create_task(command)
    try:
        # Acquire the Hettich claim before foreground steps inspect the ledger.
        await asyncio.sleep(0)
        if operation.done():
            operation.result()
        yield
    finally:
        # A foreground failure or cancellation must drain an already-dispatched command.
        try:
            await asyncio.shield(operation)
        except asyncio.CancelledError:
            await operation
            raise


@asynccontextmanager
async def during_settle(cell, pair):
    await cell.warm()
    async with during_hettich_command(settle_loaded(cell, pair)):
        yield
