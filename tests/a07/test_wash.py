import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from shared.steps import bioshake, reader


class Shaker:
    def __init__(self):
        self.clamped = False
        self.fail = False
        self.calls = []

    async def secure(self):
        self.clamped = True

    async def release(self):
        self.clamped = False

    async def start_for_time(self, *, speed, duration, acceleration):
        if not self.clamped:
            message = "LabwareNotSecured"
            raise RuntimeError(message)
        self.calls.append((speed, duration, acceleration))
        if self.fail:
            raise asyncio.CancelledError


@pytest.mark.parametrize("cancel", [True, False])
async def test_shake_sequence_and_cleanup(bench, cancel):
    model = Shaker()
    service = bench.service(bioshake)
    service.clamp_controller = service.shaker_controller = model
    name = bench.name(bioshake)
    with pytest.raises(RuntimeError, match="LabwareNotSecured"):
        await bioshake.shake_plate.fn(name, 990, 5, 2)
    await bioshake.secure_clamp.fn(name)
    model.fail = cancel

    async def acquired():
        try:
            return await bioshake.shake_plate.fn(name, 990, 5, 2)
        finally:
            await bioshake.release_clamp.fn(name)

    if cancel:
        with pytest.raises(asyncio.CancelledError):
            await acquired()
    else:
        timing = await acquired()
        assert timing["started_at"] <= timing["ended_at"]
    assert model.calls == [(990, 5, 2)]
    assert not model.clamped


class Reader:
    def __init__(self):
        self.extended = False

    async def extend(self):
        self.extended = True

    async def retract(self):
        self.extended = False

    async def read_absorbance(
        self, *, wavelength, reference_wavelength, bandwidth, flashes, settle_time, plate_layout, wells
    ):
        if self.extended:
            message = "Carrier extended"
            raise RuntimeError(message)
        assert (wavelength, reference_wavelength, bandwidth, flashes, settle_time, plate_layout) == (
            492,
            0,
            10,
            10,
            0,
            "96",
        )
        assert wells == ["A1", "H12"]
        return {"Wavelength": 492, "Bandwidth": 10, "WellIds": ["H12", "A1"], "Absorbances": [0.2, 0.1]}


async def test_reader_carrier_and_returned_well_order(bench):
    model = Reader()
    service = bench.service(reader)
    service.carrier_controller = service.measurement_controller = model
    device = bench.id(reader)
    await reader.extend_carrier.fn(device)
    with pytest.raises(RuntimeError, match="extended"):
        await reader.read_absorbance.fn(device, ["A1", "H12"])
    await reader.retract_carrier.fn(device)
    assert await reader.read_absorbance.fn(device, ["A1", "H12"]) == {"A1": 0.1, "H12": 0.2}
    timed = await reader.read_absorbance_timed.fn(device, ["A1", "H12"])
    assert timed["at"].endswith("+00:00") and timed["readings"] == {"A1": 0.1, "H12": 0.2}


@pytest.mark.parametrize(
    "changed",
    [
        {"Wavelength": 450},
        {"Bandwidth": None},
        {"WellIds": ["A1", "A1"]},
        {"WellIds": ["A1", "A3"]},
        {"Absorbances": [0.0]},
        {"Absorbances": [False, 0.1]},
        {"Absorbances": [float("nan"), 0.1]},
        {"Absorbances": ["0.1", 0.1]},
    ],
)
async def test_malformed_read_never_yields_measurements(bench, changed):
    response = {"Wavelength": 492, "Bandwidth": 10, "WellIds": ["A1", "A2"], "Absorbances": [0.1, 0.2], **changed}
    read = AsyncMock(return_value=response)
    bench.service(reader).measurement_controller = SimpleNamespace(read_absorbance=read)
    with pytest.raises(ValueError):
        await reader.read_absorbance.fn(bench.id(reader), ["A1", "A2"])
    read.assert_awaited_once()


@pytest.mark.parametrize("wells", [[], "A1", ["H13"], ["A01"], ["A1", "A1"], ["A1", 2]])
async def test_bad_wells_rejected_before_connection(bench, wells):
    with pytest.raises(ValueError):
        await reader.read_absorbance.fn(bench.id(reader), wells)
    bench.factory.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        (99, 1, 1),
        (2501, 1, 1),
        (100, 0, 1),
        (100, 1000000, 1),
        (100, 1, 11),
        (100, 1, 0),
        (100, True, 1),
        (100, "2", 1),
    ],
)
async def test_bad_shake_rejected_before_connection(bench, args):
    with pytest.raises(ValueError):
        await bioshake.shake_plate.fn(bench.name(bioshake), *args)
    bench.factory.assert_not_called()
