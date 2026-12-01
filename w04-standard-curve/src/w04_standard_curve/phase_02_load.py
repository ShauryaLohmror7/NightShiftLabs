import json
from typing import Annotated

from prefect.input import RunInput
from pydantic import StringConstraints
from shared.steps.reader import extend_carrier, retract_carrier
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import get_logger, phase


class LoadedPlate(RunInput):
    barcode: Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


@phase(name="02: Load and scan plate")
async def phase_load(shaker: str, reader: str) -> str:
    logger = get_logger()
    await extend_carrier(reader)
    prompt = (
        f"Move the standard curve plate from the open clamp of {shaker} to the extended carrier of {reader}, "
        "well A1 at the back left. Enter its barcode when the plate is seated and your hands are clear."
    )
    loaded = await ask_operator(prompt, LoadedPlate, description=prompt)
    barcode = loaded.barcode
    logger.info("OPERATOR_BARCODE " + json.dumps({"barcode": barcode}))
    await retract_carrier(reader)
    return barcode
