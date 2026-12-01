import asyncio
from unittest.mock import AsyncMock, MagicMock, call

import pytest

from shared.steps import hettich, vspin


HETTICH = dict(
    position_1="P",
    position_2="CW",
    balanced=True,
    rcf_mode=True,
    target_rcf=300,
    target_speed=1600,
    runtime_s=60,
    ramp=9,
    brake=9,
    brake_cutoff_speed=50,
    time_at_speed=True,
)
VSPIN = dict(
    bucket_1="CW", bucket_2="P", balanced=True, speed_rpm=1180, duration_s=8, acceleration=0.25, deceleration=0.75
)


async def test_hettich_door_order_and_cycle_refusal(bench):
    service, device = bench.service(hettich), bench.name(hettich)
    calls = MagicMock()
    service.rotor_movement_controller = calls.movement = AsyncMock()
    service.door_controller = calls.door = AsyncMock()
    service.centrifuge_controller = calls.rotor = AsyncMock()
    service.error_controller = calls.error = AsyncMock()
    calls.rotor.get_config.return_value = {"Radius": 104}
    calls.rotor.start.side_effect = [RuntimeError("MaxCyclesPassedError"), None]
    await hettich.open_position.fn(device, 2)
    await hettich.close_door.fn(device)
    with pytest.raises(RuntimeError, match="MaxCyclesPassedError"):
        await hettich.spin_plates.fn(device, **HETTICH)
    sent = dict(
        rcf_mode=True,
        target_rcf=300,
        target_speed=1600,
        radius=104,
        runtime=60,
        ramp=9,
        brake=9,
        brake_cutoff_speed=50,
        time_at_speed=True,
    )
    assert calls.mock_calls == [
        call.movement.move_to(position=2, fast=True),
        call.door.open(),
        call.door.close(),
        call.rotor.get_config(),
        call.rotor.update(**sent),
        call.rotor.start(),
    ]
    # Only an explicit phase recovery can acknowledge a documented refusal and run again.
    await hettich.acknowledge_max_cycles.fn(device)
    result = await hettich.spin_plates.fn(device, **HETTICH)
    assert calls.mock_calls[-4:] == [
        call.error.acknowledge_max_cycles(),
        call.rotor.get_config(),
        call.rotor.update(**sent),
        call.rotor.start(),
    ]
    assert result["settings"] == sent
    assert result["started_at"] <= result["ended_at"]


@pytest.mark.parametrize("config", [None, {"Radius": False}, {"Radius": 0}, {}, {"Radius": "104"}])
async def test_hettich_unknown_config_never_starts(bench, config):
    rotor = bench.service(hettich).centrifuge_controller = AsyncMock()
    rotor.get_config.return_value = config
    with pytest.raises(ValueError):
        await hettich.spin_plates.fn(bench.id(hettich), **HETTICH)
    rotor.update.assert_not_awaited()
    rotor.start.assert_not_awaited()


@pytest.mark.parametrize(
    "change",
    [
        {"position_1": ""},
        {"position_2": " P"},
        {"balanced": False},
        {"balanced": "true"},
        {"runtime_s": 0},
        {"runtime_s": 60000},
        {"ramp": 0},
        {"brake": 10},
        {"brake_cutoff_speed": 49},
        {"brake_cutoff_speed": 2000},
        {"target_rcf": 4616},
        {"target_speed": 6301},
        {"target_rcf": 0},
        {"time_at_speed": 1},
    ],
)
async def test_hettich_settings_rejected_prior_to_connect(bench, change):
    with pytest.raises(ValueError):
        await hettich.spin_plates.fn(bench.id(hettich), **(HETTICH | change))
    bench.factory.assert_not_called()


async def test_hettich_failed_move_never_opens_door(bench):
    service = bench.service(hettich)
    service.rotor_movement_controller = AsyncMock()
    service.door_controller = AsyncMock()
    service.rotor_movement_controller.move_to.side_effect = RuntimeError("RunInProgressError")
    with pytest.raises(RuntimeError):
        await hettich.open_position.fn(bench.id(hettich), 1)
    service.door_controller.open.assert_not_awaited()


class TemperatureStream:
    def __init__(self, values, stall=False):
        self.values = values
        self.closed = False
        self.stall = stall

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.closed = True

    async def __aiter__(self):
        for value in self.values:
            yield value
        if self.stall:
            await asyncio.Event().wait()


