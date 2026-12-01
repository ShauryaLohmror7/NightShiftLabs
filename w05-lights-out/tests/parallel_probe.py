"""Explicit subprocess probe for the serial and candidate workflow source trees."""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from unittest.mock import AsyncMock

import pytest
from shared.steps.bioshake import _helpers as shaker
from shared.steps.reader import _helpers as reader
from shared.steps.robot import _helpers as arm
from shared.steps.robot.routing import CLAIMS, EMPTY
from shared.steps.vspin import _helpers as vspin
from test_local_entrypoint import rig as rig  # production SDK bodies with local connector and operator endpoints
from unitelabs.sdk import Context
from w05_lights_out import phase_02_transfer, workcell, workflow

EVIDENCE = Path(os.environ["L4_EVIDENCE_ROOT"])
CANDIDATE = os.environ["L4_VARIANT"] == "candidate"
L6 = "level-6/edc1942e-5927-43ea-91b7-e298d7c5d64a.json"
L7 = "level-7/5f456f1c-a68b-4b1b-8200-8b6e7f185e9d.json"


def timings(file, through):
    trace = json.loads((EVIDENCE / file).read_bytes())
    assert trace["device_set"] == "sim-1"
    values = {}
    for e in trace["events"]:
        if e["sequence"] <= through and e["kind"] == "instrument.operation.completed":
            values.setdefault(e["payload"]["operation"], []).append(e["payload"]["duration_s"])
    return {op: median(samples) for op, samples in values.items()}


class Clock:
    def __init__(self):
        self.now = 0.0
        self.timers = []
        self.windows = []

    async def command(self, label, seconds):
        start = self.now
        timer = asyncio.get_running_loop().create_future()
        self.timers.append((start + seconds, timer))
        await timer
        self.windows.append((label, start, self.now))

    async def drive(self, coroutine):
        task = asyncio.create_task(coroutine)
        loop = asyncio.get_running_loop()
        while not task.done():
            await asyncio.sleep(0)
            # Advance simulated devices only after every runnable SDK coroutine has yielded.
            if not task.done() and not loop._ready:
                if not self.timers:
                    # SDK metadata and context persistence complete on a local IO thread.
                    await asyncio.sleep(0.001)
                    continue
                self.now = min(at for at, _ in self.timers)
                later = []
                for at, timer in self.timers:
                    if at == self.now:
                        if not timer.done():
                            timer.set_result(None)
                    else:
                        later.append((at, timer))
                self.timers = later
        return task.result()


@pytest.fixture
def graph(rig, monkeypatch):
    assert Path(workflow.__file__).resolve().is_relative_to(Path(os.environ["L4_CLOCK_REPORT"]).parent / "src")
    clock = Clock()
    # SDK snapshot disk latency is outside the simulated command clock.
    monkeypatch.setattr(Context, "save", AsyncMock())
    six, seven = timings(L6, 40), timings(L7, 425)

    class Instant(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 1, tzinfo=UTC) + timedelta(seconds=clock.now)

    for mod in (arm, reader, shaker, vspin, workcell):
        monkeypatch.setattr(mod, "datetime", Instant)

    # Durations belong to real device calls. A PF400 route has 14 joint moves and two grip calls.
    # Split the complete-route proxy among its waypoints. The individual waypoint times are estimates.
    durations = {
        ("robot", "movement_controller.home"): six["home PF400"],
        ("robot", "joint_movement_controller.move_to_with_rail"): seven["transfer plate"] / 14,
        ("bioshake", "clamp_controller.secure"): six["secure clamp"],
        ("bioshake", "clamp_controller.release"): six["release clamp"],
        ("bioshake", "shaker_controller.start_for_time"): six["timed shake"],
        ("vspin", "device_service.initialize"): six["initialize centrifuge and Access2"],
        ("vspin", "centrifuge_controller.home"): six["home rotor"],
        ("vspin", "autoloader_controller.load"): seven["load bucket from Access2 stage"],
        ("vspin", "autoloader_controller.unload"): seven["unload bucket onto Access2 stage"],
        ("vspin", "centrifuge_controller.start"): 60 + (1500 / 60 * 8000) / 12903.2,  # DEVICES.md ramp
        ("reader", "carrier_controller.extend"): seven["extend carrier"],
        ("reader", "carrier_controller.retract"): seven["retract carrier"],
        ("reader", "measurement_controller.read_absorbance"): seven["read absorbance"],
    }
    for (role, method), duration in durations.items():
        feature, op = method.split(".")
        endpoint = getattr(getattr(rig.svc[role], feature), op)
        original = endpoint.side_effect

        async def timed(_call=original, _label=method, _seconds=duration, **params):
            await clock.command(_label, _seconds)
            return _call(**params)

        monkeypatch.setattr(endpoint, "side_effect", timed)

    # Mimic the Prefect serialization boundary. Accidentally sharing and merging two mutable Bench
    # arguments cannot pass this probe. The actual workflow/phase/step functions execute normally.
    owners = set()
    for name in [n for n in vars(workflow) if n.startswith("phase_")]:
        original_phase = getattr(workflow, name)

        async def isolated(*args, _body=original_phase, _name=name):
            takes_bench = any(isinstance(arg, workcell.Bench) for arg in args)
            if takes_bench:
                assert not owners, f"Two concurrent owners of a serialized Bench: {owners} and {_name}"
                owners.add(_name)
            args = [
                workcell.Bench.model_validate_json(a.model_dump_json()) if isinstance(a, workcell.Bench) else a
                for a in args
            ]
            try:
                return await _body(*args)
            finally:
                owners.discard(_name)

        monkeypatch.setattr(workflow, name, isolated)
    return clock


