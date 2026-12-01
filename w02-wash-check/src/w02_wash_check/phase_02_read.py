import json
from typing import Annotated

from prefect.input import RunInput
from pydantic import StringConstraints
from shared.steps.reader import extend_carrier, read_absorbance, retract_carrier
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import get_logger, phase


class LoadedPlate(RunInput):
    barcode: Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


@phase(name="02: Load and read plate")
async def phase_read(reader: str) -> tuple[str, dict[str, float]]:
    await extend_carrier(reader)
    prompt = (
        f"Move the washed plate from the released BioShake clamp onto the extended carrier of {reader}, "
        "well A1 at the back left. Enter its barcode after your hands are clear."
    )
    loaded = await ask_operator(prompt, LoadedPlate, description=prompt)
    get_logger().info("OPERATOR_BARCODE " + json.dumps({"barcode": loaded.barcode}))
    await retract_carrier(reader)
    wells = [f"{row}{column}" for row in "ABCDEFGH" for column in range(1, 13)]
    readings = await read_absorbance(reader, wells)
    get_logger().info("WASH_READINGS " + json.dumps({"readings": readings, "wavelength_nm": 492}, allow_nan=False))
    return loaded.barcode, readings
