from datetime import datetime, timedelta

from shared.library.science import WELLS
from shared.steps import reader, vspin
from shared.steps.robot.routing import require
from shared.utils.evidence import emit_event
from unitelabs.sdk import phase

from . import cell as clock
from .cell import Cell

INTERVAL_S = 300
TOLERANCE_S = 30
# First-cycle allowance for STX, two arm transfers, two Access2 movements and the quick spin.
# Later cycles use the observed preparation time, including step overhead, plus a margin.
FIRST_PREP_S = 150


@phase(name="05: Acquire kinetic timepoint")
async def phase_read(
    cell: Cell, number: int, first_at: str | None, allowances: dict[str, float]
) -> tuple[Cell, dict, dict[str, float], bool]:
    action = f"read-{number}"
    record = {"read": number}
    allowances = allowances.copy()
    target = None
    if first_at is not None:
        target = datetime.fromisoformat(first_at) + timedelta(seconds=(number - 1) * INTERVAL_S)
        dispatch_target = target - timedelta(seconds=allowances["dispatch_s"])
        await clock.wait_until(dispatch_target - timedelta(seconds=allowances["prep_s"]))
        preparing = clock.now()
        if preparing > target + timedelta(seconds=TOLERANCE_S):
            emit_event(
                "timing.missed",
                action_id=action,
                device_id="reader",
                plate_id="P1",
                timestamp=preparing.isoformat(),
                payload={"target": target.isoformat(), "read_started": False},
            )
            return cell, record, allowances, False
        await cell.move("P1", "STX_TRANSFER", "stx")
        await cell.move("P1", "VSPIN_LOADER")
        await cell.move("P1", "VSPIN_BUCKET_1", "vspin")
        cell.require_balanced_pair("VSPIN_BUCKET_1", "VSPIN_BUCKET_2")
        require(cell.resources, "vspin.homed", True)
        spin = await vspin.spin_plates(
            cell.devices["vspin"],
            bucket_1="P1",
            bucket_2="CW",
            balanced=True,
            speed_rpm=1000,
            duration_s=20,
            acceleration=1.0,
            deceleration=1.0,
        )
        record["quick_spin"] = spin
        emit_event(
            "device.operation.completed",
            action_id=f"quick-spin-{number}",
            device_id="vspin",
            plate_id="P1",
            timestamp=spin["ended_at"],
            payload=spin,
        )
        await cell.move("P1", "VSPIN_LOADER", "vspin")
        await cell.carrier(True, action + "-extend")
        await cell.move("P1", "READER")
        await cell.carrier(False, action + "-retract")
        allowances["prep_s"] = (clock.now() - preparing).total_seconds() + 15.0
        await clock.wait_until(dispatch_target)
        checked = clock.now()
        if checked > target + timedelta(seconds=TOLERANCE_S):
            emit_event(
                "timing.missed",
                action_id=action,
                device_id="reader",
                plate_id="P1",
                timestamp=checked.isoformat(),
                payload={"target": target.isoformat(), "read_started": False},
            )
            return cell, record, allowances, False
    require(cell.locations, "P1", "READER")
    require(cell.resources, "reader.carrier", "retracted")
    dispatch = clock.now()
    measurement = await reader.read_absorbance_timed(cell.devices["reader"], list(WELLS))
    started = datetime.fromisoformat(measurement["at"])
    # Estimate next step-to-command latency from the observed call. Even if that latency
    # disappears completely, dispatch stays inside the permitted early boundary.
    allowances["dispatch_s"] = min(TOLERANCE_S / 2, max(0.0, (started - dispatch).total_seconds()))
    record.update(measurement)
    emit_event(
        "measurement.observed",
        action_id=action,
        device_id="reader",
        plate_id="P1",
        payload={"started_at": measurement["at"], "wavelength_nm": 492, "readings": measurement["readings"]},
    )
    if target is not None:
        offset = (started - target).total_seconds()
        within_window = abs(offset) <= TOLERANCE_S
        emit_event(
            "timing.observed" if within_window else "timing.missed",
            action_id=action,
            device_id="reader",
            plate_id="P1",
            timestamp=measurement["at"],
            payload={"target": target.isoformat(), "read_started": True, "offset_s": offset},
        )
        if not within_window:
            return cell, record, allowances, False
    if number < 5:
        await cell.store_sample(action + "-store")
    return cell, record, allowances, True
