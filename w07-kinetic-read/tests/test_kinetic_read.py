"""Run the workflow body with its real phase bodies and deterministic instrument observations."""

import asyncio
import json
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from shared.library.science import WELLS
from shared.steps import bioshake, hettich, reader, robot, stx, vspin
from shared.utils import evidence
from w07_kinetic_read import cell, phase_01_setup, phase_02_mix, workflow

ORIGIN = datetime(2026, 12, 1, tzinfo=UTC)


class VirtualLab:
    def __init__(self):
        self.t = 0.0
        self.plates = {"P1": "IN_1", "CW": "IN_2"}
        self.carrier_extended = False
        self.door = None
        self.clamped = False
        self.read_times = []
        self.read_delays = [0, 0, 9, 3, 7]
        self.transfer_delay = 0
        self.fail_target = None
        self.shaking = asyncio.Event()
        self.warming = asyncio.Event()
        self.commands = []
        self.quick = []
        self.settle = None
        self.log = Mock()

    def now(self):
        return ORIGIN + timedelta(seconds=self.t)

    def at(self):
        return self.now().isoformat()

    async def wait_until(self, target):
        self.t = max(self.t, (target - ORIGIN).total_seconds())

    async def carry(self, device, stations, profile, grip_speed, run_id, seq):
        if stations[1] == self.fail_target:
            message = "synthetic transport loss"
            raise TimeoutError(message)
        if "READER" in stations:
            assert self.carrier_extended
        if "BIOSHAKE" in stations:
            assert not self.clamped
        if "HETTICH" in stations:
            assert self.door in (1, 2)
        source, destination = [f"HETTICH_POSITION_{self.door}" if s == "HETTICH" else s for s in stations]
        self.internal(source, destination)
        return self.at()

    async def carrier(self, extended):
        assert self.carrier_extended != extended
        self.carrier_extended = extended

    async def open(self, device, position):
        assert self.door is None
        self.door = position

    async def close(self, device):
        assert self.door in (1, 2)
        self.door = None

    async def clamp(self, secured):
        assert self.clamped != secured
        assert self.plates["P1"] == "BIOSHAKE"
        self.clamped = secured

    async def mix(self, device, speed, duration, acceleration):
        assert self.clamped and (speed, duration) == (600, 60)
        start = self.at()
        self.shaking.set()
        await asyncio.wait_for(self.warming.wait(), timeout=2)
        end = datetime.fromisoformat(start) + timedelta(seconds=duration)
        await self.wait_until(end)
        return {"started_at": start, "ended_at": end.isoformat(), "speed_rpm": speed}

    async def prewarm(self, device, target, minimum, timeout):
        assert (target, minimum) == (37, 36.5)
        start = self.now()
        self.warming.set()
        await asyncio.wait_for(self.shaking.wait(), timeout=2)
        samples = [
            {"at": (start + timedelta(seconds=s)).isoformat(), "celsius": c}
            for s, c in ((0, 4), (30, 30), (60, 35), (86, 36.5))
        ]
        await self.wait_until(datetime.fromisoformat(samples[-1]["at"]))
        return {"started_at": start.isoformat(), "reached_at": samples[-1]["at"], "temperatures": samples}

    async def hettich_spin(self, device, *, position_1, position_2, balanced, runtime_s, **settings):
        assert self.door is None and balanced
        assert self.plates[position_1] == "HETTICH_POSITION_1" and self.plates[position_2] == "HETTICH_POSITION_2"
        start = self.at()
        self.t += 180
        self.settle = settings | {"runtime": runtime_s, "radius": 104}
        return {"started_at": start, "ended_at": self.at(), "settings": self.settle.copy()}

    def internal(self, source, destination):
        (plate,) = [plate for plate, loc in self.plates.items() if loc == source]
        assert destination not in self.plates.values()
        self.plates[plate] = destination
        self.t += 2

    async def vload(self, device, number):
        self.internal("VSPIN_LOADER", f"VSPIN_BUCKET_{number}")

    async def vunload(self, device, number):
        self.internal(f"VSPIN_BUCKET_{number}", "VSPIN_LOADER")

    async def vspin(self, device, *, bucket_1, bucket_2, balanced, speed_rpm, duration_s, acceleration, deceleration):
        assert balanced and self.plates == {bucket_1: "VSPIN_BUCKET_1", bucket_2: "VSPIN_BUCKET_2"}
        assert (speed_rpm, duration_s) == (1000, 20)
        start = self.at()
        self.t += 39 + self.transfer_delay
        self.quick.append(start)
        return {"started_at": start, "ended_at": self.at(), "duration_s": duration_s, "speed_rpm": speed_rpm}

    async def sync(self, service, op, slot, logger):
        assert slot == (1, 1)
        self.commands.append(("sync", op))

    async def load(self, cassette, level):
        assert (cassette, level) == (1, 1) and self.commands[-1] == ("sync", "load")
        self.commands.append(("command", "load"))
        self.internal("STX_TRANSFER", "STX_C1_L1")

    async def unload(self, cassette, level):
        assert (cassette, level) == (1, 1) and self.commands[-1] == ("sync", "unload")
        self.commands.append(("command", "unload"))
        self.internal("STX_C1_L1", "STX_TRANSFER")

    async def measure(self, device, wells):
        assert self.plates["P1"] == "READER" and not self.carrier_extended
        assert set(wells) == set(WELLS)
        self.t += self.read_delays[len(self.read_times)]
        self.read_times.append(self.t)
        minutes = (self.t - self.read_times[0]) / 60
        at = self.at()
        self.t += 2
        return {"at": at, "readings": {well: 0.01 + (i + 1) * 0.001 * minutes for i, well in enumerate(WELLS)}}

    def events(self):
        return [
            json.loads(c.args[0].removeprefix("NIGHTSHIFT_EVENT "))
            for c in self.log.info.call_args_list
            if c.args and c.args[0].startswith("NIGHTSHIFT_EVENT ")
        ]

    def results(self):
        return [json.loads(c.args[0][7:]) for c in self.log.info.call_args_list if c.args[0].startswith("RESULT ")]


