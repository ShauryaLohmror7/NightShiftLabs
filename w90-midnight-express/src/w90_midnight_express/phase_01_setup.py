from typing import Annotated

from prefect.input import RunInput
from pydantic import StrictBool, StringConstraints
from shared.devices import DEVICE_SETS, current_device_set
from shared.steps.robot.routing import EMPTY
from shared.utils.evidence import emit_event
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import phase

from .cell import Cell


class SetupForm(RunInput):
    barcode: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    initial_setup_confirmed: StrictBool


@phase(name="01: Confirm Midnight Express setup")
async def phase_setup() -> Cell:
    prompt = (
        "Scan P1 at IN_1. Confirm the BioShake and reader are empty, OUT_1 and OUT_2 are empty, "
        "the shaker is idle with its clamp released, the reader carrier is retracted, and the "
        "PF400 is at HOME with an empty gripper and a clear workcell."
    )
    answer = await ask_operator(prompt, SetupForm, description=prompt)
    if not answer.initial_setup_confirmed or not answer.barcode.strip():
        raise ValueError("Midnight Express setup was not confirmed. No movement authorized.")
    suffix = DEVICE_SETS[current_device_set()]
    cell = Cell(barcode=answer.barcode.strip(), devices={
        "robot": f"PF400 750 mm, extended reach, on rail - {suffix}",
        "reader": f"Infinite 200 Pro - {suffix}", "shaker": f"BioShake 3000-T elm - {suffix}",
    }, resources={
        EMPTY: ["BIOSHAKE", "READER", "OUT_1", "OUT_2"], "plate_barcodes": {"P1": answer.barcode.strip()},
        "bioshake.clamp": "released", "bioshake.idle": True, "reader.carrier": "retracted",
        "robot.pose": "HOME", "robot.gripper": "empty", "robot.homed": False,
    })
    emit_event("workcell.inventory.confirmed", action_id="setup", plate_id="P1", payload={
        "plate_locations": {"P1": "IN_1"}, "barcode": cell.barcode, "resources": cell.resources,
    })
    return cell
