from typing import Annotated
from uuid import uuid4

from prefect.input import RunInput
from pydantic import StringConstraints
from shared.devices import DEVICE_SETS, current_device_set
from shared.steps import robot, stx, vspin
from shared.steps.robot.routing import EMPTY
from shared.utils.evidence import emit_event
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import phase

from .cell import Cell


class SamplePlate(RunInput):
    barcode: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


@phase(name="01: Identify plates and initialize workcell")
async def phase_setup() -> Cell:
    prompt = (
        "Confirm the barcoded sample P1 is on IN_1 and its balanced counterweight CW is on IN_2. "
        "Enter the barcode of P1 and clear the robot workcell."
    )
    answer = await ask_operator(prompt, SamplePlate, description=prompt)
    suffix = DEVICE_SETS[current_device_set()]
    models = {
        "robot": "PF400 750 mm, extended reach, on rail",
        "bioshake": "BioShake 3000-T elm",
        "reader": "Infinite 200 Pro",
        "stx": "STX110-HCBT",
        "hettich": "SBS 300 Robotic",
        "vspin": "Microplate Centrifuge",
    }
    # The scored-run reset and protocol supply the initial inventory and mechanical conditions.
    cell = Cell(
        run_id=uuid4().hex,
        devices={k: f"{v} - {suffix}" for k, v in models.items()},
        barcode=answer.barcode,
        locations={"P1": "IN_1", "CW": "IN_2"},
        resources={
            EMPTY: [
                "READER",
                "BIOSHAKE",
                "HETTICH_POSITION_1",
                "HETTICH_POSITION_2",
                "VSPIN_LOADER",
                "VSPIN_BUCKET_1",
                "VSPIN_BUCKET_2",
                "STX_TRANSFER",
                "STX_C1_L1",
                "OUT_1",
                "OUT_2",
            ],
            "plate_barcodes": {"P1": answer.barcode},
            "balanced_pairs": [["P1", "CW"]],
            "robot.pose": "SAFE_IN_1",
            "robot.gripper": "empty",
            "robot.homed": False,
            "bioshake.clamp": "released",
            "bioshake.idle": True,
            "reader.carrier": "retracted",
            "hettich.standstill": True,
            "hettich.door": "closed",
        },
    )
    emit_event(
        "workcell.inventory.confirmed",
        action_id="setup",
        plate_id="P1",
        payload={"plate_locations": dict(cell.locations), "balanced_pair": ["P1", "CW"], "barcode": cell.barcode},
    )
    home = await robot.home_robot(cell.devices["robot"], cell.snapshot("protocol-reset-and-operator-confirmation"))
    cell.observe("home-arm", "robot", home)
    await stx.initialize_incubator(cell.devices["stx"])
    cell.observe("initialize-incubator", "stx", {"stx.initialized": True, "stx.handler": "idle"})
    await stx.set_co2(cell.devices["stx"], 5.0)
    cell.observe("set-co2", "stx", {"stx.target_co2_percent": 5.0})
    await vspin.initialize_loader(cell.devices["vspin"])
    cell.observe("initialize-access2", "vspin", {"vspin.initialized": True, "vspin.loader": "idle"})
    await vspin.home_rotor(cell.devices["vspin"])
    cell.observe("home-vspin", "vspin", {"vspin.homed": True, "vspin.standstill": True})
    return cell
