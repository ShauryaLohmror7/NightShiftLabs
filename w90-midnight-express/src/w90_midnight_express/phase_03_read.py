from shared.steps import reader
from shared.utils.evidence import emit_event
from unitelabs.sdk import phase

from .cell import Cell
from .qc import WELLS, decide_qc


@phase(name="03: Read and classify reference wells")
async def phase_read(cell: Cell) -> tuple[Cell, dict]:
    await cell.carrier(True)
    await cell.move("READER")
    await cell.carrier(False)
    try:
        received = await reader.read_absorbance(cell.devices["reader"], list(WELLS))
    except Exception as error:
        decision = decide_qc(None)
        decision["reason"] = f"Reader acquisition failed ({type(error).__name__})."
    else:
        decision = decide_qc(received)
    kind = "midnight.qc.classified" if decision["status"] == "classified" else "midnight.qc.withheld"
    emit_event(kind, action_id="classify", plate_id="P1", payload=decision)
    return cell, decision
