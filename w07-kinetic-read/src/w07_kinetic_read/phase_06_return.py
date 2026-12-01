from shared.utils.evidence import emit_event
from unitelabs.sdk import phase

from .cell import Cell


@phase(name="06: Return sample and counterweight")
async def phase_return(cell: Cell) -> Cell:
    if cell.locations["P1"] == "STX_C1_L1":
        # A phase can arrive after its deadline while the sample is still incubating.
        await cell.move("P1", "STX_TRANSFER", "stx")
        await cell.move("P1", "OUT_1")
    else:
        await cell.carrier(True, "output-extend")
        await cell.move("P1", "OUT_1")
        await cell.carrier(False, "output-retract")
    await cell.move("CW", "VSPIN_LOADER", "vspin")
    await cell.move("CW", "OUT_2")
    emit_event(
        "workcell.inventory.completed",
        action_id="return-plates",
        device_id="robot",
        payload={"plate_locations": dict(cell.locations), "resource_states": dict(cell.resources)},
    )
    return cell
