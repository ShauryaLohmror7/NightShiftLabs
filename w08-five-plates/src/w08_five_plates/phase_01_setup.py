from typing import Annotated

from prefect.input import RunInput
from pydantic import StringConstraints
from shared.steps import robot, stx, vspin
from shared.utils.evidence import emit_event
from shared.utils.operator_input import ask_operator
from prefect import flow

from .cell import SLOTS, Cell

Barcode = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Barcodes(RunInput):
    barcode_1: Barcode
    barcode_2: Barcode
    barcode_3: Barcode
    barcode_4: Barcode
    barcode_5: Barcode


@flow(retries=0, name="01: Identify five samples and prepare workcell")
async def phase_setup() -> Cell:
    prompt = (
        "Enter the five distinct plate barcodes in cassette 1 level order (P1 through P5). "
        "Confirm P1 through P5 occupy their corresponding levels, CW is on IN_1, and the reset workcell is clear."
    )
    form = await ask_operator(prompt, Barcodes, description=prompt)
    barcodes = {p: getattr(form, f"barcode_{i}") for i, p in enumerate(SLOTS, 1)}
    cell = Cell.from_barcodes(barcodes)
    emit_event(
        "workcell.inventory.confirmed",
        action_id="setup",
        payload={
            "plate_locations": dict(cell.locations),
            "plate_barcodes": barcodes,
            "evidence": "protocol start state, scored connector reset and operator barcode form",
        },
    )
    # The first device operation records the actual target-update call time inside the guarded primitive.
    prewarm = await cell.warm()
    cell.started_at = prewarm["started_at"]
    with cell.claim("stx"):
        await stx.initialize_incubator(cell.devices["stx"])
        cell.observe("stx", {"stx.initialized": True, "stx.handler": "idle"})
        await stx.set_co2(cell.devices["stx"], 5.0)
        cell.observe("stx", {"stx.target_co2_percent": 5.0})
    with cell.claim("vspin"):
        await vspin.initialize_loader(cell.devices["vspin"])
        cell.observe("vspin", {"vspin.initialized": True, "vspin.loader": "idle"})
        await vspin.home_rotor(cell.devices["vspin"])
        cell.observe("vspin", {"vspin.homed": True, "vspin.standstill": True})
    # home_robot checks the *pre-acquisition* snapshot for any existing robot claim.
    starting_state = cell.snapshot("confirmed-scored-start")
    with cell.claim("robot"):
        home = await robot.home_robot(cell.devices["robot"], starting_state)
        cell.observe("robot", home)
    return cell
