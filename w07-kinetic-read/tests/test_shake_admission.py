"""Use native SDK control/subscription machinery with an in-process fixture transport."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import test_kinetic_read
from prefect.client.orchestration import get_client
from shared.steps import bioshake, hettich, robot
from unitelabs.sdk import Client
from unitelabs.sdk.automate.audit import Audit
from unitelabs.sdk.core.service.service_factory import service_factory
from unitelabs.sdk.core.subscription.subscription import Subscription
from w07_kinetic_read import phase_02_mix, shake_admission, workflow

PROJECT_TESTS = Path(__file__).resolve().parents[2] / "tests"
local_lab = test_kinetic_read.lab
lab = test_kinetic_read.lab
local_run = test_kinetic_read.run


def install_stream(monkeypatch, frames, native=False):
    calls = []

    async def create_subscription(*, action_id, parameters):
        calls.append((action_id, parameters))
        return Subscription(subscribe=frames)

    action_schema = {
        "name": "Start For Time",
        "id": "timed-shake",
        "type": "CONTROL",
        "parameters": {
            "elements": [
                {"displayName": k, "identifier": k, "dataType": {"name": "Integer"}}
                for k in ("duration", "speed", "acceleration")
            ]
        },
    }
    client = SimpleNamespace(
        create_subscription=create_subscription,
        get=AsyncMock(return_value=[action_schema]),
        base_url="fixture",
        client_id="local",
        profile=None,
    )
    module = {"name": "Shaker Controller", "id": "local-shaker"}
    if not native:
        module["actions"] = [action_schema]
    shaker = service_factory({"name": "Fixture shaker", "id": "fixture", "modules": [module]}, client)

    @asynccontextmanager
    async def connect(device, action):
        assert action == "timed shake"
        yield shaker

    monkeypatch.setattr(bioshake._helpers, "_connect", connect)
    step = bioshake.shake_with_admission
    monkeypatch.setattr(phase_02_mix, "shake_with_admission", step if native else step.fn)
    return calls


async def test_hot_retry_native(local_lab, tmp_path, monkeypatch, record_property):
    sim = local_lab
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(PROJECT_TESTS))
    from a06._prefect_api import local_prefect_api

    monkeypatch.setattr(Client, "__init__", lambda *a, **kw: pytest.fail("unexpected SDK transport"))
    monkeypatch.setattr(Audit, "flush", AsyncMock())
    monkeypatch.setattr(Audit, "flush_workspace", AsyncMock())
    observed = {}

    async def slow_first_transfer(*args):
        if not observed:
            observed["transfer"] = datetime.now(UTC)
            await asyncio.sleep(6.7)
        return await sim.carry(*args)

    async def frames(cancel):
        await asyncio.sleep(0.25)
        observed["admission"] = datetime.now(UTC)
        yield "subscription_created", {"id": "fixture", "action": "timed-shake"}
        await asyncio.sleep(2)  # abbreviated physical duration; assert full 60 s command below
        yield "response", {}

    async def hot(*args):
        await asyncio.sleep(0.15)  # device connection and dispatch
        start = datetime.now(UTC)
        await asyncio.sleep(0.39)
        end = datetime.now(UTC)
        return {
            "started_at": start.isoformat(),
            "reached_at": end.isoformat(),
            "temperatures": [{"at": end.isoformat(), "celsius": 37.0}],
        }

    calls = install_stream(monkeypatch, frames, native=True)
    monkeypatch.setattr(robot._helpers, "carry", slow_first_transfer)
    monkeypatch.setattr(hettich, "prewarm", hot)
    async with local_prefect_api(tmp_path, monkeypatch):
        await workflow.kinetic_read_flow()
        async with get_client() as api:
            runs = await api.read_flow_runs()
            parallel = [r for r in runs if "directory" in r.parameters]
            assert len(parallel) == 2 and len({r.parameters["directory"] for r in parallel}) == 1
            assert max(r.start_time for r in parallel) < min(r.end_time for r in parallel)
    (result,) = sim.results()
    warm, mix = result["prewarm"], result["mix"]
    stamp = datetime.fromisoformat
    assert (
        stamp(mix["started_at"])
        <= observed["admission"]
        < stamp(warm["started_at"])
        < stamp(warm["reached_at"])
        < stamp(mix["ended_at"])
    )
    record_property("local_overlap_s", (stamp(warm["reached_at"]) - stamp(warm["started_at"])).total_seconds())
    record_property("warm_start_after_admission_s", (stamp(warm["started_at"]) - observed["admission"]).total_seconds())
    assert (observed["admission"] - observed["transfer"]).total_seconds() >= 6.7
    assert calls == [
        ("timed-shake", {"duration": {"value": 60}, "speed": {"value": 600}, "acceleration": {"value": 5}})
    ]
    assert len(result["reads"]) == 5 and len(result["rates"]) == 96 and len(result["history"]) == 37
    assert not sim.clamped and sim.plates == {"P1": "OUT_1", "CW": "OUT_2"}


async def test_stream_refusal_wakes_warm(local_run, lab, monkeypatch):
    async def frames(cancel):
        yield "error", {"message": "fixture refused before admission"}

    calls = install_stream(monkeypatch, frames)
    warm = AsyncMock()
    monkeypatch.setattr(hettich, "prewarm", warm)
    async with asyncio.timeout(2):
        with pytest.raises(Exception, match="fixture refused"):
            await local_run()
    warm.assert_not_called()
    assert len(calls) == 1 and not lab.clamped and not lab.results()


async def test_transfer_failure_wakes_warm(local_run, lab, monkeypatch):
    lab.fail_target = "BIOSHAKE"
    warm = AsyncMock()
    monkeypatch.setattr(hettich, "prewarm", warm)
    async with asyncio.timeout(2):
        with pytest.raises(TimeoutError, match="synthetic"):
            await local_run()
    warm.assert_not_called()
    assert not lab.clamped and not lab.results()


async def test_no_admission_times_out(tmp_path, monkeypatch):
    monkeypatch.setattr(shake_admission, "ADMISSION_TIMEOUT_S", 0.03)
    with pytest.raises(TimeoutError):
        await shake_admission.wait_for_shake(str(tmp_path))


async def test_late_update_aborts_before_settle(local_run, lab, monkeypatch):
    async def late(*args):
        lab.warming.set()
        await asyncio.sleep(0)
        lab.t += 65
        start = lab.at()
        lab.t += 0.39
        return {"started_at": start, "reached_at": lab.at(), "temperatures": [{"at": lab.at(), "celsius": 37.0}]}

    monkeypatch.setattr(hettich, "prewarm", late)
    with pytest.raises(RuntimeError, match="did not occur during"):
        await local_run()
    assert not lab.clamped and lab.settle is None and not lab.results()


async def test_cold_stream_can_qualify_after_shake(local_run, lab, monkeypatch):
    admitted = asyncio.Event()
    started_warming = asyncio.Event()
    released = asyncio.Event()

    async def release(device):
        await lab.clamp(False)
        released.set()

    monkeypatch.setattr(bioshake, "release_clamp", release)

    async def frames(cancel):
        yield "subscription_created", {"id": "fixture", "action": "timed-shake"}
        admitted.set()
        await asyncio.wait_for(started_warming.wait(), 2)
        yield "response", {}

    async def cold(*args):
        assert admitted.is_set()
        start = datetime.now(UTC).isoformat()
        started_warming.set()
        await asyncio.wait_for(released.wait(), 2)
        end = datetime.now(UTC).isoformat()
        return {
            "started_at": start,
            "reached_at": end,
            "temperatures": [{"at": start, "celsius": 4}, {"at": end, "celsius": 36.5}],
        }

    install_stream(monkeypatch, frames)
    monkeypatch.setattr(hettich, "prewarm", cold)
    async with asyncio.timeout(3):
        await local_run()
    (result,) = lab.results()
    assert result["prewarm"]["started_at"] < result["mix"]["ended_at"] < result["prewarm"]["reached_at"]


async def test_missing_command_completion_releases_clamp(local_run, lab, monkeypatch):
    async def frames(cancel):
        yield "subscription_created", {"id": "fixture", "action": "timed-shake"}
        await cancel.wait()

    async def hot(*args):
        start = datetime.now(UTC).isoformat()
        return {"started_at": start, "reached_at": start, "temperatures": [{"at": start, "celsius": 37}]}

    install_stream(monkeypatch, frames)
    monkeypatch.setattr(hettich, "prewarm", hot)
    monkeypatch.setattr(bioshake._helpers, "SHAKE_TIMEOUT_S", 0.15)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(2):
            await local_run()
    assert not lab.clamped and not lab.results()
