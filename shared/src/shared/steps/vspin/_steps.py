"""VSpin centrifuge with Access2 stage. The workcell owns plate identities."""

from typing import Annotated

from prefect.cache_policies import NONE
from pydantic import Field, validate_call
from unitelabs.sdk import step

from . import _helpers

Bucket = Annotated[int, Field(ge=1, le=2)]
Fraction = Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]


@step(name="Initialize VSpin and Access2", cache_policy=NONE)
async def initialize_loader(device: str) -> None:
    await _helpers.initialize(device)


@step(name="Load Access2 bucket", cache_policy=NONE)
@validate_call(config={"strict": True})
async def load_bucket(device: str, bucket_number: Bucket) -> None:
    await _helpers.load(device, bucket_number)


@step(name="Unload Access2 bucket", cache_policy=NONE)
@validate_call(config={"strict": True})
async def unload_bucket(device: str, bucket_number: Bucket) -> None:
    await _helpers.unload(device, bucket_number)


@step(name="Home VSpin rotor", cache_policy=NONE)
async def home_rotor(device: str) -> None:
    await _helpers.home(device)


@step(name="Spin balanced VSpin buckets", cache_policy=NONE)
@validate_call(config={"strict": True})
async def spin_plates(
    device: str,
    *,
    bucket_1: str,
    bucket_2: str,
    balanced: bool,
    speed_rpm: Annotated[int, Field(ge=1, le=1875)],
    duration_s: Annotated[int, Field(ge=0)],
    acceleration: Fraction,
    deceleration: Fraction,
) -> dict:
    if not balanced or not bucket_1.strip() or not bucket_2.strip() or bucket_1.strip() == bucket_2.strip():
        message = "Both buckets require distinct identified plates and confirmed balance"
        raise ValueError(message)
    return await _helpers.run(device, speed_rpm, duration_s, acceleration, deceleration)
