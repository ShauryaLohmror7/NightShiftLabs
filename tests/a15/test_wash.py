"""Execute the actual workflow and phase bodies with fixture instruments and human answers."""

import json
import sys
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def wash(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "w02-wash-check/src"))
    # Install missing owner interfaces only for this fixture; deployed code has no local fallback.
    for name, exports in {
        "shared.steps.bioshake": ["release_clamp", "secure_clamp", "shake_plate"],
        "shared.steps.reader": ["extend_carrier", "read_absorbance", "retract_carrier"],
        "shared.library.science": ["wash_result"],
    }.items():
        if find_spec(name) is None:
            module = ModuleType(name)
            for export in exports:
                setattr(module, export, Mock())
            monkeypatch.setitem(sys.modules, name, module)
    names = ("phase_01_mix", "phase_02_read", "phase_03_return", "workflow")
    mix, read, teardown, workflow = [import_module("w02_wash_check." + name) for name in names]
    calls = Mock()
    wells = {f"{r}{c}": 0.005 for r in "ABCDEFGH" for c in range(1, 13)}
    wells["H12"] = 0.101
    for module, name, result in (
        (mix, "operator_confirm", None),
        (mix, "secure_clamp", None),
        (mix, "shake_plate", None),
        (mix, "release_clamp", None),
        (read, "extend_carrier", None),
        (read, "ask_operator", SimpleNamespace(barcode="fixture-plate")),
        (read, "retract_carrier", None),
        (read, "read_absorbance", wells),
        (teardown, "extend_carrier", None),
        (teardown, "operator_confirm", None),
        (teardown, "retract_carrier", None),
    ):
        action = AsyncMock(return_value=result)
        monkeypatch.setattr(module, name, action)
        calls.attach_mock(action, name)
    # Exercise correctness with the real reduction when the A14 module is installed.
    if isinstance(teardown.wash_result, Mock):

        def fixture_reducer(barcode, readings, threshold, wavelength_nm):
            assert threshold == 0.005 and wavelength_nm == 492
            return {"plate": barcode, "readings": readings, "passed": False}

        monkeypatch.setattr(teardown, "wash_result", fixture_reducer)
    for name, phase in [
        ("phase_mix", mix.phase_mix),
        ("phase_read", read.phase_read),
        ("phase_return", teardown.phase_return),
    ]:
        monkeypatch.setattr(workflow, name, phase.fn)
    logger = Mock()
    monkeypatch.setattr(workflow, "get_logger", lambda: logger)
    monkeypatch.setattr(read, "get_logger", lambda: logger)
    monkeypatch.setenv("DEVICE_SET", "sim-10")
    yield workflow.wash_check_flow.fn, calls, wells, logger, mix, read
    for name in names:
        sys.modules.pop("w02_wash_check." + name, None)


async def test_wash_check(wash):
    flow, calls, wells, logger, mix, read = wash
    await flow()
    assert [c[0] for c in calls.mock_calls] == [
        "operator_confirm",
        "secure_clamp",
        "shake_plate",
        "release_clamp",
        "extend_carrier",
        "ask_operator",
        "retract_carrier",
        "read_absorbance",
        "extend_carrier",
        "operator_confirm",
        "retract_carrier",
    ]
    mix.shake_plate.assert_awaited_once_with(
        "BioShake 3000-T elm - Sim 10", speed_rpm=500, duration_s=60, acceleration_s=5
    )
    read.read_absorbance.assert_awaited_once_with("Infinite 200 Pro - Sim 10", list(wells))
    assert read.ask_operator.await_args.args[1] is read.LoadedPlate
    messages = [c.args[0] for c in logger.info.call_args_list]
    assert json.loads(messages[-2].removeprefix("WASH_READINGS ")) == {"readings": wells, "wavelength_nm": 492}
    assert sum(m.startswith("RESULT ") for m in messages) == 1
    result = json.loads(messages[-1].removeprefix("RESULT "))
    assert result["readings"] == wells and result["plate"] == "fixture-plate" and result["passed"] is False


async def test_shake_failure_releases_clamp(wash):
    flow, _, _, logger, mix, read = wash
    mix.shake_plate.side_effect = RuntimeError("fixture timed shake failed")
    with pytest.raises(RuntimeError, match="fixture"):
        await flow()
    mix.release_clamp.assert_awaited_once()
    read.extend_carrier.assert_not_awaited()
    assert not any(c.args[0].startswith("RESULT ") for c in logger.info.call_args_list)


async def test_unconfirmed_transfer_does_not_move_carrier(wash):
    flow, _, _, _, _, read = wash
    read.ask_operator.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        await flow()
    read.retract_carrier.assert_not_awaited()
    read.read_absorbance.assert_not_awaited()