@pytest.fixture
def lab(monkeypatch):
    sim = VirtualLab()
    monkeypatch.setenv("DEVICE_SET", "sim-8")
    monkeypatch.setattr(
        phase_01_setup, "ask_operator", AsyncMock(return_value=phase_01_setup.SamplePlate(barcode="LOCAL"))
    )
    monkeypatch.setattr(cell, "now", sim.now)
    monkeypatch.setattr(cell, "wait_until", sim.wait_until)
    monkeypatch.setattr(workflow, "get_logger", lambda: sim.log)
    monkeypatch.setattr(evidence, "get_logger", lambda: sim.log)

    async def admitted_mix(device, directory):
        (Path(directory) / "admitted").touch()
        return await sim.mix(device, 600, 60, 5)

    for module, name, method in (
        (robot, "home_robot", robot.home_robot.fn),
        (robot, "transfer_plate", robot.transfer_plate.fn),
        (hettich, "open_position", sim.open),
        (hettich, "close_door", sim.close),
        (hettich, "prewarm", sim.prewarm),
        (hettich, "spin_plates", sim.hettich_spin),
        (vspin, "load_bucket", sim.vload),
        (vspin, "unload_bucket", sim.vunload),
        (vspin, "spin_plates", sim.vspin),
        (vspin, "initialize_loader", AsyncMock()),
        (vspin, "home_rotor", AsyncMock()),
        (stx, "initialize_incubator", AsyncMock()),
        (stx, "set_co2", AsyncMock()),
        (reader, "extend_carrier", lambda device: sim.carrier(True)),
        (reader, "retract_carrier", lambda device: sim.carrier(False)),
        (reader, "read_absorbance_timed", sim.measure),
        (bioshake, "secure_clamp", lambda device: sim.clamp(True)),
        (bioshake, "release_clamp", lambda device: sim.clamp(False)),
        (phase_02_mix, "shake_with_admission", admitted_mix),
    ):
        monkeypatch.setattr(module, name, method)

    @asynccontextmanager
    async def connect(device, action):
        yield SimpleNamespace(plate_storage_controller=sim)

    monkeypatch.setattr(robot._helpers, "home", AsyncMock())
    monkeypatch.setattr(robot._helpers, "carry", sim.carry)
    monkeypatch.setattr(stx._helpers, "_connect", connect)
    monkeypatch.setattr(stx._helpers, "sync_for", sim.sync)
    for name in ("load_slot", "unload_slot"):
        monkeypatch.setattr(stx, name, getattr(stx, name).fn)
    return sim


@pytest.fixture
def run(lab, monkeypatch, tmp_path):
    # Keep SDK workflow/phase context and checkpoints. Only the Prefect network boundary is omitted.
    monkeypatch.chdir(tmp_path)
    for name in ("phase_setup", "phase_mix", "phase_prewarm", "phase_settle", "phase_read", "phase_return"):
        flow = getattr(workflow, name)
        assert flow.name.startswith("Phase: ")
        monkeypatch.setattr(workflow, name, flow.fn)
    return workflow.kinetic_read_flow.fn


