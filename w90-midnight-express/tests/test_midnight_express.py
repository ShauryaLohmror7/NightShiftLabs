"""Exercise the actual SDK workflow, phases and step bodies against inert local boundaries."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from shared.steps import bioshake, reader, robot
from shared.steps.bioshake import _helpers as shake_hw
from shared.steps.reader import _helpers as read_hw
from shared.steps.robot import _helpers as robot_hw
from w90_midnight_express import cell, phase_01_setup, phase_02_mix, phase_03_read, phase_04_sort, workflow
from w90_midnight_express.qc import decide_qc


@pytest.mark.parametrize(("readings", "classification", "destination"), [
    ({"A2": 0.005, "H11": 0.005}, "ACCEPTED", "OUT_1"),
    ({"A2": 0.003, "H11": 0.006}, "REVIEW_REQUIRED", "OUT_2"),
    ({"A2": 0.005001, "H11": 0.0}, "REVIEW_REQUIRED", "OUT_2"),
])
def test_inclusive_per_well_qc(readings, classification, destination):
    decision = decide_qc(readings)
    assert decision["status"] == "classified"
    assert (decision["classification"], decision["final_station"]) == (classification, destination)
    assert decision["mean_od"] == pytest.approx(sum(readings.values()) / 2)


@pytest.mark.parametrize("data", [None, {}, {"A2": 0.004}, {"A2": True, "H11": 0.0},
                                  {"A2": 0.0, "H11": float("nan")}, {"A2": "0.001", "H11": 0.0},
                                  {"A2": 10**400, "H11": 0.0}, {"A2": 0.0, "H11": float("inf")},
                                  {"A2": 0.0, "H11": 0.0, "B2": 0.0}])
def test_invalid_qc_withholds_destination(data):
    decision = decide_qc(data)
    assert decision["status"] == "attention_required"
    assert all(decision[k] is None for k in ("readings", "mean_od", "classification", "final_station"))


@pytest.fixture
def bench(monkeypatch):
    sim = SimpleNamespace(operations=[], receipts=[], events=[], result=None, readings={"A2": 0.004, "H11": 0.005},
                          failed_route=None, read_error=None, mix_error=None)
    def observed(kind, **fields):
        sim.events.append((kind, fields))
    for module in (cell, phase_01_setup, phase_02_mix, phase_03_read, phase_04_sort):
        monkeypatch.setattr(module, "emit_event", observed)
    for name in ("phase_setup", "phase_mix", "phase_read", "phase_sort", "phase_attention"):
        monkeypatch.setattr(workflow, name, getattr(workflow, name).fn)
    for module, names in ((robot, ["home_robot", "transfer_plate"]),
                          (bioshake, ["secure_clamp", "shake_plate", "release_clamp"]),
                          (reader, ["extend_carrier", "retract_carrier", "read_absorbance"])):
        for name in names:
            monkeypatch.setattr(module, name, getattr(module, name).fn)
    def stub(name, value=None):
        async def call(device, *args, **kwargs):
            assert device.endswith(" - Sim 3")
            sim.operations.append((name, args, kwargs))
            return value
        return call
    monkeypatch.setattr(phase_01_setup, "current_device_set", lambda: "sim-3")
    sim.setup = AsyncMock(return_value=phase_01_setup.SetupForm(barcode="REF-17", initial_setup_confirmed=True))
    monkeypatch.setattr(phase_01_setup, "ask_operator", sim.setup)
    sim.attention = AsyncMock()
    monkeypatch.setattr(phase_04_sort, "operator_confirm", sim.attention)
    monkeypatch.setattr(robot_hw, "home", stub("home"))
    async def carry(device, route, profile, grip_speed, run_id, sequence):
        assert device.endswith(" - Sim 3")
        sim.operations.append(("transfer", tuple(route), {}))
        if tuple(route) == sim.failed_route:
            raise OSError("Uncertain transfer")
        moment = (datetime(2026, 12, 1, tzinfo=UTC) + timedelta(seconds=sequence)).isoformat()
        sim.receipts.append({"plate": "P1", "from": route[0], "to": route[1], "at": moment})
        return moment
    monkeypatch.setattr(robot_hw, "carry", carry)
    monkeypatch.setattr(shake_hw, "secure", stub("secure"))
    monkeypatch.setattr(shake_hw, "release", stub("release"))
    async def shake(device, speed, duration, accel):
        await stub("shake")(device, speed, duration, accel)
        if sim.mix_error:
            raise sim.mix_error
        return {"speed_rpm": speed, "started_at": "2026-12-01T10:00:00Z", "ended_at": "2026-12-01T10:00:03Z"}
    monkeypatch.setattr(shake_hw, "shake", shake)
    monkeypatch.setattr(read_hw, "extend", stub("extend"))
    monkeypatch.setattr(read_hw, "retract", stub("retract"))
    async def measure(device, wells):
        await stub("measure")(device, wells)
        if sim.read_error:
            raise sim.read_error
        return {"at": "2026-12-01T10:00:10Z", "readings": sim.readings}
    monkeypatch.setattr(read_hw, "measure", measure)
    sim.log = MagicMock()
    monkeypatch.setattr(workflow, "get_logger", lambda: sim.log)
    return sim


@pytest.mark.asyncio
@pytest.mark.parametrize(("wells", "verdict", "output"), [
    ({"H11": 0.005, "A2": 0.004}, "ACCEPTED", "OUT_1"),
    ({"H11": 0.006, "A2": 0.003}, "REVIEW_REQUIRED", "OUT_2"),
])
async def test_authored_workflow_uses_observations_and_only_one_routine_form(bench, wells, verdict, output):
    bench.readings = wells
    await workflow.midnight_express_flow.fn()
    bench.setup.assert_awaited_once()
    bench.attention.assert_not_awaited()
    assert [op for op, _, _ in bench.operations] == [
        "home", "transfer", "secure", "shake", "release", "extend", "transfer", "retract",
        "measure", "extend", "transfer", "retract",
    ]
    assert bench.operations[3][1] == (500, 3, 1)
    assert bench.operations[8][1] == (["A2", "H11"],)
    result = json.loads(bench.log.info.call_args.args[0].removeprefix("RESULT "))
    assert set(result) == {"protocol", "plate", "readings", "mean_od", "classification", "final_station", "history", "elapsed_seconds"}
    assert result["protocol"] == "Midnight Express" and result["plate"] == "REF-17"
    assert (result["classification"], result["final_station"]) == (verdict, output)
    assert result["readings"] == wells and result["mean_od"] == pytest.approx(sum(wells.values()) / 2)
    assert result["history"] == bench.receipts
    assert [m["to"] for m in result["history"]] == ["BIOSHAKE", "READER", output]
    assert result["elapsed_seconds"] >= 0
    confirmed = [ev for kind, ev in bench.events if kind == "workcell.transfer.completed"]
    assert [ev["payload"]["receipt"] for ev in confirmed] == result["history"]
    final = bench.events[-1][1]["payload"]["resources"]
    assert (final["reader.carrier"], final["bioshake.clamp"], final["bioshake.idle"], final["robot.pose"]) == (
        "retracted", "released", True, "SAFE_" + output)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["missing-H11", "nonfinite", "reader-error"])
async def test_read_fault_leaves_plate_in_retracted_reader_and_requires_attention(bench, failure):
    if failure == "reader-error":
        bench.read_error = OSError("Offline test failed read")
    else:
        bench.readings = {"A2": 0.004} if failure == "missing-H11" else {"A2": 0.0, "H11": float("nan")}
    with pytest.raises(ValueError, match="Sorting withheld"):
        await workflow.midnight_express_flow.fn()
    bench.attention.assert_awaited_once()
    assert [r["to"] for r in bench.receipts] == ["BIOSHAKE", "READER"]
    assert [op for op, _, _ in bench.operations][-2:] == ["retract", "measure"]
    assert bench.events[-1][0] == "midnight.qc.withheld"
    assert bench.events[-1][1]["payload"]["final_station"] is None
    assert all(not call.args[0].startswith("RESULT ") for call in bench.log.info.call_args_list)


@pytest.mark.asyncio
async def test_uncertain_transfer_reconciles_without_automatic_movement_or_cleanup(bench):
    bench.failed_route = ("BIOSHAKE", "READER")
    with pytest.raises(OSError):
        await workflow.midnight_express_flow.fn()
    assert bench.operations[-1][0] == "transfer"
    assert len(bench.receipts) == 1
    assert bench.events[-1][0] == "workcell.transfer.uncertain"
    bench.attention.assert_awaited_once()


@pytest.mark.asyncio
async def test_failed_shake_releases_clamp_before_requesting_attention(bench):
    bench.mix_error = TimeoutError()
    with pytest.raises(TimeoutError):
        await workflow.midnight_express_flow.fn()
    assert bench.operations[-1][0] == "release"
    assert len(bench.receipts) == 1
    bench.attention.assert_awaited_once()


@pytest.mark.asyncio
async def test_declined_setup_and_invalid_forms_never_authorize_movement(bench):
    bench.setup.return_value = phase_01_setup.SetupForm(barcode="REF-17", initial_setup_confirmed=False)
    with pytest.raises(ValueError, match="not confirmed"):
        await workflow.midnight_express_flow.fn()
    assert bench.operations == [] and bench.events == []
    bench.attention.assert_not_awaited()
    for inputs in [{"barcode": "  ", "initial_setup_confirmed": True}, {"barcode": "REF-17", "initial_setup_confirmed": "yes"}]:
        with pytest.raises(ValidationError):
            phase_01_setup.SetupForm(**inputs)
