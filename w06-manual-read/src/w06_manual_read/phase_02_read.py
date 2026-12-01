from shared.library.science import WELLS, plate_mean
from shared.steps.reader import extend_carrier, read_absorbance, retract_carrier
from shared.utils.operator_input import OperatorConfirmation, ask_operator
from unitelabs.sdk import phase

from .audit import carrier_returned, record_answer


@phase(name="02: Load and read plate")
async def phase_read(reader: str, result: dict) -> dict:
    await extend_carrier(reader)
    carrier_returned(result, "extend")
    prompt = (
        f"Place lidless plate {result['plate']} from the bench onto the extended carrier of {reader}, "
        "well A1 at the back left. Confirm when the plate is seated and your hands are clear."
    )
    # The shared confirmation form lets us retain the submitted value, including a refusal.
    loaded = await record_answer(result["operator_steps"], "load plate",
                                 ask_operator(prompt, OperatorConfirmation, description=prompt))
    if not loaded.confirmed:
        raise RuntimeError("Plate loading was not confirmed. Carrier left extended for the operator.")
    await retract_carrier(reader)
    carrier_returned(result, "retract")
    wells = list(WELLS) if result["read_mode"] == "full plate" else [well for well in WELLS if int(well[1:]) <= 6]
    result["readings"] = await read_absorbance(reader, wells)
    result["mean"] = plate_mean(result["readings"], wells)
    return result
