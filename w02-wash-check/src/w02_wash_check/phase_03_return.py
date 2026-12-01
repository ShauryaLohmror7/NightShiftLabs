from shared.library.science import wash_result
from shared.steps.reader import extend_carrier, retract_carrier
from shared.utils.operator_input import operator_confirm
from unitelabs.sdk import phase


@phase(name="03: Return plate and evaluate wash")
async def phase_return(reader: str, barcode: str, readings: dict[str, float]) -> dict:
    await extend_carrier(reader)
    await operator_confirm(
        f"Remove washed plate {barcode} from the extended carrier of {reader} and keep it. "
        "Confirm when the carrier is empty and your hands are clear."
    )
    await retract_carrier(reader)
    return wash_result(barcode, readings, threshold=0.005, wavelength_nm=492)
