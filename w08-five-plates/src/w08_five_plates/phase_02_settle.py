from shared.steps import hettich
from shared.steps.robot.routing import require
from shared.utils.evidence import emit_event
from prefect import flow

from .cell import PORT, SLOTS, Cell


@flow(retries=0, name="02: Settle a balanced pair")
async def phase_settle(cell: Cell, pair: tuple[str, str]) -> Cell:
    for position, plate in enumerate(pair, 1):
        require(cell.locations, plate, "IN_1" if plate == "CW" else SLOTS[plate])
        if plate != "CW":
            await cell.move(plate, PORT, "stx")
        await cell.door(position)
        await cell.move(plate, f"HETTICH_POSITION_{position}")
        await cell.door(None)
    # Verify a fresh streamed temperature after loading, before every start.
    await cell.warm()
    with cell.claim("hettich"):
        cell.verify_pair(pair, "HETTICH_POSITION")
        require(cell.resources, "hettich.door", "closed")
        require(cell.resources, "hettich.standstill", True)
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
    return cell
