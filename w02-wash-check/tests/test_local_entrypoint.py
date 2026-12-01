"""Exercise the actual SDK workflow, phases and steps with local operator/device boundaries."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from prefect.testing.utilities import prefect_test_harness
from shared import devices
from shared.steps.bioshake import _helpers as shaker_helpers
from shared.steps.reader import _helpers as reader_helpers
from w02_wash_check import phase_01_mix, phase_02_read, phase_03_return, workflow


async def test_wash_entrypoint(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVICE_SET", "sim-1")
    monkeypatch.setenv("PREFECT_SERVER_ANALYTICS_ENABLED", "false")
    inventory = [("BioShake 3000-T elm - Sim 1", ["shaker"]), ("Infinite 200 Pro - Sim 1", ["reader"])]
    monkeypatch.setitem(devices._cache, "devices", inventory)
    trace = []
    wells = [f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13)]
    readings = dict.fromkeys(wells, 0.005)
    readings["H12"] = 0.101

    def observed(action, response=None):
        def record(*args, **kwargs):
            trace.append(action)
            return response
        return AsyncMock(side_effect=record)

    shake = observed("shake")
    measure = observed("read", {
        "Wavelength": 492, "Bandwidth": 10, "WellIds": wells[::-1],
        "Absorbances": [readings[well] for well in reversed(wells)],
    })
    services = {
        "shaker": SimpleNamespace(
            clamp_controller=SimpleNamespace(secure=observed("secure"), release=observed("release")),
            shaker_controller=SimpleNamespace(start_for_time=shake),
        ),
        "reader": SimpleNamespace(
            carrier_controller=SimpleNamespace(extend=observed("extend"), retract=observed("retract")),
            measurement_controller=SimpleNamespace(read_absorbance=measure),
        ),
    }
    client = MagicMock()
    client.__aenter__.return_value = client
    client.get_service = AsyncMock(side_effect=services.__getitem__)
    for module in (shaker_helpers, reader_helpers):
        monkeypatch.setattr(module, "Client", lambda: client)
    barcode = phase_02_read.LoadedPlate(barcode="LOCAL-QA")
    monkeypatch.setattr(phase_01_mix, "operator_confirm", observed("load shaker"))
    monkeypatch.setattr(phase_02_read, "ask_operator", observed("transfer and scan", barcode))
    monkeypatch.setattr(phase_03_return, "operator_confirm", observed("return plate"))
    logger = MagicMock()
    monkeypatch.setattr(workflow, "get_logger", lambda: logger)

    with prefect_test_harness():
        await workflow.wash_check_flow()

    shake.assert_awaited_once_with(speed=500, acceleration=5, duration=60)
    measure.assert_awaited_once_with(
        wavelength=492, reference_wavelength=0, bandwidth=10, flashes=10,
        settle_time=0, plate_layout="96", wells=wells,
    )
    messages = [call.args[0] for call in logger.info.call_args_list]
    result, = [json.loads(message[7:]) for message in messages if message.startswith("RESULT ")]
    assert result == {
        "protocol": "L1", "plate": "LOCAL-QA", "wavelength_nm": 492, "readings": readings,
        "mean": 0.006, "above_threshold": ["H12"], "passed": False,
    }
    assert trace == [
        "load shaker", "secure", "shake", "release", "extend", "transfer and scan",
        "retract", "read", "extend", "return plate", "retract",
    ]
