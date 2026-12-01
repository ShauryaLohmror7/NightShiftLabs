from prefect.input import RunInput
from pydantic import Field
from shared.steps.reader import extend_carrier, retract_carrier
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import phase

from .audit import carrier_returned, record_answer


class UnloadCheck(RunInput):
    plate_removed: bool = Field(title="Is the plate off the carrier?")
    spill: bool = Field(title="Did liquid spill on the carrier?")


class CleanCheck(RunInput):
    cleaned: bool = Field(title="Is the carrier clean and dry?")


@phase(name="03: Unload plate and clean carrier")
async def phase_cleanup(reader: str, result: dict) -> dict:
    await extend_carrier(reader)
    carrier_returned(result, "extend")
    steps = result["operator_steps"]
    spill = False
    prompt = (
        f"Take plate {result['plate']} off the extended carrier of {reader} and place it on the bench. "
        "Indicate whether the plate is off the carrier and whether liquid spilled on the carrier."
    )
    for _ in range(3):
        answer = await record_answer(steps, "unload plate", ask_operator(prompt, UnloadCheck, description=prompt))
        spill = spill or answer.spill
        if answer.plate_removed:
            break
    else:
        raise RuntimeError("Plate removal remains unconfirmed after three prompts. Leave the carrier extended "
                           "for manual plate removal and spill inspection.")
    result["spill"] = spill
    if spill:
        prompt = (
            f"Clean the empty carrier of {reader} with 70 % ethanol on a lint-free tissue, then dry it. "
            "Indicate whether the carrier is clean and dry and your hands are clear."
        )
        for _ in range(3):
            answer = await record_answer(steps, "cleaned", ask_operator(prompt, CleanCheck, description=prompt))
            if answer.cleaned:
                break
        else:
            raise RuntimeError("Cleaning remains unconfirmed after three prompts. Leave the carrier extended "
                               "for manual cleaning and drying.")
    await retract_carrier(reader)
    carrier_returned(result, "retract")
    return result
