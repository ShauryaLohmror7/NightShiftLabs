"""Integration gate to run explicitly once A07 and A14's shared modules are available."""

import importlib
import json
import runpy

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from shared import devices
from shared.steps.reader import _helpers

from .test_compiler import OPTICS, action, compile_actions, input_action, ref, require_package


ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("engine", ["bodies", "prefect"])
async def test_integrated_entrypoint(tmp_path, monkeypatch, engine):
    from prefect.testing.utilities import prefect_test_harness

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PREFECT_SERVER_ANALYTICS_ENABLED", "false")
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    monkeypatch.setitem(devices._cache, "devices", [("Infinite 200 Pro - Sim 4", ["local-reader"])])
    all_wells = [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13)]
    actual = dict.fromkeys(all_wells, 0.015)
    actual["D9"] = 0.111
    sdk_client = MagicMock()
    monkeypatch.setattr(_helpers, "Client", lambda: sdk_client)
    sdk_client.__aenter__.return_value = sdk_client
    sdk_client.get_service = AsyncMock()
    reader = sdk_client.get_service.return_value
    reader.measurement_controller.read_absorbance.return_value = {
        "Wavelength": 492,
        "Bandwidth": 10,
        "WellIds": all_wells[::-1],
        "Absorbances": [actual[w] for w in reversed(all_wells)],
    }
    dest = tmp_path / "w42-quality-control"
    operator = input_action("scan", {"barcode": {"type": "string"}})
    read = action(
        "read", "measurement_controller.read_absorbance", deps=("scan",), params={**OPTICS, "wells": all_wells}
    )
    compute = action(
        "compute",
        "science.wash_result",
        kind="compute",
        resources=(),
        deps=("scan", "read"),
        params={
            "barcode": ref("scan", "barcode"),
            "readings": ref("read", "readings"),
            "wavelength_nm": ref("read", "wavelength_nm"),
            "threshold": 0.03,
        },
    )
    expected = {
        "protocol": "L1",
        "plate": "LOCAL-BC",
        "wavelength_nm": 492,
        "readings": actual,
        "mean": 0.016,
        "above_threshold": ["D9"],
        "passed": False,
    }
    package = require_package(compile_actions(dest, [compute, read, operator], expected, display_name="Level 1"))
    # Run only the unmodified organizer's workflow gate on this ephemeral package + real shared code.
    (tmp_path / "shared/src").mkdir(parents=True)
    (tmp_path / "shared/src/shared").symlink_to(Path(devices.__file__).parent, target_is_directory=True)
    checker = runpy.run_path(str(ROOT / "scripts/check.py"))
    monkeypatch.setitem(checker["check_workflows"].__globals__, "ROOT", tmp_path)
    checker["check_workflows"]()
    assert checker["problems"] == []

    monkeypatch.syspath_prepend(str(dest / "src"))
    entry = importlib.import_module("w42_quality_control.workflow")
    phase_file = Path(package.action_map["scan"].path)
    form_module = importlib.import_module("w42_quality_control." + phase_file.stem)

    async def scan(prompt, form, **kwargs):
        return form.model_validate({"barcode": "LOCAL-BC"})

    monkeypatch.setattr(form_module, "ask_operator", scan)
    logger = MagicMock()
    monkeypatch.setattr(entry, "get_logger", lambda: logger)
    if engine == "prefect":
        with prefect_test_harness():
            result = await entry.compiled_flow()
    else:
        for location in package.action_map.values():
            module = importlib.import_module("w42_quality_control." + Path(location.path).stem)
            flow = getattr(module, location.function)
            monkeypatch.setattr(entry, location.function, flow.fn.__wrapped__)
            if hasattr(module, "read_absorbance"):
                monkeypatch.setattr(module, "read_absorbance", module.read_absorbance.fn.__wrapped__)
        result = await entry.compiled_flow.fn.__wrapped__()
    assert result == expected
    sdk_client.get_service.assert_awaited_once_with("local-reader")
    reader.measurement_controller.read_absorbance.assert_awaited_once_with(**OPTICS, wells=all_wells)
    messages = [c.args[0] for c in logger.info.call_args_list if c.args[0].startswith("RESULT ")]
    assert [json.loads(m[7:]) for m in messages] == [expected]


def test_guardian_report_is_consumed(tmp_path, monkeypatch):
    from nightshift.compiler import compile_plan
    from nightshift.contracts import DeviceCapability, LabState
    from nightshift.guardian import validate
    from .test_compiler import FIXTURES, PLAN, SPEC

    cap = DeviceCapability.model_validate_json((FIXTURES / "DeviceCapability.json").read_text())
    state = LabState.model_validate_json((FIXTURES / "LabState.json").read_text()).model_copy(
        update={
            "connection": "connected",
            "plate_locations": {"sample": "IN_1"},
            "resource_states": {"reader.carrier": "extended"},
        }
    )
    monkeypatch.setenv("DEVICE_SET", cap.device_set)
    act = PLAN.actions[0].model_copy(update={"expected_effects": {"output_keys": list(SPEC.output_keys)}})
    plan = PLAN.model_copy(update={"actions": (act,)})
    verdict = validate(SPEC, plan, [cap], state)
    assert verdict.status == "passed"
    dest = tmp_path / "guarded-reader"
    rejection = compile_plan(SPEC, plan, verdict, dest)
    assert rejection.code == "unbound_runtime_guard"
    assert rejection.issues[0].rule_id == "guard.recheck"
    assert not dest.exists()
