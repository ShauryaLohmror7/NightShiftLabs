"""STX110-HCBT event simulation, including synchronization at the transfer station."""

from typing import Annotated

from prefect.cache_policies import NONE
from pydantic import Field, validate_call
from unitelabs.sdk import step

from . import _helpers

Cassette = Annotated[int, Field(ge=1, le=5)]
Level = Annotated[int, Field(ge=1, le=22)]


@step(name="Initialize STX incubator", cache_policy=NONE)
async def initialize_incubator(device: str) -> None:
    await _helpers.initialize(device)


@step(name="Set incubator CO2", cache_policy=NONE)
@validate_call(config={"strict": True})
async def set_co2(device: str, target_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]) -> None:
    await _helpers.set_co2(device, target_percent)


@step(name="Load incubator slot", cache_policy=NONE)
@validate_call(config={"strict": True})
async def load_slot(device: str, cassette: Cassette, level: Level) -> None:
    await _helpers.load(device, cassette, level)


@step(name="Unload incubator slot", cache_policy=NONE)
@validate_call(config={"strict": True})
async def unload_slot(device: str, cassette: Cassette, level: Level) -> None:
    await _helpers.unload(device, cassette, level)
