from inspect import signature
from importlib.metadata import version

import pytest
from prefect.cache_policies import NONE
from unitelabs.sdk import Client, step

from shared.steps import bioshake, reader, hettich, vspin, stx


CONNECTIONS = [
    (bioshake, bioshake.release_clamp, ()),
    (reader, reader.extend_carrier, ()),
    (hettich, hettich.open_position, (2,)),
    (vspin, vspin.load_bucket, (1,)),
    (stx, stx.unload_slot, (2, 5)),
]


@pytest.mark.parametrize(("module", "task", "args"), CONNECTIONS)
@pytest.mark.parametrize("reference", ["foreign name", "foreign ID", "wrong type", "unknown"])
async def test_real_device_gate_precedes_client_creation(bench, module, task, args, reference):
    other = reader if module is not reader else stx
    target = {
        "foreign name": bench.name(module).replace("Sim 3", "Sim 10"),
        "foreign ID": bench.id(module).removesuffix("-3") + "-10",
        "wrong type": bench.id(other),
        "unknown": "missing",
    }[reference]
    with pytest.raises(ValueError):
        await task.fn(target, *args)
    bench.factory.assert_not_called()


async def test_service_lookup_failure_closes_client_without_retry(bench):
    bench.client.get_service.side_effect = ConnectionError("synthetic transport failure")
    with pytest.raises(ConnectionError):
        await reader.retract_carrier.fn(bench.name(reader))
    bench.client.get_service.assert_awaited_once_with(bench.id(reader))
    bench.client.__aexit__.assert_awaited_once()


@pytest.mark.parametrize(
    ("mod", "task", "args"),
    [
        (hettich, hettich.open_position, (3,)),
        (hettich, hettich.prewarm, (41.0, 37.0, 2)),
        (hettich, hettich.prewarm, (37.25, 37.0, 2)),
        (hettich, hettich.prewarm, (37.0, 38.0, 2)),
        (hettich, hettich.prewarm, (37.0, 36.0, float("inf"))),
        (vspin, vspin.load_bucket, (True,)),
        (vspin, vspin.unload_bucket, (0,)),
        (stx, stx.load_slot, (6, 1)),
        (stx, stx.unload_slot, (1, 23)),
        (stx, stx.set_co2, (101,)),
        (stx, stx.set_co2, (float("nan"),)),
    ],
)
async def test_bad_arguments_never_connect(bench, mod, task, args):
    with pytest.raises(ValueError):
        await task.fn(bench.id(mod), *args)
    bench.factory.assert_not_called()


def test_installed_sdk_and_frozen_step_contract():
    assert version("unitelabs-sdk").split(".")[:2] == ["0", "23"]
    assert tuple(signature(Client.get_service).parameters) == ("self", "service_id")
    assert "cache_policy" in signature(step).parameters
    assert tuple(signature(bioshake.shake_plate).parameters) == ("device", "speed_rpm", "duration_s", "acceleration_s")
    assert tuple(signature(reader.read_absorbance).parameters) == ("device", "wells")
    for mod, _, _ in CONNECTIONS:
        for name in mod.__all__:
            task = getattr(mod, name)
            assert task.retries == 0
            assert task.cache_policy == NONE
