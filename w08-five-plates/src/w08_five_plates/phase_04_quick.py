from datetime import timedelta

from shared.steps import vspin
from shared.steps.robot.routing import require
from shared.utils.evidence import emit_event
from prefect import flow

from . import clock
from .cell import PORT, SLOTS, STAGE, Cell


@flow(retries=0, name="04: Incubate and quick-spin a balanced pair")
async def phase_quick(cell: Cell, pair: tuple[str, str]) -> Cell:
    first = min(clock.utc(cell.plates[p]["read_1"]["at"]) for p in pair if p != "CW")
    # Keep samples incubated, allowing three minutes for two transfers, two loads and the quick spin
    # before the first window opens. Later acquisition waits use each plate's own actual read time.
    await clock.wait_until(first + timedelta(minutes=6))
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
    return cell
