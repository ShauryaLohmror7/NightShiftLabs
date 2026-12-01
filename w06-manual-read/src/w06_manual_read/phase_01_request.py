from typing import Annotated, Literal

from prefect.input import RunInput
from pydantic import Field, StringConstraints
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import phase

from .audit import record_answer

Nonblank = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


class ReadRequest(RunInput):
    barcode: Nonblank = Field(title="Plate barcode")
    initials: Nonblank = Field(title="Your initials")
    read_mode: Literal["full plate", "columns 1-6"] = Field(title="Wells to read")
    lid_removed: bool = Field(title="Is the lid off the plate?")


class LidCheck(RunInput):
    lid_removed: bool = Field(title="Is the lid off the plate?")


@phase(name="01: Collect read request and check lid")
async def phase_request() -> dict:
    steps = []
    prompt = (
        "Keep the plate on the bench. Enter its barcode and your initials, choose full plate or columns 1-6, "
        "and indicate whether the lid is off."
    )
    request = await record_answer(steps, "read request", ask_operator(prompt, ReadRequest, description=prompt))
    lid_removed = request.lid_removed
    for _ in range(2):  # The read request is the first of three lid checks.
        if lid_removed:
            break
        prompt = f"Take the lid off plate {request.barcode} on the bench. Indicate whether the lid is now off."
        answer = await record_answer(steps, "lid", ask_operator(prompt, LidCheck, description=prompt))
        lid_removed = answer.lid_removed

    result = {
        "protocol": "L5",
        "plate": request.barcode,
        "initials": request.initials,
        "read_mode": request.read_mode,
        "wavelength_nm": 492,
        "readings": {},
        "mean": None,
        "operator_steps": steps,
        "spill": None,
        "carrier": [],
        "carrier_retracted": True,  # Official initial state, before any carrier command.
    }
    if not lid_removed:
        result["stopped"] = "lid"
    return result
