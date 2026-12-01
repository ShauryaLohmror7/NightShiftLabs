"""Atomic BioShake steps. Hold the device claim until the phase releases the clamp."""

from typing import Annotated

from prefect.cache_policies import NONE
from pydantic import Field, validate_call
from unitelabs.sdk import step

from . import _helpers


@step(name="Secure BioShake clamp", cache_policy=NONE)
async def secure_clamp(device: str) -> None:
    await _helpers.secure(device)


@step(name="Shake clamped plate", cache_policy=NONE)
@validate_call(config={"strict": True})
async def shake_plate(
    device: str,
    speed_rpm: Annotated[int, Field(ge=100, le=2500)],
    duration_s: Annotated[int, Field(ge=1, le=999999)],
    acceleration_s: Annotated[int, Field(ge=1, le=10)],
) -> dict:
    """Await the timed shake. The calling phase releases its acquired clamp in finally."""
    return await _helpers.shake(device, speed_rpm, duration_s, acceleration_s)


@step(name="Release BioShake clamp", cache_policy=NONE)
async def release_clamp(device: str) -> None:
    await _helpers.release(device)