async def test_makespan(graph, rig):
    await graph.drive(rig.run())
    (result,) = rig.results()
    history = result["history"]
    assert result["plate"] == "LOCAL-Q7" and result["readings"] == rig.observed and result["mean"] == 0.140625
    assert len(history) == 10 and [h["at"] for h in history] == sorted(h["at"] for h in history)
    locations = {"P1": "IN_1", "CW": "IN_2"}
    for record in history:
        assert locations[record["plate"]] == record["from"]
        assert record["to"] not in locations.values()
        locations[record["plate"]] = record["to"]
    assert locations == {"P1": "OUT_1", "CW": "OUT_2"}
    events = rig.events()
    assert [e["payload"]["receipt"] for e in events if e["kind"] == "workcell.transfer.completed"] == history
    by_kind = {(e["kind"], e["action_id"]): datetime.fromisoformat(e["timestamp"]) for e in events}
    (mix,) = [e["payload"] for e in events if e["kind"] == "device.shake.completed"]
    start, end = [datetime.fromisoformat(mix[k]) for k in ("started_at", "ended_at")]
    intervals = []
    for move in ("CW-IN_2-VSPIN_LOADER", "CW-VSPIN_LOADER-VSPIN_BUCKET_2"):
        a, b = [by_kind[(f"workcell.transfer.{k}", move)] for k in ("started", "completed")]
        intervals.append((a, b))
        if CANDIDATE:
            assert start <= a <= b <= end
        else:
            assert end <= a
    assert intervals[0][1] <= intervals[1][0]
    assert end <= by_kind[("workcell.transfer.started", "P1-BIOSHAKE-VSPIN_LOADER")]
    (spin,) = [e["payload"] for e in events if e["kind"] == "device.spin.completed"]
    assert spin["bucket_1"] == "P1" and spin["bucket_2"] == "CW"
    assert all(
        not (
            datetime.fromisoformat(spin["started_at"])
            < datetime.fromisoformat(h["at"])
            < datetime.fromisoformat(spin["ended_at"])
        )
        for h in history
    )
    epoch = datetime(2026, 12, 1, tzinfo=UTC)
    windows = {
        "P1 shake": (start, end),
        "CW robot": intervals[0],
        "CW loader": intervals[1],
        "balanced spin": tuple(datetime.fromisoformat(spin[k]) for k in ("started_at", "ended_at")),
    }
    report = {
        "command_windows_s": {k: [(t - epoch).total_seconds() for t in window] for k, window in windows.items()},
        "makespan_s": graph.now,
        "mix_s": (end - start).total_seconds(),
        "cw_robot_s": (intervals[0][1] - intervals[0][0]).total_seconds(),
        "cw_loader_s": (intervals[1][1] - intervals[1][0]).total_seconds(),
    }
    await asyncio.to_thread(Path(os.environ["L4_CLOCK_REPORT"]).write_text, json.dumps(report))


