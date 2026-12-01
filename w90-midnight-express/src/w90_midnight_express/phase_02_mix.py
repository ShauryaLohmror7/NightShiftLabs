from shared.steps import bioshake, robot
from shared.utils.evidence import emit_event
from unitelabs.sdk import phase

from .cell import Cell


@phase(name="02: Transfer and mix reference plate")
async def phase_mix(cell: Cell) -> Cell:
    homed = await robot.home_robot(cell.devices["robot"], cell.state("confirmed-setup"))
    cell.resources.update(homed)
    await cell.move("BIOSHAKE")
    device = cell.devices["shaker"]
    await bioshake.secure_clamp(device)
    cell.resources["bioshake.clamp"] = "secured"
    try:
        mix = await bioshake.shake_plate(device, speed_rpm=500, duration_s=3, acceleration_s=1)
        emit_event("device.operation.completed", action_id="mix", plate_id="P1", device_id=device, payload=mix)
    finally:
        await bioshake.release_clamp(device)
        cell.resources["bioshake.clamp"] = "released"
    return cell
