"""Hettich SBS 300 rotor access, finite runs and temperature observation."""

from typing import Annotated

from prefect.cache_policies import NONE
from pydantic import Field, validate_call
from unitelabs.sdk import step

from . import _helpers


@step(name="Expose Hettich rotor position", cache_policy=NONE)
@validate_call(config={"strict": True})
async def open_position(device: str, position: Annotated[int, Field(ge=1, le=2)]) -> None:
    """Position the rotor first, then open the door for the operator or robot."""
    await _helpers.expose(device, position)


@step(name="Close Hettich door", cache_policy=NONE)
async def close_door(device: str) -> None:
    await _helpers.close(device)


@step(name="Spin balanced Hettich rotor", cache_policy=NONE)
@validate_call(config={"strict": True})
async def spin_plates(
    device: str,
    *,
    position_1: str,
    position_2: str,
    balanced: bool,
    rcf_mode: bool,
    target_rcf: Annotated[int, Field(ge=0, le=4615)],
    target_speed: Annotated[int, Field(ge=50, le=6300)],
    runtime_s: Annotated[int, Field(ge=1, le=59999)],
    ramp: Annotated[int, Field(ge=1, le=9)],
    brake: Annotated[int, Field(ge=0, le=9)],
    brake_cutoff_speed: Annotated[int, Field(ge=50)],
    time_at_speed: bool,
) -> dict:
    """Run to standstill with both observed occupants under the caller's rotor claim."""
    if not balanced or not position_1.strip() or not position_2.strip() or position_1.strip() == position_2.strip():
        message = "Both opposite positions require distinct identified plates and confirmed balance"
        raise ValueError(message)
    if brake_cutoff_speed > target_speed or (rcf_mode and target_rcf == 0):
        message = "Check brake cutoff against target speed and supply positive RCF in RCF mode"
        raise ValueError(message)
    return await _helpers.run(
        device, rcf_mode, target_rcf, target_speed, runtime_s, ramp, brake, brake_cutoff_speed, time_at_speed
    )


@step(name="Acknowledge Hettich rotor cycle limit", cache_policy=NONE)
async def acknowledge_max_cycles(device: str) -> None:
    """Call only from an authorized phase recovery for the documented start refusal."""
    await _helpers.acknowledge(device)


@step(name="Prewarm Hettich and observe temperature", cache_policy=NONE)
@validate_call(config={"strict": True})
async def prewarm(
    device: str,
    target_celsius: Annotated[float, Field(le=40, multiple_of=0.5, allow_inf_nan=False)],
    minimum_celsius: Annotated[float, Field(allow_inf_nan=False)],
    timeout_s: Annotated[float, Field(gt=0, allow_inf_nan=False)],
) -> dict:
    if minimum_celsius > target_celsius:
        message = "Minimum prewarm temperature exceeds target"
        raise ValueError(message)
    return await _helpers.prewarm(device, target_celsius, minimum_celsius, timeout_s)