def invalidate(bench, fault):
    if fault == "stage-uncleared":
        bench.resources[EMPTY].remove(workcell.LOADER)
    elif fault == "bucket-occupied":
        bench.resources[EMPTY].remove(workcell.BUCKET_2)
        bench.locations["foreign"] = workcell.BUCKET_2
    elif fault == "cw-unknown":
        bench.locations["CW"] = None
    elif fault == "loader-busy":
        bench.resources["vspin.loader"] = "busy"
    elif fault == "robot-busy":
        bench.resources[CLAIMS] = ["robot"]
    elif fault == "stale":
        bench.connection = "stale"
    elif fault == "unbalanced":
        bench.resources["balanced_pairs"] = []
    else:
        bench.resources["vspin.standstill"] = False


@pytest.mark.parametrize(
    "fault",
    [
        "stage-uncleared",
        "bucket-occupied",
        "cw-unknown",
        "loader-busy",
        "robot-busy",
        "stale",
        "unbalanced",
        "rotor-running",
    ],
)
async def test_bad_preflight_never_forks(graph, rig, monkeypatch, fault):
    secure = workflow.phase_secure_sample

    async def preflight(bench):
        invalidate(bench, fault)
        return await secure(bench)

    monkeypatch.setattr(workflow, "phase_secure_sample", preflight)
    with pytest.raises(ValueError):
        await graph.drive(rig.run())
    assert [e["plate_id"] for e in rig.events() if e["kind"] == "workcell.transfer.completed"] == ["P1"]
    rig.svc["bioshake"].clamp_controller.secure.assert_not_awaited()
    rig.svc["vspin"].autoloader_controller.load.assert_not_awaited()
    assert not rig.results()


@pytest.mark.parametrize("fault", ["cw-retreat", "cw-load", "cancel-load", "shake", "release", "spin", "read"])
async def test_uncertain_operations_stop_without_replay(graph, rig, monkeypatch, fault):
    arm_axis = rig.svc["robot"].joint_movement_controller.move_to_with_rail
    loader = rig.svc["vspin"].autoloader_controller.load
    shake = rig.svc["bioshake"].shaker_controller.start_for_time
    release = rig.svc["bioshake"].clamp_controller.release
    spin = rig.svc["vspin"].centrifuge_controller.start
    read = rig.svc["reader"].measurement_controller.read_absorbance
    command = {
        "cw-retreat": arm_axis,
        "cw-load": loader,
        "cancel-load": loader,
        "shake": shake,
        "release": release,
        "spin": spin,
        "read": read,
    }[fault]
    count = 28 if fault == "cw-retreat" else 2 if fault == "release" else 1
    original = command.side_effect

    async def fail(**params):
        if command.await_count == count:
            await graph.command(fault, 1)
            if fault == "cancel-load":
                raise asyncio.CancelledError
            raise TimeoutError(fault)
        return await original(**params)

    monkeypatch.setattr(command, "side_effect", fail)
    with pytest.raises(asyncio.CancelledError if fault == "cancel-load" else TimeoutError):
        await graph.drive(rig.run())
    assert command.await_count == count
    assert not rig.results()
    events = rig.events()
    successful = [e["action_id"] for e in events if e["kind"] == "workcell.transfer.completed"]
    if fault in {"spin", "read"}:
        assert "P1-READER-OUT_1" not in successful
        return
    spin.assert_not_awaited()
    assert "P1-BIOSHAKE-VSPIN_LOADER" not in successful
    (state,) = [e["payload"] for e in events if e["kind"] == "workcell.reconciliation.required"]
    assert state["connection"] == "stale" and {"bioshake", "P1", "BIOSHAKE"} <= set(state["reserved"])
    if fault in {"cw-retreat", "cw-load", "cancel-load"}:
        (uncertain,) = [e for e in events if e["kind"] == "workcell.transfer.uncertain"]
        assert uncertain["action_id"] not in successful
        assert state["placements"]["CW"] is None
        plate, source, dest = state["unconfirmed_route"]
        assert {source, dest}.isdisjoint(state["clearances"])
        assert {plate, source, dest, uncertain["payload"]["mover"]} <= set(state["reserved"])
        assert any(label == "shaker_controller.start_for_time" for label, _, _ in graph.windows)
        assert not graph.timers  # let the independently dispatched timed motion settle
    if fault == "shake":
        assert state["placements"]["CW"] == workcell.LOADER
        loader.assert_not_awaited()
    if fault != "release":
        assert release.await_count == 1  # only setup released the empty clamp


