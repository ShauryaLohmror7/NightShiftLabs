from shared.library.science import WELLS, plate_mean
from shared.steps.reader import extend_carrier, read_absorbance, retract_carrier
from shared.utils.operator_input import operator_confirm
from unitelabs.sdk import phase


@phase(name="04: Read and return sample plate")
async def phase_read(reader: str, barcode: str) -> tuple[dict[str, float], float]:
    await extend_carrier(reader)
    await operator_confirm(
        f"Move sample plate {barcode} from the operator bench to the extended carrier of {reader}, "
        "A1 at the back left. Keep the counterweight. Confirm when your hands are clear."
    )
    await retract_carrier(reader)
    readings = await read_absorbance(reader, list(WELLS))
    await extend_carrier(reader)
    await operator_confirm(
        f"Remove sample plate {barcode} from {reader} and keep it with the counterweight. "
        "Confirm when the carrier is empty and your hands are clear."
    )
    await retract_carrier(reader)
    return readings, plate_mean(readings)
