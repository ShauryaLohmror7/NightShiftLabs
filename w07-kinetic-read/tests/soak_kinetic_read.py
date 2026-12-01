"""Opt-in local elapsed-time soak. Invoke this file explicitly with NIGHTSHIFT_L6_SOAK=1."""

import asyncio
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from prefect.client.orchestration import get_client
from shared.steps import hettich, reader, robot, vspin
from shared.steps.robot.routing import Transfer
from shared.utils import evidence
import test_kinetic_read
from unitelabs.sdk import Client, Context
from unitelabs.sdk.automate.audit import Audit
from w07_kinetic_read import cell, phase_02_mix, workflow

pytestmark = pytest.mark.skipif(os.environ.get("NIGHTSHIFT_L6_SOAK") != "1", reason="explicit local 20-minute soak")
production_wait = cell.wait_until
production_now = cell.now
PROJECT_TESTS = Path(__file__).resolve().parents[2] / "tests"
soak_lab = test_kinetic_read.lab


def check_recording(report):
    """Check native phase times, both read clocks, and exclusive claims from the emitted events."""
    phase_runs = {r["flow"]: r for r in report["prefect_runs"]}
    mix, warm = (phase_runs[f.name] for f in (workflow.phase_mix, workflow.phase_prewarm))
    overlap = (
        min(datetime.fromisoformat(r["to"]) for r in (mix, warm))
        - max(datetime.fromisoformat(r["from"]) for r in (mix, warm))
    ).total_seconds()
    assert overlap > 0
    reads = report["reads"]
    assert len(reads) == 5
    t0 = datetime.fromisoformat(reads[0]["at"])
    for i, read in enumerate(reads):
        utc_offset = (datetime.fromisoformat(read["at"]) - t0).total_seconds()
        assert abs(utc_offset - 300 * i) <= 30
        assert abs(read["offset_s"] - 300 * i) <= 30

    last_end = {}
    for operation in sorted(report["operations"], key=lambda operation: operation["start_s"]):
        resource = operation["resource"]
        assert last_end.get(resource, 0) <= operation["start_s"] <= operation["end_s"]
        last_end[resource] = operation["end_s"]

    completed = {e["action_id"]: e for e in report["transfers"] if e["kind"] == "workcell.transfer.completed"}
    pending = {}
    seen = set()
    plates = {"P1": "IN_1", "CW": "IN_2"}
    for e in report["transfers"]:
        action = e["action_id"]
        move = completed[action]
        assert (e["plate_id"], e["device_id"]) == (move["plate_id"], move["device_id"])
        if e["kind"] == "workcell.transfer.started":
            assert action not in seen and plates[e["plate_id"]] == move["from"]
            assert move["to"] not in plates.values()
            resources = Transfer(e["plate_id"], move["from"], move["to"], e["device_id"]).resources
            assert all(resources.isdisjoint(other) for other in pending.values())
            pending[action] = resources
            seen.add(action)
        else:
            assert e["kind"] == "workcell.transfer.completed"
            del pending[action]
            plates[e["plate_id"]] = e["to"]
    assert not pending and len(seen) == 37 and plates == {"P1": "OUT_1", "CW": "OUT_2"}
    return overlap


def check_cell_parameters(parameters):
    """Validate the device names in the serialized snapshots actually retained by Prefect."""
    snapshots = [cell.Cell.model_validate(p["cell"], strict=True) for p in parameters if "cell" in p]
    assert len(snapshots) == 8
    for snapshot in snapshots:
        assert set(snapshot.devices) == {"robot", "bioshake", "reader", "stx", "hettich", "vspin"}
        assert all(isinstance(name, str) and name for name in snapshot.devices.values())
    return len(snapshots)