async def test_hettich_subscription_receipt_is_not_temperature_evidence(bench):
    header = {"action": "test-command", "created": 1796129650780, "source": "simulator", "id": "test-receipt"}
    temperature = bench.service(hettich).temperature_controller = AsyncMock()
    for frames, expected_error in [
        ([header, 32.0, 37.0], None),
        ([header], RuntimeError),
        ([header, header, 37.0], ValueError),
        ([{"value": 37.0}], ValueError),
    ]:
        stream = TemperatureStream(frames)
        temperature.subscribe_current.return_value = stream
        run = hettich.prewarm.fn(bench.name(hettich), 37.0, 36.5, 1)
        if expected_error:
            with pytest.raises(expected_error):
                await run
        else:
            result = await run
            assert [v["celsius"] for v in result["temperatures"]] == [32.0, 37.0]
        assert stream.closed


@pytest.mark.parametrize(
    ("values", "stall", "exception"),
    [
        ([20.5, 36.0, 36.5, 37.0], False, None),
        ([35.5], False, RuntimeError),
        ([float("nan")], False, ValueError),
        ([35.5], True, TimeoutError),
    ],
)
async def test_temperature_uses_observations_and_always_closes_stream(bench, values, stall, exception):
    stream = TemperatureStream(values, stall)
    temperature = bench.service(hettich).temperature_controller = AsyncMock()
    temperature.subscribe_current.return_value = stream
    observe = hettich.prewarm.fn(bench.name(hettich), 37.0, 36.5, 0.02 if stall else 1.0)
    if exception:
        with pytest.raises(exception):
            await observe
    else:
        result = await observe
        assert [s["celsius"] for s in result["temperatures"]] == values[:3]
        assert result["started_at"] <= result["reached_at"] == result["temperatures"][-1]["at"]
    assert temperature.mock_calls == [call.update(target=37.0), call.subscribe_current()]
    assert stream.closed


class Access2:
    def __init__(self):
        self.ready = self.homed = False
        self.buckets = {}
        self.stage = None
        self.spin = None

    async def initialize(self, *, skip_autoloader):
        assert skip_autoloader is False
        self.ready = True

    async def home(self):
        self.homed = True

    async def load(self, *, bucket_number):
        if not self.ready:
            message = "NotInitializedError"
            raise RuntimeError(message)
        assert self.stage and bucket_number not in self.buckets
        self.buckets[bucket_number], self.stage = self.stage, None

    async def unload(self, *, bucket_number):
        assert self.stage is None
        self.stage = self.buckets.pop(bucket_number)

    async def start(self, *, speed, duration, acceleration, deceleration):
        if not self.homed:
            message = "NotInHomeError"
            raise RuntimeError(message)
        assert set(self.buckets) == {1, 2}
        self.spin = (speed, duration, acceleration, deceleration)


async def test_vspin_init_load_home_spin_unload(bench):
    model = Access2()
    service = bench.service(vspin)
    service.device_service = service.autoloader_controller = service.centrifuge_controller = model
    device = bench.id(vspin)
    with pytest.raises(RuntimeError, match="NotInitializedError"):
        await vspin.load_bucket.fn(device, 1)
    await vspin.initialize_loader.fn(device)
    model.stage = "CW"
    await vspin.load_bucket.fn(device, 1)
    model.stage = "P"
    await vspin.load_bucket.fn(device, 2)
    with pytest.raises(RuntimeError, match="NotInHomeError"):
        await vspin.spin_plates.fn(device, **VSPIN)
    await vspin.home_rotor.fn(device)
    result = await vspin.spin_plates.fn(device, **VSPIN)
    assert model.spin == (1180, 8, 0.25, 0.75)
    assert result["started_at"] <= result["ended_at"]
    await vspin.unload_bucket.fn(device, 2)
    assert (model.stage, model.buckets) == ("P", {1: "CW"})


@pytest.mark.parametrize(
    "change",
    [
        {"speed_rpm": 1876},
        {"speed_rpm": 0},
        {"acceleration": 0},
        {"deceleration": 0},
        {"acceleration": float("inf")},
        {"deceleration": 1.1},
        {"duration_s": -1},
        {"balanced": False},
        {"bucket_1": "P"},
        {"bucket_2": None},
        {"bucket_2": " "},
    ],
)
async def test_vspin_rejects_bad_settings(bench, change):
    with pytest.raises(ValueError):
        await vspin.spin_plates.fn(bench.id(vspin), **(VSPIN | change))
    bench.factory.assert_not_called()


async def test_hettich_multi_field_config_and_rpm_mode(bench):
    rotor = bench.service(hettich).centrifuge_controller = AsyncMock()
    rotor.get_config.return_value = {"radius": 104.0}
    await hettich.spin_plates.fn(bench.id(hettich), **(HETTICH | {"rcf_mode": False, "target_rcf": 0}))
    sent = rotor.update.await_args.kwargs
    assert sent["rcf_mode"] is False and sent["target_rcf"] == 0
    assert sent["radius"] == 104 and type(sent["radius"]) is int
