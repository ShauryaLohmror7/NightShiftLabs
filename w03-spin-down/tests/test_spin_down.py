"""Run the workflow, phase and step bodies offline against the installed SDK and local services."""

import json
import logging
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from shared import devices
from shared.library.science import WELLS
from shared.steps import bioshake, hettich, reader
from unitelabs.sdk.automate.audit import Audit
from unitelabs.sdk.core.error import ExecutionError, OutcomeUnknownError, parse_error

from w03_spin_down import phase_01_mix as mix
from w03_spin_down import phase_02_balance as balance
from w03_spin_down import phase_03_spin as spin
from w03_spin_down import phase_04_read as read
from w03_spin_down import phase_05_safe_stop as stop
from w03_spin_down import workflow


def defined_fault(name):
    return parse_error(
        {
            "category": "DefinedExecutionError",
            "details": {"errorIdentifier": name},
            "message": "Centrifuge refused the command",
        }
    )


@pytest.fixture
def bench(monkeypatch, tmp_path, caplog):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    monkeypatch.setattr(Audit, "flush", AsyncMock())
    monkeypatch.setattr(Audit, "flush_workspace", AsyncMock())
    caplog.set_level(logging.INFO)
    trace = []
    opens = []
    masses = []
    faults = []
    prompts = []
    returned_od = {well: index / 1000 for index, well in enumerate(WELLS)}

    def command(name, value=None):
        def execute(**kwargs):
            trace.append(name)
            return value(**kwargs) if callable(value) else value

        return AsyncMock(side_effect=execute)

    def start():
        if faults:
            raise faults.pop(0)

    shaker = SimpleNamespace(
        clamp_controller=SimpleNamespace(secure=command("secure"), release=command("release")),
        shaker_controller=SimpleNamespace(start_for_time=command("shake")),
    )
    rotor = SimpleNamespace(
        rotor_movement_controller=SimpleNamespace(
            move_to=command("position", lambda position, fast: opens.append(position))
        ),
        door_controller=SimpleNamespace(open=command("open"), close=command("close")),
        centrifuge_controller=SimpleNamespace(
            get_config=command("config", {"Radius": 104}), update=command("update"), start=command("start", start)
        ),
        error_controller=SimpleNamespace(acknowledge_max_cycles=command("ack")),
    )
    plate_reader = SimpleNamespace(
        carrier_controller=SimpleNamespace(extend=command("extend"), retract=command("retract")),
        measurement_controller=SimpleNamespace(
            read_absorbance=command(
                "read",
                {
                    "Wavelength": 492,
                    "Bandwidth": 10,
                    "WellIds": list(reversed(WELLS)),
                    "Absorbances": [returned_od[w] for w in reversed(WELLS)],
                },
            )
        ),
    )
    services = {"shaker": shaker, "rotor": rotor, "reader": plate_reader}
    catalog = [("BioShake 3000-T elm", "shaker"), ("SBS 300 Robotic", "rotor"), ("Infinite 200 Pro", "reader")]
    suffix = devices.DEVICE_SETS[devices.current_device_set()]
    monkeypatch.setitem(devices._cache, "devices", [(f"{model} - {suffix}", [key]) for model, key in catalog])
    client = MagicMock()
    client.__aenter__.return_value = client
    client.get_service = AsyncMock(side_effect=services.__getitem__)
    for module in (bioshake, hettich, reader):
        monkeypatch.setattr(module._helpers, "Client", lambda: client)

    # Keep SDK workflow contexts, step checkpoints, primitive validation and actual step code.
    # Bypass Prefect's networked flow/task submission and substitute operator answers.
    for module, names in [
        (workflow, ["phase_mix", "phase_balance", "phase_spin", "phase_read", "phase_safe_stop"]),
        (mix, ["secure_clamp", "shake_plate", "release_clamp"]),
        (spin, ["open_position", "close_door", "spin_plates", "acknowledge_max_cycles"]),
        (read, ["extend_carrier", "retract_carrier", "read_absorbance"]),
    ]:
        for name in names:
            monkeypatch.setattr(module, name, getattr(module, name).fn)

    async def confirm(message):
        prompts.append(message)
        trace.append("confirm")

    async def weigh(message, form, *, description):
        assert description == message
        prompts.append(message)
        trace.append("weigh")
        sample, cw = masses.pop(0)
        data = {"sample_plate_g": sample, "counterweight_g": cw}
        if form is balance.FirstWeighing:
            data["barcode"] = "sample-17"
        return form(**data)

    for module in (mix, spin, read, stop):
        monkeypatch.setattr(module, "operator_confirm", confirm)
    monkeypatch.setattr(balance, "ask_operator", weigh)
    return SimpleNamespace(
        trace=trace,
        positions=opens,
        masses=masses,
        faults=faults,
        prompts=prompts,
        shaker=shaker,
        rotor=rotor,
        reader=plate_reader,
        od=returned_od,
    )


def results(caplog):
    return [json.loads(r.getMessage()[7:]) for r in caplog.records if r.getMessage().startswith("RESULT ")]


