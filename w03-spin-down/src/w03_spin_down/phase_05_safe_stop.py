from shared.utils.operator_input import operator_confirm
from unitelabs.sdk import phase


@phase(name="05: Reconcile devices after failure")
async def phase_safe_stop(shaker: str, hettich: str, reader: str) -> None:
    # A missing motion response or handoff confirmation makes blind mechanical cleanup unsafe.
    await operator_confirm(
        f"Stop processing. Keep the door of {hettich} closed while the rotor may be moving. "
        "If active, use the normal stop control and verify standstill at the instrument. Leave its door closed. "
        f"Verify {shaker} is idle before releasing its clamp. Verify {reader} is idle and the carrier area is "
        "clear before returning the carrier to its retracted position. Account for the sample and counterweight. "
        "Confirm only after all three devices are stationary and secured. If any state cannot be verified, "
        "leave the run paused and contact the operator in charge."
    )
