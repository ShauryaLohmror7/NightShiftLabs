from datetime import timedelta

from shared.library.science import WELLS, kinetic_rates, validated_readings
from shared.steps import reader
from shared.steps.robot.routing import require
from shared.utils.evidence import emit_event

from . import clock
from .cell import PORT, SLOTS, STAGE, Cell
from .centrifuges import during_hettich_command


async def acquire_and_store(
    cell: Cell, plate: str, read_key: str, origin: str, lower: int, upper: int, *, target_s: int | None = None
):
    """Acquire one full plate within its own window, then restore it to its original incubator slot."""
    require(cell.locations, plate, "READER")
    await cell.carrier(False)
    await clock.wait_until(clock.utc(origin) + timedelta(seconds=lower if target_s is None else target_s))
    clock.check_window(clock.now().isoformat(), origin, lower, upper)
    with cell.claim("reader"):
        require(cell.resources, "reader.carrier", "retracted")
        receipt = await reader.read_absorbance_timed(cell.devices["reader"], list(WELLS))
        record = {"at": receipt["at"], "readings": validated_readings(receipt["readings"])}
        emit_event(
            "plate.read.observed",
            plate_id=plate,
            device_id=cell.devices["reader"],
            timestamp=clock.now().isoformat(),
            payload={"read": read_key, "wavelength_nm": 492, **record},
        )
    await cell.carrier(True)
    await cell.move(plate, PORT)
    await cell.carrier(False)
    await cell.move(plate, SLOTS[plate], "stx")
    # Include connection/setup latency: the measured command start is the authoritative value.
    clock.check_window(record["at"], origin, lower, upper)
    cell.plates[plate][read_key] = record


async def first_read(cell, plate, position):
    require(cell.locations, plate, f"HETTICH_POSITION_{position}")
    await cell.door(position)
    await cell.carrier(True)
    await cell.move(plate, "READER")
    # The acknowledged arm transfer includes its retreat. The door can close while the
    # reader retracts and acquires. Subsequent transfers touch only the reader and STX.
    async with during_hettich_command(cell.door(None)):
        await acquire_and_store(cell, plate, "read_1", cell.plates[plate]["settle_spin"]["ended_at"], 0, 300)


async def second_read(cell, plate):
    row = cell.plates[plate]
    origin = row["read_1"]["at"]
    require(cell.locations, plate, row["quick_spin"]["bucket"])
    # Leave the plate in its bucket until transport can usefully begin.
    await clock.wait_until(clock.utc(origin) + timedelta(seconds=541 - cell.arm_seconds - 10))
    await cell.move(plate, STAGE, "vspin")
    await cell.carrier(True)
    await cell.move(plate, "READER")
    # Leave one second for differences between UTC and elapsed time near the 9-minute boundary.
    await acquire_and_store(cell, plate, "read_2", row["read_1"]["at"], 540, 660, target_s=541)
    row.update(kinetic_rates([row["read_1"], row["read_2"]], expected_count=2, start_windows_s=[(540, 660)]))