def spin_receipts(caplog):
    events = (
        json.loads(m.removeprefix("NIGHTSHIFT_EVENT ")) for m in caplog.messages if m.startswith("NIGHTSHIFT_EVENT ")
    )
    return [event for event in events if event["kind"] == "hettich.spin.completed"]


@pytest.mark.parametrize(
    "cycle_error",
    [
        None,
        defined_fault("MaxCyclesPassedError"),
        parse_error(
            {
                "errorIdentifier": "example.org/test/Rotor/v1/DefinedExecutionError/MaxCyclesPassedError",
                "message": "Rotor service due",
            }
        ),
    ],
)
async def test_exact_balance_boundary_and_optional_single_recovery(bench, caplog, cycle_error):
    # The second pair differs by exactly 2.0 g in decimal but over 2.0 with binary subtraction.
    bench.masses.extend([(19.5, 16), (16.1, 14.1)])
    if cycle_error is not None:
        assert isinstance(cycle_error, ExecutionError)
        bench.faults.append(cycle_error)
    await workflow.spin_down_flow.fn()
    (result,) = results(caplog)
    assert result == {
        "protocol": "L2",
        "plate": "sample-17",
        "weighings": [
            {"sample_plate_g": 19.5, "counterweight_g": 16},
            {"sample_plate_g": 16.1, "counterweight_g": 14.1},
        ],
        "spin": {
            "rcf": 1000,
            "runtime_s": 120,
            "ramp": 9,
            "brake": 9,
            "time_at_speed": True,
            "brake_cutoff_speed": 50,
            "max_cycles_acknowledged": cycle_error is not None,
        },
        "wavelength_nm": 492,
        "readings": bench.od,
        "mean": pytest.approx(sum(bench.od.values()) / 96),
    }
    bench.shaker.shaker_controller.start_for_time.assert_awaited_once_with(speed=800, duration=120, acceleration=5)
    run = ["config", "update", "start"]
    if cycle_error is not None:
        run += ["ack", "config", "update", "start"]
        assert "Acknowledging once" in caplog.text
    handoff = ["position", "open", "confirm", "close"]
    assert bench.trace == (
        ["confirm", "secure", "shake", "release", "weigh", "weigh"]
        + handoff * 2
        + run
        + handoff * 2
        + ["extend", "confirm", "retract", "read", "extend", "confirm", "retract"]
    )
    assert bench.positions == [1, 2, 1, 2]
    for actual in bench.rotor.centrifuge_controller.update.await_args_list:
        assert actual.kwargs == dict(
            rcf_mode=True,
            target_rcf=1000,
            target_speed=2930,
            radius=104,
            runtime=120,
            ramp=9,
            brake=9,
            brake_cutoff_speed=50,
            time_at_speed=True,
        )
    (receipt,) = spin_receipts(caplog)
    assert receipt["action_id"] == "spin-down"
    assert receipt["device_id"] == f"SBS 300 Robotic - {devices.DEVICE_SETS[devices.current_device_set()]}"
    attempts = receipt["payload"]["attempts"]
    assert [a["settings"] for a in attempts] == [
        call.kwargs for call in bench.rotor.centrifuge_controller.update.await_args_list
    ]
    assert [a["outcome"] for a in attempts] == (["MaxCyclesPassedError"] if cycle_error else []) + ["standstill"]
    times = [datetime.fromisoformat(a[key]) for a in attempts for key in ("started_at", "ended_at")]
    assert all(t.utcoffset() == timedelta(0) for t in times) and times == sorted(times)
    assert receipt["timestamp"] == attempts[-1]["ended_at"]
    ack = receipt["payload"]["acknowledgement"]
    if cycle_error:
        assert ack["outcome"] == "returned"
        assert times[1] <= datetime.fromisoformat(ack["at"]) <= times[2]
    else:
        assert ack is None
    bench.reader.measurement_controller.read_absorbance.assert_awaited_once_with(
        wavelength=492,
        reference_wavelength=0,
        bandwidth=10,
        flashes=10,
        settle_time=0,
        plate_layout="96",
        wells=list(WELLS),
    )


async def test_third_refusal_leaves_both_at_balance_and_logs_stop_result(bench, caplog):
    masses = [(42.0, 39.0), (40.0, 42.01), (40.0, 37.999)]
    bench.masses.extend(masses)
    await workflow.spin_down_flow.fn()
    assert bench.trace == ["confirm", "secure", "shake", "release", "weigh", "weigh", "weigh"]
    assert results(caplog) == [
        {
            "protocol": "L2",
            "plate": "sample-17",
            "weighings": [{"sample_plate_g": p, "counterweight_g": c} for p, c in masses],
            "spin": None,
            "wavelength_nm": 492,
            "readings": {},
            "mean": None,
        }
    ]
    assert "three out-of-balance weighings" in caplog.text


