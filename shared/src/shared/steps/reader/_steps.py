"""Tecan carrier handoff and 492 nm absorbance measurement steps."""

from prefect.cache_policies import NONE
from pydantic import validate_call
from unitelabs.sdk import step

from . import _helpers


@step(name="Extend reader carrier", cache_policy=NONE)
async def extend_carrier(device: str) -> None:
    await _helpers.extend(device)


@step(name="Retract reader carrier", cache_policy=NONE)
async def retract_carrier(device: str) -> None:
    await _helpers.retract(device)


@step(name="Read absorbance", cache_policy=NONE)
@validate_call(config={"strict": True})
async def read_absorbance(device: str, wells: list[str]) -> dict[str, float]:
    """Read the retracted carrier and return the actual OD for each requested well."""
    measurement = await _helpers.measure(device, wells)
    return measurement["readings"]


@step(name="Read absorbance with start time", cache_policy=NONE)
@validate_call(config={"strict": True})
async def read_absorbance_timed(device: str, wells: list[str]) -> dict:
    """Read once, capturing the UTC start at the measurement call for kinetic assays."""
    return await _helpers.measure(device, wells)
