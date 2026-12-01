from shared.steps.bioshake import release_clamp, secure_clamp, shake_plate
from shared.utils.operator_input import operator_confirm
from unitelabs.sdk import phase
from unitelabs.sdk.core.error import OutcomeUnknownError


@phase(name="01: Mix developed plate")
async def phase_mix(shaker: str) -> None:
    await operator_confirm(f"Put the developed sample plate on {shaker}. Confirm when seated and your hands are clear.")
    await secure_clamp(shaker)
    unknown_motion = False
    try:
        await shake_plate(shaker, speed_rpm=800, duration_s=120, acceleration_s=5)
    except OutcomeUnknownError:
        # A lost answer cannot establish that the rotor stopped. The safe-stop phase handles the clamp.
        unknown_motion = True
        raise
    finally:
        if not unknown_motion:
            await release_clamp(shaker)
