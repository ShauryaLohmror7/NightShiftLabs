"""Opt-in real-clock Level 7 test. Run through supervise_soak.py for isolated, durable evidence."""

import asyncio
from datetime import UTC, datetime
from itertools import pairwise
import json
import os
from pathlib import Path
import socket
import time
from unittest.mock import AsyncMock

import pytest
from prefect.client.orchestration import get_client
from shared.steps.robot.routing import Transfer
from shared.utils import evidence
from unitelabs.sdk import Client
from unitelabs.sdk.automate.audit import Audit
from w08_five_plates import phase_01_setup, protocol, workflow

from conftest import Lab, install_fixture_hardware

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.environ.get("NIGHTSHIFT_L7_SOAK") != "1", reason="opt-in 49-minute local soak")


def now():
    return datetime.now(UTC)


class RealClock:
    def now(self):
        return now()

    async def delay(self, seconds):
        if seconds:
            await asyncio.sleep(seconds)


class RecordingLab(Lab):
    def __init__(self, directory):
        super().__init__(None)
        self.directory = directory
        self.clock = RealClock()
        self.start_mono = time.monotonic()
        self.sample_times = []
        self.moves = []
        self.result = None

    def journal(self, kind, **data):
        entry = {
            "source": "local_mock",
            "kind": kind,
            "at": now().isoformat(),
            "elapsed_s": time.monotonic() - self.start_mono,
            **data,
        }
        with (self.directory / "journal.jsonl").open("a") as out:
            out.write(json.dumps(entry, allow_nan=False) + "\n")
        return entry

    def move(self, source, dest):
        placed = super().move(source, dest)
        self.journal("fixture.placed", **self.history[-1])
        return placed

    async def measure(self, **params):
        plate = self.occupied("READER")
        entry = self.journal("fixture.read.started", plate=plate, number=self.read_count.get(plate, 0) + 1)
        self.sample_times.append((plate, entry["at"], entry["elapsed_s"]))
        return await super().measure(**params)

    async def spin(self, prefix, duration):
        self.journal("fixture.spin.started", rotor=prefix, occupants=[self.occupied(f"{prefix}_{i}") for i in (1, 2)])
        await super().spin(prefix, duration)

    def intercept(self, message):
        if message.startswith("RESULT "):
            assert self.result is None
            self.result = json.loads(message[7:])
            (self.directory / "result.json").write_text(
                json.dumps({"source": "local_mock", "result": self.result}) + "\n"
            )
        elif message.startswith(evidence.PREFIX):
            event = json.loads(message[len(evidence.PREFIX) :])
            with (self.directory / "observations.jsonl").open("a") as out:
                out.write(json.dumps({"source": "local_mock", "observation": event}) + "\n")
            kind = event["kind"]
            payload = event["payload"]
            if kind.startswith("workcell.transfer."):
                self.moves.append(event)
                if kind == "workcell.transfer.completed":
                    assert self.locations[event["plate_id"]] == payload["to"]
                self.journal(
                    kind,
                    plate=event["plate_id"],
                    action=event["action_id"],
                    origin=payload["from"],
                    destination=payload["to"],
                )
            elif kind in {"instrument.temperature.observed", "plate.read.observed", "plate.spin.observed"}:
                self.journal(kind, plate=event.get("plate_id"), device=event.get("device_id"))


