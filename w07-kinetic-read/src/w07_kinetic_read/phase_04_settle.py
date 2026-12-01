from shared.steps import hettich
from shared.steps.robot.routing import require
from shared.utils.evidence import emit_event
from unitelabs.sdk import phase

from .cell import Cell


@phase(name="04: Balanced settle spin and load reader")
async def phase_settle(cell: Cell, warm: dict) -> tuple[Cell, dict]:
    temperatures = warm["temperatures"]
    if not temperatures or not temperatures[-1]["celsius"] >= 36.5 or temperatures[-1]["at"] != warm["reached_at"]:
        message = "Hettich has no qualifying temperature observation"
        raise ValueError(message)
    for plate, position in (("P1", 1), ("CW", 2)):
        await cell.expose(position, f"settle-open-{position}")
        await cell.move(plate, f"HETTICH_POSITION_{position}")
        await cell.close_door(f"settle-close-{position}")
    require(cell.resources, "hettich.door", "closed")
    cell.require_balanced_pair("HETTICH_POSITION_1", "HETTICH_POSITION_2")
    spin = await hettich.spin_plates(
        cell.devices["hettich"],
        position_1="P1",
        position_2="CW",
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
    emit_event(
        "device.operation.completed",
        action_id="settle-spin",
        device_id="hettich",
        plate_id="P1",
        timestamp=spin["ended_at"],
        payload=spin,
    )
    sent = spin["settings"]
    settings = {k: sent[k] for k in ("target_speed", "ramp", "brake", "brake_cutoff_speed", "time_at_speed")}
    settings.update(rcf=sent["target_rcf"], runtime_s=sent["runtime"])
    # The counterweight stays in the second bucket throughout the four quick spins.
    await cell.expose(2, "remove-cw-open")
    await cell.move("CW", "VSPIN_LOADER")
    await cell.close_door("remove-cw-close")
    await cell.move("CW", "VSPIN_BUCKET_2", "vspin")
    await cell.carrier(True, "first-read-extend")
    await cell.expose(1, "remove-sample-open")
    await cell.move("P1", "READER")
    await cell.close_door("remove-sample-close")
    await cell.carrier(False, "first-read-retract")
    return cell, {"started_at": spin["started_at"], "ended_at": spin["ended_at"], "settings": settings}