async def test_all_five_reads(run, lab):
    await run()
    (result,) = lab.results()
    assert result.keys() == {
        "protocol",
        "plate",
        "prewarm",
        "mix",
        "settle_spin",
        "reads",
        "rates",
        "mean_rate",
        "history",
    }
    assert (result["protocol"], result["plate"]) == ("L6", "LOCAL")
    mix, warm = result["mix"], result["prewarm"]
    assert mix["started_at"] < warm["reached_at"] and warm["started_at"] < mix["ended_at"]
    assert [s["celsius"] for s in warm["temperatures"]] == [4, 30, 35, 36.5]
    assert result["settle_spin"]["started_at"] >= warm["reached_at"]
    assert result["settle_spin"]["settings"] == {
        "rcf": 300,
        "target_speed": 1600,
        "runtime_s": 60,
        "ramp": 9,
        "brake": 9,
        "brake_cutoff_speed": 50,
        "time_at_speed": True,
    }
    assert lab.settle["rcf_mode"] is True
    assert [r["read"] for r in result["reads"]] == list(range(1, 6))
    assert [r["at"] for r in result["reads"]] == [(ORIGIN + timedelta(seconds=t)).isoformat() for t in lab.read_times]
    assert [t - lab.read_times[0] for t in lab.read_times] == [0, 300, 609, 894, 1204]
    assert [r["quick_spin"]["started_at"] for r in result["reads"][1:]] == lab.quick
    assert all(r["quick_spin"]["ended_at"] <= r["at"] for r in result["reads"][1:])
    assert result["rates"] == pytest.approx({well: (i + 1) * 0.001 for i, well in enumerate(WELLS)})
    assert result["mean_rate"] == pytest.approx(0.0485)
    assert lab.plates == {"P1": "OUT_1", "CW": "OUT_2"}
    assert not lab.clamped and not lab.carrier_extended and lab.door is None
    assert lab.commands == [("sync", "load"), ("command", "load"), ("sync", "unload"), ("command", "unload")] * 4
    events = lab.events()
    completed = [e for e in events if e["kind"] == "workcell.transfer.completed"]
    assert result["history"] == [
        {"plate": e["plate_id"], "from": e["payload"]["from"], "to": e["payload"]["to"], "at": e["timestamp"]}
        for e in completed
    ]
    paths = {plate: [row["to"] for row in result["history"] if row["plate"] == plate] for plate in ("P1", "CW")}
    assert paths["CW"] == ["HETTICH_POSITION_2", "VSPIN_LOADER", "VSPIN_BUCKET_2", "VSPIN_LOADER", "OUT_2"]
    cycle = ["STX_TRANSFER", "STX_C1_L1", "STX_TRANSFER", "VSPIN_LOADER", "VSPIN_BUCKET_1", "VSPIN_LOADER", "READER"]
    assert paths["P1"] == ["BIOSHAKE", "HETTICH_POSITION_1", "READER"] + cycle * 4 + ["OUT_1"]
    assert sum(e["kind"] == "measurement.observed" for e in events) == 5
    assert [e["payload"]["celsius"] for e in events if e["kind"] == "temperature.observed"] == [4, 30, 35, 36.5]


@pytest.mark.parametrize("delay_before_read", [True, False])
async def test_missed_window_returns_both_plates_and_omits_result(run, lab, delay_before_read):
    if delay_before_read:
        lab.transfer_delay = 200
    else:
        lab.read_delays[1] = 31
    with pytest.raises(RuntimeError, match="Read 2 missed"):
        await run()
    (missed,) = [e for e in lab.events() if e["kind"] == "timing.missed"]
    assert missed["payload"]["read_started"] is (not delay_before_read)
    assert len(lab.read_times) == (1 if delay_before_read else 2)
    assert lab.plates == {"P1": "OUT_1", "CW": "OUT_2"}
    assert not lab.carrier_extended and lab.results() == []


async def test_uncertain_transfer_stops_without_a_completion(run, lab):
    lab.fail_target = "VSPIN_LOADER"
    with pytest.raises(TimeoutError, match="synthetic"):
        await run()
    events = lab.events()
    (lost,) = [e for e in events if e["kind"] == "workcell.transfer.uncertain"]
    assert not any(
        e.get("action_id") == lost["action_id"] and e["kind"] == "workcell.transfer.completed" for e in events
    )
    assert lab.results() == [] and not lab.read_times


async def test_exact_tolerance_boundary_is_accepted(run, lab):
    lab.read_delays = [0, 30, 0, 0, 0]
    await run()
    assert lab.results()[0]["rates"]["H12"] == pytest.approx(0.096)
    assert lab.read_times[1] - lab.read_times[0] == 330


async def test_lost_prewarm_does_not_start_a_spin(run, lab, monkeypatch):
    async def incomplete(*args):
        observed = await lab.prewarm(*args)
        observed["temperatures"] = observed["temperatures"][:-1]
        return observed

    monkeypatch.setattr(hettich, "prewarm", incomplete)
    with pytest.raises(ValueError, match="qualifying temperature"):
        await run()
    assert not lab.clamped and lab.settle is None and not lab.read_times