def verify(lab, runs):
    result = lab.result
    assert result and result["protocol"] == "L7"
    assert lab.locations == lab.initial and lab.forms == 1 and not lab.extended and not lab.door_open
    assert len(lab.history) == len(result["history"]) == 65 and len(lab.spins) == 6 and len(lab.temps) == 4
    completed = [e for e in lab.moves if e["kind"] == "workcell.transfer.completed"]
    assert [e["payload"]["receipt"] for e in completed] == result["history"]
    positions, pending = dict(lab.initial), {}
    for e in lab.moves:
        p = e["payload"]
        edge = Transfer(e["plate_id"], p["from"], p["to"], p["mover"])
        key = e["action_id"]
        if e["kind"] == "workcell.transfer.started":
            assert positions[edge.plate] == edge.source and edge.destination not in positions.values()
            assert key not in pending and all(edge.resources.isdisjoint(x.resources) for x in pending.values())
            pending[key] = edge
        else:
            assert e["kind"] == "workcell.transfer.completed" and pending.pop(key) == edge
            positions[edge.plate] = edge.destination
    assert not pending and positions == lab.initial
    for actual, recorded in zip(lab.history, result["history"], strict=True):
        assert all(actual[k] == recorded[k] for k in ("plate", "from", "to"))
        assert datetime.fromisoformat(actual["at"]) <= datetime.fromisoformat(recorded["at"])
    assert len(lab.sample_times) == 10
    assert len(runs) == 6 and all(run["state"] == "Completed" for run in runs)

    def elapsed(start, end):
        return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()

    assert abs(elapsed(result["started_at"], lab.first_command)) < 1
    assert result["ended_at"] == result["history"][-1]["at"]
    assert 0 < result["makespan_s"] == elapsed(result["started_at"], result["ended_at"]) < 3600
    intervals = []
    wells = [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13)]
    assert [row["plate"] for row in result["plates"]] == list(lab.initial)[:-1]
    for i, row in enumerate(result["plates"], 1):
        plate = row["plate"]
        assert row["barcode"] == f"compound-{i}" and row["slot"] == lab.initial[plate]
        settle, quick = row["settle_spin"], row["quick_spin"]
        assert settle["settings"] == dict(
            rcf=300, target_speed=1600, runtime_s=60, ramp=9, brake=9, time_at_speed=True, brake_cutoff_speed=50
        )
        assert quick["speed_rpm"] == 1000 and quick["duration_s"] == 20
        for record, rotor, position in [(settle, "HETTICH_POSITION", "position"), (quick, "VSPIN_BUCKET", "bucket")]:
            (spin,) = [s for s in lab.spins if s[0] == rotor and plate in s[1]]
            idx = spin[1].index(plate)
            assert record[position] == f"{rotor}_{idx + 1}" and record["partner"] == spin[1][1 - idx]
            assert record["started_at"] <= spin[2] <= spin[3] <= record["ended_at"]
        a, b = row["read_1"], row["read_2"]
        one, two = [s for s in lab.sample_times if s[0] == plate]
        wall, mono = elapsed(a["at"], b["at"]), two[2] - one[2]
        assert 0 <= elapsed(settle["ended_at"], a["at"]) <= 300
        assert 540 <= wall <= 660 and 539.99 <= mono <= 660.01
        assert abs(wall - mono) < 1 and abs(elapsed(a["at"], one[1])) < 1 and abs(elapsed(b["at"], two[1])) < 1
        moves = [m for m in result["history"] if m["plate"] == plate]
        slot, h, v = row["slot"], settle["position"], quick["bucket"]
        route = [
            slot,
            "STX_TRANSFER",
            h,
            "READER",
            "STX_TRANSFER",
            slot,
            "STX_TRANSFER",
            "VSPIN_LOADER",
            v,
            "VSPIN_LOADER",
            "READER",
            "STX_TRANSFER",
            slot,
        ]
        assert [(m["from"], m["to"]) for m in moves] == list(pairwise(route))
        assert a["at"] < moves[4]["at"] < moves[5]["at"] < quick["started_at"] < quick["ended_at"] <= b["at"]
        assert set(a["readings"]) == set(b["readings"]) == set(row["rates"]) == set(wells)
        for j, well in enumerate(wells):
            assert a["readings"][well] == pytest.approx(i / 100)
            assert b["readings"][well] == pytest.approx(i / 100 + i + j / 1000)
            assert row["rates"][well] == pytest.approx((i + j / 1000) * 60 / wall)
        assert row["mean_rate"] == pytest.approx((i + 0.0475) * 60 / wall)
        intervals.append(
            {
                "plate": plate,
                "read_1_at": a["at"],
                "read_2_at": b["at"],
                "spacing_utc_s": wall,
                "spacing_monotonic_s": mono,
                "own_slot_incubation_s": elapsed(moves[4]["at"], moves[5]["at"]),
            }
        )
    # Two samples have overlapping read-to-read windows in each two-sample batch.
    overlaps = [
        elapsed(max(x["read_1_at"], y["read_1_at"]), min(x["read_2_at"], y["read_2_at"]))
        for x, y in [(intervals[0], intervals[1]), (intervals[2], intervals[3])]
    ]
    assert min(overlaps) > 0
    return {
        "makespan_s": result["makespan_s"],
        "monotonic_session_s": time.monotonic() - lab.start_mono,
        "reads": intervals,
        "paired_window_overlaps_s": overlaps,
        "transfers": len(completed),
        "balanced_spins": len(lab.spins),
        "final_inventory": positions,
        "prefect_runs": runs,
    }


async def test_real_clock_five_plates(monkeypatch, tmp_path):
    await run_native(
        monkeypatch,
        tmp_path,
        Path(os.environ["NIGHTSHIFT_L7_ARTIFACTS"]),
        reviewed_v5=os.environ.get("NIGHTSHIFT_L7_PROFILE") == "reviewed-v5",
    )


async def run_native(monkeypatch, tmp_path, directory, *, reviewed_v5=False):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    from a06._prefect_api import local_prefect_api

    def blocked(*args, **kwargs):
        message = "Unexpected network or UniteLabs client in local-only soak"
        raise AssertionError(message)

    monkeypatch.setattr(Client, "__init__", blocked)
    for method in ("connect", "connect_ex", "bind"):
        original = getattr(socket.socket, method)

        def local_only(sock, *args, _original=original, **kwargs):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                blocked()
            return _original(sock, *args, **kwargs)

        monkeypatch.setattr(socket.socket, method, local_only)
    for name in ("flush", "flush_workspace"):
        monkeypatch.setattr(Audit, name, AsyncMock())
    lab = RecordingLab(directory)
    monkeypatch.setattr(phase_01_setup, "ask_operator", lab.form)
    install_fixture_hardware(monkeypatch, lab)
    if reviewed_v5:
        from reviewed_timing import TIMINGS, install_v5_durations

        operations, routes = install_v5_durations(lab, monkeypatch, json.loads(TIMINGS.read_text()))

    def tapped_logger(factory):
        class Tap:
            def info(self, message, *args, **kwargs):
                lab.intercept(message)
                return factory().info(message, *args, **kwargs)

        return Tap

    for module in (protocol, evidence):
        monkeypatch.setattr(module, "get_logger", tapped_logger(module.get_logger))
    lab.journal("local_soak.start")
    async with local_prefect_api(directory, monkeypatch):
        await workflow.five_plates_flow()
        async with get_client() as api:
            runs = [
                {
                    "id": str(r.id),
                    "flow": (await api.read_flow(r.flow_id)).name,
                    "state": r.state_name,
                    "started_at": r.start_time.isoformat(),
                    "ended_at": r.end_time.isoformat(),
                }
                for r in await api.read_flow_runs()
            ]
    if reviewed_v5:
        assert not any(operations.values()) and not any(routes.values())
    report = verify(lab, runs)
    report["timing_profile"] = "reviewed-v5" if reviewed_v5 else "conservative-fixture"
    (directory / "verified.json").write_text(
        json.dumps({"source": "local_mock", "status": "passed", **report}, indent=2) + "\n"
    )
    lab.journal("local_soak.verified", moves=report["transfers"], phases=len(runs) - 1)
