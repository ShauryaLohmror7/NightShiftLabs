from shared.steps.bioshake import release_clamp, secure_clamp, shake_plate
from shared.utils.operator_input import operator_confirm
from unitelabs.sdk import phase


@phase(name="01: Mix washed plate")
async def phase_mix(shaker: str) -> None:
    await operator_confirm(f"Move the washed plate from the bench onto {shaker}. Confirm when it is seated.")
    await secure_clamp(shaker)
    try:
        await shake_plate(shaker, speed_rpm=500, duration_s=60, acceleration_s=5)
    finally:
        # The timed shake stops on completion, failure or cancellation (DEVICES.md).
        await release_clamp(shaker)