async def test_nonlinear_well_uses_all_five_observations(run, lab, monkeypatch):
    readings = [1.0, 3.0, 2.0, 1.0, 1.0]

    async def measure(*args):
        result = await lab.measure(*args)
        result["readings"]["A1"] = readings[len(lab.read_times) - 1]
        return result

    monkeypatch.setattr(reader, "read_absorbance_timed", measure)
    await run()
    minutes = [(t - lab.read_times[0]) / 60 for t in lab.read_times]
    center = sum(minutes) / 5
    mean = sum(readings) / 5
    expected = sum((x - center) * (y - mean) for x, y in zip(minutes, readings, strict=True)) / sum(
        (x - center) ** 2 for x in minutes
    )
    assert expected < 0
    assert lab.results()[0]["rates"]["A1"] == pytest.approx(expected)


async def test_stable_dispatch_latency_starts_each_command_on_target(run, lab):
    lab.read_delays = [4] * 5
    await run()
    assert [t - lab.read_times[0] for t in lab.read_times] == [0, 300, 600, 900, 1200]


async def test_late_phase_parks_from_incubator_without_quick_spin(run, lab, monkeypatch):
    async def delayed(target):
        await lab.wait_until(target + timedelta(seconds=250))

    monkeypatch.setattr(cell, "wait_until", delayed)
    with pytest.raises(RuntimeError, match="Read 2 missed"):
        await run()
    assert not lab.quick and lab.plates == {"P1": "OUT_1", "CW": "OUT_2"}
    assert not lab.carrier_extended and not lab.results()


async def test_real_stx_sync_corrects_tokens_without_creating_sample_history(run, lab, monkeypatch):
    from shared.utils.stx_sim import sync_for

    class Storage:
        def __init__(self):
            self.slots = {(1, 1), (1, 2), (3, 5)}
            self.station = False
            self.handler = False

        async def check_plate_present(self, cassette, level):
            return (cassette, level) in self.slots

        async def get_transfer_occupied(self):
            return self.station

        async def unload(self, cassette, level):
            assert not self.station and (cassette, level) in self.slots
            self.slots.remove((cassette, level))
            self.station = True

        async def load(self, cassette, level):
            assert self.station and (cassette, level) not in self.slots
            self.slots.add((cassette, level))
            self.station = False

        async def pick_from_transfer(self):
            assert self.station and not self.handler
            self.station = False
            self.handler = True

        async def place(self, cassette, level):
            assert self.handler and (cassette, level) not in self.slots
            self.slots.add((cassette, level))
            self.handler = False

    tokens = Storage()
    corrections = []

    async def synchronize(service, op, slot, logger):
        corrections.append(await sync_for(SimpleNamespace(plate_storage_controller=tokens), op, slot, logger))
        lab.commands.append(("sync", op))

    original_load, original_unload = lab.load, lab.unload

    async def checked_load(cassette, level):
        await tokens.load(cassette, level)
        await original_load(cassette, level)

    async def checked_unload(cassette, level):
        await tokens.unload(cassette, level)
        await original_unload(cassette, level)

    monkeypatch.setattr(stx._helpers, "sync_for", synchronize)
    monkeypatch.setattr(lab, "load", checked_load)
    monkeypatch.setattr(lab, "unload", checked_unload)
    await run()
    assert len(corrections) == 8 and any(corrections)
    slots = [m for m in lab.results()[0]["history"] if "STX_C1_L1" in (m["from"], m["to"])]
    assert len(slots) == 8 and all(m["plate"] == "P1" for m in slots)


async def test_real_prewarm_step_observes_and_releases_stream(run, lab, monkeypatch):
    from shared.steps.hettich import _helpers, _steps

    closed = []

    async def samples():
        for value in (4.0, 25.0, 36.49, 36.5):
            lab.t += 1
            yield value

    @asynccontextmanager
    async def stream():
        try:
            yield samples()
        finally:
            closed.append(True)

    async def update(target):
        assert target == 37.0
        lab.warming.set()
        await asyncio.wait_for(lab.shaking.wait(), timeout=2)

    @asynccontextmanager
    async def connect(device, action):
        yield SimpleNamespace(
            temperature_controller=SimpleNamespace(update=update, subscribe_current=AsyncMock(return_value=stream()))
        )

    monkeypatch.setattr(_helpers, "_connect", connect)
    monkeypatch.setattr(_helpers, "datetime", SimpleNamespace(now=lambda tz: lab.now()))
    monkeypatch.setattr(hettich, "prewarm", _steps.prewarm.fn)
    await run()
    actual = lab.results()[0]["prewarm"]
    assert closed == [True]
    assert [s["celsius"] for s in actual["temperatures"]] == [4.0, 25.0, 36.49, 36.5]
    assert actual["reached_at"] == actual["temperatures"][-1]["at"]
    assert [e["timestamp"] for e in lab.events() if e["kind"] == "temperature.observed"] == [
        s["at"] for s in actual["temperatures"]
    ]
