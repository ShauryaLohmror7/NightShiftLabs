"""Run the workflow, phases and integrated step bodies against local device boundaries."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from shared import devices
from shared.library.science import WELLS
from shared.steps.bioshake import _helpers as shaker_helpers
from shared.steps.reader import _helpers as reader_helpers
from w04_standard_curve import phase_01_mix as mix
from w04_standard_curve import phase_02_load as load
from w04_standard_curve import phase_03_read as read
from w04_standard_curve import phase_04_return as unload
from w04_standard_curve import phase_05_analyze as analyze
from w04_standard_curve import workflow


def plate(scale, pair):
    codes = dict.fromkeys(WELLS, 1)
    for row in "AB":
        for col in range(2, 10):
            codes[f"{row}{col}"] = col + 1
    codes["C2"], codes["C3"] = pair
    return {well: code * scale / 1000 for well, code in codes.items()}


@pytest.fixture
def bench(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVICE_SET", "sim-3")
    inventory = [(f"{device} - Sim 3", [key]) for device, key in
                 [("BioShake 3000-T elm", "shaker"), ("Infinite 200 Pro", "reader")]]
    monkeypatch.setitem(devices._cache, "devices", inventory)
    trace = []
    state = SimpleNamespace(plates=[], choice=None, elapsed=0, read_count=0)

    def action(name, response=None):
        def run(*args, **kwargs):
            trace.append(name)
            return response
        return AsyncMock(side_effect=run)

    async def measure(**kwargs):
        trace.append("read")
        obs = state.plates[state.read_count]
        state.read_count += 1
        state.elapsed += 2
        return {"WellIds": list(reversed(obs)), "Absorbances": list(reversed(obs.values())),
                "Wavelength": 492, "Bandwidth": 10}

    async def advance(seconds):
        trace.append("wait")
        state.elapsed += seconds

    class Clock:
        @staticmethod
        def now(tz):
            return datetime(2026, 12, 1, 0, 0, tzinfo=tz) + timedelta(seconds=state.elapsed)

    async def choose(prompt, form, *, description):
        trace.append("choose")
        assert form is analyze.ReadSelection and prompt == description and "fixture-L3" in prompt
        return form(read=state.choice)

    shake = action("shake")
    acquire = AsyncMock(side_effect=measure)
    services = {
        "reader": SimpleNamespace(
            measurement_controller=SimpleNamespace(read_absorbance=acquire),
            carrier_controller=SimpleNamespace(extend=action("extend"), retract=action("retract")),
        ),
        "shaker": SimpleNamespace(
            shaker_controller=SimpleNamespace(start_for_time=shake),
            clamp_controller=SimpleNamespace(secure=action("secure"), release=action("release")),
        ),
    }
    client = MagicMock()
    client.__aenter__.return_value = client
    client.get_service = AsyncMock(side_effect=services.__getitem__)
    for module in (shaker_helpers, reader_helpers):
        monkeypatch.setattr(module, "Client", lambda: client)
        monkeypatch.setattr(module, "datetime", Clock)
    monkeypatch.setattr(read, "sleep", AsyncMock(side_effect=advance))
    monkeypatch.setattr(read, "monotonic", lambda: state.elapsed)
    monkeypatch.setattr(mix, "operator_confirm", action("load shaker"))
    monkeypatch.setattr(load, "ask_operator", action("scan", load.LoadedPlate(barcode="fixture-L3")))
    monkeypatch.setattr(unload, "operator_confirm", action("confirm return"))
    monkeypatch.setattr(unload, "ask_operator", action("check idle", unload.OperatorConfirmation(confirmed=True)))
    monkeypatch.setattr(analyze, "ask_operator", AsyncMock(side_effect=choose))
    for module, names in [
        (mix, ["secure_clamp", "release_clamp", "shake_plate"]),
        (load, ["extend_carrier", "retract_carrier"]),
        (read, ["read_absorbance_timed"]),
        (unload, ["extend_carrier", "retract_carrier"]),
        (workflow, ["phase_mix", "phase_load", "phase_read", "phase_return", "phase_analyze"]),
    ]:
        for name in names:
            monkeypatch.setattr(module, name, getattr(module, name).fn)
    logger = MagicMock()
    for module in (mix, load, read, analyze, workflow):
        monkeypatch.setattr(module, "get_logger", lambda: logger)

    def records(prefix):
        return [json.loads(c.args[0][len(prefix):]) for c in logger.info.call_args_list if c.args[0].startswith(prefix)]

    return SimpleNamespace(trace=trace, state=state, acquire=acquire, shake=shake, records=records)


@pytest.mark.parametrize(("scales", "choice", "used", "concentration"), [
    ((39, 39), None, "mean", 40),                      # agreement, distinct sample values
    ((39, 41), None, "mean", (30*39 + 50*41)/80),     # exactly 5%
    ((39, 50), "A", "A", 30),
    ((39, 50), "B", "B", 50),
])
async def test_default_acquisition_and_quantification(bench, scales, choice, used, concentration):
    a, b = plate(scales[0], (4, 6)), plate(scales[1], (6, 8))
    bench.state.plates, bench.state.choice = [a, b], choice
    await workflow.standard_curve_flow.fn()
    assert bench.trace == ["load shaker", "secure", "shake", "release", "extend", "scan", "retract",
                           "read", "wait", "read", "extend", "confirm return", "retract"] + (["choose"] if choice else [])
    bench.shake.assert_awaited_once_with(speed=600, acceleration=5, duration=60)
    assert bench.acquire.await_count == 2
    for call in bench.acquire.await_args_list:
        assert call.kwargs == {"wavelength": 492, "reference_wavelength": 0, "bandwidth": 10, "flashes": 10,
                               "settle_time": 0, "plate_layout": "96", "wells": list(WELLS)}
    read.sleep.assert_awaited_once_with(120)
    assert bench.records("CURVE_WAIT ") == [{"elapsed_s": 120, "plate": "fixture-L3"}]
    captured = bench.records("CURVE_READ ")
    assert [(e["read"], e["readings"]) for e in captured] == [("A", a), ("B", b)]
    first, second = [datetime.fromisoformat(e["at"]) for e in captured]
    assert first.tzinfo == UTC and (second - first).total_seconds() == 122
    assert bench.records("OPERATOR_BARCODE ") == [{"barcode": "fixture-L3"}]
    assert bench.records("OPERATOR_READ_CHOICE ") == ([{"plate": "fixture-L3", "read": choice}] if choice else [])
    result, = bench.records("RESULT ")
    assert set(result) == {"protocol", "plate", "raw", "read_difference_pct", "used", "blank", "fit", "samples"}
    assert (result["protocol"], result["plate"], result["used"]) == ("L3", "fixture-L3", used)
    assert result["raw"] == {"A": a, "B": b}
    assert result["read_difference_pct"] == pytest.approx(200 * abs(scales[0] - scales[1]) / sum(scales))
    scale = {"A": scales[0], "B": scales[1], "mean": sum(scales) / 2}[used]
    assert result["blank"] == scale/1000
    assert result["fit"] == {"slope": scale/10000, "intercept": scale/1000, "r2": 1}
    assert set(result["samples"]) == {f"S{i:02}" for i in range(1, 31)}
    sample = result["samples"]["S01"]
    assert sample["conc_ng_ml"] == pytest.approx(concentration)
    assert sample["cv_pct"] == pytest.approx(100 * 2**0.5 * 10 / concentration)
    assert sample["flags"] == ["cv"]


async def test_second_read_failure_preserves_first_observation_and_returns_plate(bench):
    a = plate(39, (4, 6))
    bench.state.plates = [a, {"A1": 0}]
    with pytest.raises(ValueError, match="incomplete well"):
        await workflow.standard_curve_flow.fn()
    assert [r["readings"] for r in bench.records("CURVE_READ ")] == [a]
    assert bench.acquire.await_count == 2
    assert bench.trace[-4:] == ["check idle", "extend", "confirm return", "retract"]
    assert not bench.records("RESULT ")


async def test_unreconciled_reader_is_left_stationary(bench):
    bench.state.plates = [{"A1": 0}]
    unload.ask_operator.side_effect = None
    unload.ask_operator.return_value = unload.OperatorConfirmation(confirmed=False)
    with pytest.raises(RuntimeError, match="unconfirmed"):
        await workflow.standard_curve_flow.fn()
    assert bench.trace[-1] == "read"
    assert bench.trace.count("extend") == 1
    assert not bench.records("RESULT ")


async def test_shake_failure_releases_clamp_before_handoff(bench):
    bench.shake.side_effect = RuntimeError("shake failed")
    with pytest.raises(RuntimeError, match="shake failed"):
        await workflow.standard_curve_flow.fn()
    assert bench.trace == ["load shaker", "secure", "release"]
    assert not bench.records("RESULT ")


async def test_operator_timeouts_do_not_trigger_motion_or_fallback(bench):
    load.ask_operator.side_effect = TimeoutError("scan")
    with pytest.raises(TimeoutError, match="scan"):
        await workflow.standard_curve_flow.fn()
    assert bench.trace[-1] == "extend"
    assert not bench.records("RESULT ")


async def test_choice_failure_never_substitutes_mean(bench):
    bench.state.plates = [plate(39, (4, 6)), plate(50, (6, 8))]
    bench.state.choice = "mean"
    with pytest.raises(ValidationError):
        await workflow.standard_curve_flow.fn()
    assert bench.trace[-2:] == ["retract", "choose"]
    assert not bench.records("RESULT ")


async def test_exact_disagreement_above_limit_survives_display_rounding(bench):
    a, b = plate(39, (4, 6)), plate(41, (6, 8))
    # Other 15 standards differ by exactly 5%. One well increases the exact mean
    # just enough to require the operator, while its nearest JSON float is 5.0.
    a["A2"], b["A2"] = 1.443, 1.5170000000000001
    bench.state.plates, bench.state.choice = [a, b], "B"
    await workflow.standard_curve_flow.fn()
    result, = bench.records("RESULT ")
    assert (result["read_difference_pct"], result["used"]) == (5.0, "B")
    analyze.ask_operator.assert_awaited_once()


async def test_undefined_agreement_records_null_and_both_reads(bench):
    a, b = plate(39, (4, 6)), plate(41, (6, 8))
    a["A2"] = b["A2"] = 0
    bench.state.plates = [a, b]
    with pytest.raises(ValueError, match="read_difference_pct is null"):
        await workflow.standard_curve_flow.fn()
    assert bench.records("CURVE_AGREEMENT ") == [{"plate": "fixture-L3", "read_difference_pct": None}]
    assert bench.trace[-1] == "retract"
    assert [r["readings"] for r in bench.records("CURVE_READ ")] == [a, b]
    assert not bench.records("RESULT ")
    analyze.ask_operator.assert_not_awaited()


async def test_unconfirmed_unload_leaves_carrier_extended(bench):
    bench.state.plates = [plate(39, (4, 6)), plate(41, (6, 8))]
    unload.operator_confirm.side_effect = TimeoutError("handoff incomplete")
    with pytest.raises(TimeoutError, match="handoff incomplete"):
        await workflow.standard_curve_flow.fn()
    assert bench.trace[-1] == "extend"
    assert bench.trace.count("retract") == 1
    assert not bench.records("RESULT ")


def test_package_entrypoints_run_same_workflow(bench, monkeypatch):
    from pathlib import Path
    import tomllib

    from w04_standard_curve import __main__

    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    assert project["project"]["scripts"]["workflow"] == "w04_standard_curve.__main__:main"
    deployed = project["tool"]["unitelabs"]["workflow"]
    assert (deployed["display_name"], deployed["entrypoint"]) == ("Level 3", "workflow.py:standard_curve_flow")
    assert __main__.standard_curve_flow is workflow.standard_curve_flow
    monkeypatch.setattr(__main__, "standard_curve_flow", workflow.standard_curve_flow.fn)
    bench.state.plates = [plate(39, (4, 6)), plate(41, (6, 8))]
    __main__.main()
    assert bench.records("RESULT ")[0]["used"] == "mean"
