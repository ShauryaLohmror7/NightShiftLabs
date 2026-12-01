from shared.steps import bioshake
from shared.utils.evidence import emit_event
from unitelabs.sdk import phase

from .cell import Cell


@phase(name="02: Mix sample")
async def phase_mix(cell: Cell) -> tuple[Cell, dict]:
    await cell.move("P1", "BIOSHAKE")
    device = cell.devices["bioshake"]
    await bioshake.secure_clamp(device)
    try:
        cell.observe("secure-clamp", "bioshake", {"bioshake.clamp": "secured"})
        mix = await bioshake.shake_plate(device, 600, 60, 5)
    finally:
        await bioshake.release_clamp(device)
        cell.observe("release-clamp", "bioshake", {"bioshake.clamp": "released"})
    emit_event(
        "device.operation.completed",
        action_id="mix",
        device_id="bioshake",
        plate_id="P1",
        timestamp=mix["ended_at"],
        payload=mix,
    )
    return cell, mix