async def test_occupied_shaker_rejects_pick_and_cw_ticket_carries_both_claims(graph, rig, monkeypatch):
    transfer = workflow.phase_transfer
    robot = phase_02_transfer.transfer_plate
    checks = []

    async def check_move(bench, plate, origin, dest):
        if origin == "IN_2":
            with pytest.raises(ValueError):
                await transfer(bench, "P1", "BIOSHAKE", workcell.LOADER)
        return await transfer(bench, plate, origin, dest)

    async def check_ticket(device, ticket, **kwargs):
        if ticket["plate_id"] == "CW" and ticket["payload"]["from"] == "IN_2":
            claims = ticket["payload"]["state"]["resource_states"][CLAIMS]
            assert {"robot", "vspin", "IN_2", workcell.LOADER, "P1", "bioshake", "BIOSHAKE"} <= set(claims)
            checks.append(ticket["event_id"])
        return await robot(device, ticket, **kwargs)

    monkeypatch.setattr(workflow, "phase_transfer", check_move)
    monkeypatch.setattr(phase_02_transfer, "transfer_plate", check_ticket)
    await graph.drive(rig.run())
    assert len(checks) == 1 and len(rig.results()) == 1


async def test_slow_loader_must_finish_before_join(graph, rig, monkeypatch):
    loader = rig.svc["vspin"].autoloader_controller.load
    original = loader.side_effect

    async def slow(**params):
        if params["bucket_number"] == 2:
            await graph.command("slow-CW", 75)
        return await original(**params)

    monkeypatch.setattr(loader, "side_effect", slow)
    await graph.drive(rig.run())
    events = rig.events()
    (shake,) = [e for e in events if e["kind"] == "device.shake.completed"]
    (loaded,) = [
        e
        for e in events
        if e["action_id"] == "CW-VSPIN_LOADER-VSPIN_BUCKET_2" and e["kind"] == "workcell.transfer.completed"
    ]
    (released,) = [e for e in events if e["kind"] == "workcell.reservation.released"]
    assert shake["payload"]["ended_at"] < loaded["timestamp"] <= released["timestamp"]
    assert len(rig.results()) == 1


async def test_invalid_shake_receipt_keeps_sample_secured(graph, rig, monkeypatch):
    from w05_lights_out import phase_03_mix

    command = phase_03_mix.shake_plate

    async def invalid_time(*args, **kwargs):
        receipt = await command(*args, **kwargs)
        return {**receipt, "ended_at": "2099-01-01T00:00:00+00:00"}

    monkeypatch.setattr(phase_03_mix, "shake_plate", invalid_time)
    with pytest.raises(ValueError, match="Unconfirmed timed shake"):
        await graph.drive(rig.run())
    assert rig.svc["bioshake"].clamp_controller.release.await_count == 1
    assert not any(e["kind"] == "device.shake.completed" for e in rig.events())
    assert not rig.results()


async def test_caller_cancels_with_cw_on_the_stage(graph, rig, monkeypatch):
    loader = rig.svc["vspin"].autoloader_controller.load
    active = asyncio.Event()
    parked = asyncio.Event()

    async def in_flight(**kwargs):
        active.set()
        await parked.wait()

    monkeypatch.setattr(loader, "side_effect", in_flight)

    async def stop():
        run = asyncio.create_task(rig.run())
        await active.wait()
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    await graph.drive(stop())
    (state,) = [e["payload"] for e in rig.events() if e["kind"] == "workcell.reconciliation.required"]
    assert state["placements"]["CW"] is None and state["connection"] == "stale"
    assert workcell.LOADER not in state["clearances"] and workcell.BUCKET_2 not in state["clearances"]
    assert any(label == "shaker_controller.start_for_time" for label, _, _ in graph.windows)
    rig.svc["vspin"].centrifuge_controller.start.assert_not_awaited()
    assert not rig.results()