@pytest.mark.parametrize(
    "faults,starts,acks",
    [
        ([OutcomeUnknownError("Start", reason="lost response")], 1, 0),
        (
            [
                parse_error(
                    {"definedExecutionError": {"errorIdentifier": "NoRotorError", "message": "MaxCyclesPassedError"}}
                )
            ],
            1,
            0,
        ),
        ([RuntimeError("MaxCyclesPassedError")], 1, 0),
        ([defined_fault("MaxCyclesPassedError"), defined_fault("MaxCyclesPassedError")], 2, 1),
    ],
)
async def test_failed_spin_keeps_door_closed_and_escalates_without_further_motion(bench, caplog, faults, starts, acks):
    bench.masses.append((42.0, 42.0))
    bench.faults.extend(faults)
    with pytest.raises(type(faults[-1])) as raised:
        await workflow.spin_down_flow.fn()
    assert raised.value is faults[-1]
    assert bench.trace.count("start") == starts
    assert bench.trace.count("ack") == acks
    assert bench.positions == [1, 2]
    assert [cmd for cmd in bench.trace if cmd in {"open", "close"}] == ["open", "close"] * 2
    assert bench.trace[-2:] == ["start", "confirm"]
    assert "verify standstill" in bench.prompts[-1] and "leave the run paused" in bench.prompts[-1]
    assert "read" not in bench.trace and not results(caplog) and not spin_receipts(caplog)


async def test_unknown_shaker_state_requires_reconciliation_before_release(bench, caplog):
    bench.shaker.shaker_controller.start_for_time.side_effect = OutcomeUnknownError("Start For Time")
    with pytest.raises(OutcomeUnknownError):
        await workflow.spin_down_flow.fn()
    assert bench.trace == ["confirm", "secure", "confirm"]
    assert "before releasing its clamp" in bench.prompts[-1]
    assert not results(caplog)


@pytest.mark.parametrize("mass", [False, 0, -1, float("inf"), float("nan")])
def test_invalid_mass_cannot_authorize_motion(mass):
    with pytest.raises(ValidationError):
        balance.Weighing(sample_plate_g=mass, counterweight_g=50.0)


async def test_failed_reader_leaves_retracted_carrier_for_operator_reconciliation(bench, caplog):
    bench.masses.append((42.0, 42.0))
    error = OutcomeUnknownError("Read Absorbance")
    bench.reader.measurement_controller.read_absorbance.side_effect = error
    with pytest.raises(OutcomeUnknownError) as raised:
        await workflow.spin_down_flow.fn()
    assert raised.value is error
    assert bench.trace[-4:] == ["extend", "confirm", "retract", "confirm"]
    assert bench.positions == [1, 2, 1, 2]
    assert "carrier area is clear" in bench.prompts[-1]
    assert not results(caplog)


def test_console_entrypoint_and_last_permitted_weighing(bench, caplog, monkeypatch):
    from w03_spin_down import __main__ as cli

    bench.masses.extend([(110.0, 104.0), (110.0, 107.0), (110.0, 108.0)])
    monkeypatch.setattr(cli, "spin_down_flow", workflow.spin_down_flow.fn)
    cli.main()
    (result,) = results(caplog)
    assert len(result["weighings"]) == 3 and result["spin"]["max_cycles_acknowledged"] is False
    assert bench.trace.count("start") == 1


async def test_failed_acknowledgement_never_restarts(bench, caplog):
    bench.masses.append((42.0, 42.0))
    bench.faults.append(defined_fault("MaxCyclesPassedError"))
    bench.rotor.error_controller.acknowledge_max_cycles.side_effect = OutcomeUnknownError("Acknowledge Max Cycles")
    with pytest.raises(OutcomeUnknownError):
        await workflow.spin_down_flow.fn()
    bench.rotor.error_controller.acknowledge_max_cycles.assert_awaited_once()
    assert bench.trace.count("start") == 1
    assert bench.positions == [1, 2]
    assert "verify standstill" in bench.prompts[-1]
    assert not spin_receipts(caplog)


async def test_cycle_identifier_from_configuration_is_not_a_start_refusal(bench, caplog):
    bench.masses.append((42.0, 42.0))
    error = defined_fault("MaxCyclesPassedError")
    rotor = bench.rotor.centrifuge_controller
    rotor.update.side_effect = error
    with pytest.raises(ExecutionError) as raised:
        await workflow.spin_down_flow.fn()
    assert raised.value is error
    rotor.start.assert_not_awaited()
    bench.rotor.error_controller.acknowledge_max_cycles.assert_not_awaited()
    assert not spin_receipts(caplog) and not results(caplog)
    assert not results(caplog)


async def test_receipt_tracks_each_dispatch_independently_of_phase_defaults(bench, caplog, monkeypatch):
    bench.masses.append((42.0, 42.0))
    bench.faults.append(defined_fault("MaxCyclesPassedError"))
    real_step = spin.spin_plates
    durations = iter([17, 29])

    async def fixture_settings(device, **settings):
        settings["runtime_s"] = next(durations)
        return await real_step(device, **settings)

    monkeypatch.setattr(spin, "spin_plates", fixture_settings)
    await workflow.spin_down_flow.fn()
    (receipt,) = spin_receipts(caplog)
    attempts = receipt["payload"]["attempts"]
    dispatched = [call.kwargs for call in bench.rotor.centrifuge_controller.update.await_args_list]
    assert [a["settings"] for a in attempts] == dispatched
    assert [settings["runtime"] for settings in dispatched] == [17, 29]
