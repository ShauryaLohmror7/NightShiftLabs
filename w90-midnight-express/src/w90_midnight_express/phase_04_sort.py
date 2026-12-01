from shared.steps.robot.routing import require
from shared.utils.evidence import emit_event
from shared.utils.operator_input import operator_confirm
from unitelabs.sdk import phase

from .cell import Cell
from .qc import decide_qc


@phase(name="04: Sort plate and secure workcell")
async def phase_sort(cell: Cell, decision: dict) -> Cell:
    expected = decide_qc(decision.get("readings"))
    if expected["status"] != "classified" or decision != expected:
        raise ValueError("No matching measured routing decision.")
    if cell.location != "READER":
        raise ValueError("P1 must be in the reader before sorting.")
    await cell.carrier(True)
    await cell.move(expected["final_station"])
    await cell.carrier(False)
    require(cell.resources, "reader.carrier", "retracted")
    require(cell.resources, "bioshake.idle", True)
    require(cell.resources, "bioshake.clamp", "released")
    require(cell.resources, "robot.pose", f"SAFE_{cell.location}")
    emit_event("workcell.inventory.completed", action_id="cleanup", plate_id="P1", payload={
        "plate_locations": {"P1": cell.location}, "resources": dict(cell.resources),
    })
    return cell


@phase(name="Operator attention: reconcile Midnight Express")
async def phase_attention(reason: str) -> None:
    await operator_confirm(
        f"Midnight Express stopped. {reason} Inspect the plate and device state. "
        "Acknowledge this incident to close the run. No automatic transfer or retry follows."
    )
