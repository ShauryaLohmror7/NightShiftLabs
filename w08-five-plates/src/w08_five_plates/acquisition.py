from datetime import timedelta

from shared.library.science import WELLS, validated_readings
from shared.steps import reader
from shared.steps.robot.routing import require
from shared.utils.evidence import emit_event

from . import clock
from .cell import PORT, SLOTS, Cell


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