async def test_real_elapsed_kinetics(soak_lab, tmp_path, monkeypatch):
    sim = soak_lab
    report_path = Path(os.environ.get("NIGHTSHIFT_SOAK_REPORT", tmp_path / "elapsed-soak.json"))
    report_path = await asyncio.to_thread(report_path.resolve)
    monkeypatch.syspath_prepend(str(PROJECT_TESTS))
    from a06._prefect_api import local_prefect_api

    since = time.monotonic()
    report = {
        "source": "local_mock",
        "clock": "real UTC and monotonic",
        "prefect_transport": "in-process",
        "started_at": production_now().isoformat(),
        "status": "running",
        "reads": [],
        "restores": [],
        "resource_overlap_violations": [],
        "operations": [],
    }

    def save():
        report["updated_at"] = production_now().isoformat()
        report["elapsed_s"] = round(time.monotonic() - since, 3)
        temp = report_path.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        temp.replace(report_path)

    save()
    active = set()

    @contextmanager
    def claim(resource):
        if resource in active:
            report["resource_overlap_violations"].append(resource)
            save()
            pytest.fail(f"overlapping {resource} calls")
        active.add(resource)
        rec = {"resource": resource, "start_s": round(time.monotonic() - since, 3)}
        try:
            yield
        finally:
            rec["end_s"] = round(time.monotonic() - since, 3)
            report["operations"].append(rec)
            active.remove(resource)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cell, "now", production_now)
    monkeypatch.setattr(cell, "wait_until", production_wait)

    # The local Prefect API handles control-gate traffic. There is no UniteLabs service or lineage transport.
    def deny(*args, **kwargs):
        pytest.fail("unexpected UniteLabs transport")

    monkeypatch.setattr(Client, "__init__", deny)
    monkeypatch.setattr(Audit, "flush", AsyncMock())
    monkeypatch.setattr(Audit, "flush_workspace", AsyncMock())

    async def mix(device, directory):
        duration, speed = 60, 600
        assert sim.clamped and (duration, speed) == (60, 600)
        with claim("bioshake"):
            start = production_now()
            (Path(directory) / "admitted").touch()
            await asyncio.sleep(duration)
            return {"started_at": start.isoformat(), "ended_at": production_now().isoformat(), "speed_rpm": speed}

    async def warm(device, target, minimum, timeout):
        with claim("hettich"):
            assert (target, minimum) == (37, 36.5)
            start = production_now()
            samples = [{"at": start.isoformat(), "celsius": 4.0}]
            for value in (20.0, 31.0, 36.5):
                await asyncio.sleep(22)
                samples.append({"at": production_now().isoformat(), "celsius": value})
            return {"started_at": start.isoformat(), "reached_at": samples[-1]["at"], "temperatures": samples}

    def timed(method, resource, delay):
        async def run(*args, **kwargs):
            with claim(resource):
                start = production_now()
                result = await method(*args, **kwargs)
                await asyncio.sleep(delay)
                end = production_now()
                if isinstance(result, dict) and "started_at" in result:
                    result.update(started_at=start.isoformat(), ended_at=end.isoformat())
                return end.isoformat() if resource == "robot" else result

        return run

    monkeypatch.setattr(phase_02_mix, "shake_with_admission", mix)
    monkeypatch.setattr(hettich, "prewarm", warm)
    for module, name, method, resource, latency in (
        (hettich, "spin_plates", sim.hettich_spin, "hettich", 150),
        (hettich, "open_position", sim.open, "hettich", 14),
        (hettich, "close_door", sim.close, "hettich", 10),
        (vspin, "load_bucket", sim.vload, "vspin", 14),
        (vspin, "unload_bucket", sim.vunload, "vspin", 10),
        (vspin, "spin_plates", sim.vspin, "vspin", 31),
        (robot._helpers, "carry", sim.carry, "robot", 2),
        (sim, "load", sim.load, "stx", 0.5),
        (sim, "unload", sim.unload, "stx", 0.5),
    ):
        monkeypatch.setattr(module, name, timed(method, resource, latency))

    async def measure(device, wells):
        with claim("reader"):
            assert sim.plates["P1"] == "READER" and not sim.carrier_extended and len(set(wells)) == 96
            at = production_now()
            mono = time.monotonic() - since
            count = len(report["reads"])
            offset = mono - report["reads"][0]["monotonic_s"] if count else 0
            first_at = datetime.fromisoformat(report["reads"][0]["at"]) if count else at
            report["reads"].append(
                {
                    "number": count + 1,
                    "at": at.isoformat(),
                    "monotonic_s": mono,
                    "offset_s": offset,
                    "target_s": 300 * count,
                    "error_s": offset - 300 * count,
                    "utc_error_s": round((at - first_at).total_seconds() - 300 * count, 6),
                }
            )
            save()
            await asyncio.sleep(3.5)
            return {"at": at.isoformat(), "readings": dict.fromkeys(wells, 0.01 + offset / 60 * 0.001)}

    monkeypatch.setattr(reader, "read_absorbance_timed", measure)
    # Pass a new serialized value and a freshly loaded SDK checkpoint through each native read subflow.
    native_read = workflow.phase_read

    async def restored_read(checkpoint, number, first_at, allowances):
        restored = await Context.load()
        clean = cell.Cell.model_validate_json(checkpoint.model_dump_json())
        assert clean == checkpoint and not restored.devices
        report["restores"].append(
            {
                "read": number,
                "robot_pose": clean.resources["robot.pose"],
                "plates": dict(clean.locations),
                "sdk_device_count": len(restored.devices),
            }
        )
        save()
        with Context.provide(restored):
            return await native_read(clean, number, first_at, allowances)

    monkeypatch.setattr(workflow, "phase_read", restored_read)

    # Record event shape and location evidence at emission; retain a compact durable trace.
    def trace(message):
        if not message.startswith(evidence.PREFIX):
            return
        event = json.loads(message[len(evidence.PREFIX) :])
        kind = event["kind"]
        assert datetime.fromisoformat(event["timestamp"]).utcoffset() == timedelta(0)
        assert isinstance(event["payload"], dict)
        if kind.startswith("workcell.transfer."):
            assert event["action_id"] and event["plate_id"] and event["device_id"]
            row = {k: event[k] for k in ("kind", "timestamp", "action_id", "plate_id", "device_id")}
            if kind == "workcell.transfer.completed":
                row.update({k: event["payload"][k] for k in ("from", "to")})
                assert sim.plates[event["plate_id"]] == row["to"]
            else:
                assert {"from", "to"}.isdisjoint(event["payload"])
            report.setdefault("transfers", []).append(row)
            save()

    sim.log.info.side_effect = trace
    try:
        async with local_prefect_api(tmp_path, monkeypatch):
            await workflow.kinetic_read_flow()
            async with get_client() as api:
                runs = await api.read_flow_runs()
                report["persisted_cell_parameter_checks"] = check_cell_parameters([r.parameters for r in runs])
                report["prefect_runs"] = [
                    {
                        "name": r.name,
                        "flow": (await api.read_flow(r.flow_id)).name,
                        "state": r.state_name,
                        "from": r.start_time.isoformat(),
                        "to": r.end_time.isoformat(),
                    }
                    for r in runs
                ]
        (result,) = sim.results()
        assert len(report["reads"]) == len(report["restores"]) == 5
        assert all(abs(r["error_s"]) <= 30 for r in report["reads"])
        assert result["rates"] == pytest.approx(dict.fromkeys(result["rates"], 0.001), abs=0.000001)
        assert result["mix"]["started_at"] < result["prewarm"]["reached_at"]
        assert result["prewarm"]["started_at"] < result["mix"]["ended_at"]
        assert len(report["prefect_runs"]) == 11 and all(r["state"] == "Completed" for r in report["prefect_runs"])
        assert sim.plates == {"P1": "OUT_1", "CW": "OUT_2"} and sim.door is None and not sim.carrier_extended
        assert not active and len(result["history"]) == 37
        report["native_mix_prewarm_overlap_s"] = check_recording(report)
        report.update(status="passed", final_plates=dict(sim.plates), moves=len(result["history"]))
    except BaseException as exc:
        report.update(status="failed", failure=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        save()
