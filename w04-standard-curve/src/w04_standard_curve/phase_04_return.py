from shared.steps.reader import extend_carrier, retract_carrier
from shared.utils.operator_input import OperatorConfirmation, ask_operator, operator_confirm
from unitelabs.sdk import phase


@phase(name="04: Return plate to bench")
async def phase_return(reader: str, barcode: str, check_idle: bool = False) -> None:
    if check_idle:
        prompt = (
            f"Acquisition of plate {barcode} was interrupted. Check that {reader} has stopped measuring "
            "and its carrier path is clear. Confirm only when it is safe to extend the carrier for unloading."
        )
        answer = await ask_operator(prompt, OperatorConfirmation, description=prompt)
        if not answer.confirmed:
            raise RuntimeError(f"Cannot unload {barcode}: reader standstill or carrier clearance is unconfirmed")
    await extend_carrier(reader)
    await operator_confirm(
        f"Remove standard curve plate {barcode} from the extended carrier of {reader} and return it to the bench. "
        "Confirm when the carrier is empty and your hands are clear."
    )
    await retract_carrier(reader)
