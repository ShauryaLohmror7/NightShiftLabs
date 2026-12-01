import json

from shared.steps.bioshake import release_clamp, secure_clamp, shake_plate
from shared.utils.operator_input import operator_confirm
from unitelabs.sdk import get_logger, phase


@phase(name="01: Mix standard curve plate")
async def phase_mix(shaker: str) -> None:
    await operator_confirm(f"Move the standard curve plate from the bench onto {shaker}. Confirm when seated.")
    await secure_clamp(shaker)
    try:
        # Acceleration of 5 s is the setting used by the event shaker example.
        shake = await shake_plate(shaker, speed_rpm=600, duration_s=60, acceleration_s=5)
        get_logger().info("CURVE_MIX " + json.dumps(shake, allow_nan=False))
    finally:
        await release_clamp(shaker)
