"""Run generated workflows with deterministic, externally completed phase operations."""

import asyncio
from types import SimpleNamespace

import pytest

from nightshift.compiler.check_bundle import check_bundle
from nightshift.contracts import ErrorEnvelope, Interval, Schedule

from .test_compiler import action, compile_actions, input_action, load
from .test_compiler import boundaries as boundaries


def wait(key, resources, *, deps=()):
    return action(key, "wait", kind="wait", resources=resources, params={"duration_s": 0}, deps=deps)


def replace_wait(package, phases, monkeypatch, key, fn):
    monkeypatch.setattr(phases[package.action_map[key].function], "asyncio", SimpleNamespace(sleep=fn))


class FixtureClock:
    """The test advances instrument completions. No bench or OS timing assumptions."""

    def __init__(self):
        self.now = 0
        self.starts = asyncio.Queue()
        self.pending = {}
        self.intervals = {}

    def operation(self, key):
        async def run(*args, **kwargs):
            start = self.now
            future = asyncio.get_running_loop().create_future()
            self.pending[key] = future
            self.starts.put_nowait(key)
            await future
            self.intervals[key] = start, self.now

        return run

    async def started(self):
        return await asyncio.wait_for(self.starts.get(), 2)

    async def finish(self, key, end):
        self.now = end
        self.pending.pop(key).set_result(None)
        # Let the released operation record the clock before the next advance.
        await asyncio.sleep(0)


async def test_successor_overlaps_long_phase(tmp_path, monkeypatch, boundaries):
    makespans = []
    for barrier in (True, False):
        slug = "cohort-reference" if barrier else "completion-driven"
        package = compile_actions(
            tmp_path / slug,
            [
                wait("long", ("bioshake",)),
                action("short", "carrier_controller.retract"),
                action(
                    "next",
                    "carrier_controller.extend",
                    deps=("short", "long") if barrier else ("short",),
                    expected_effects={"output_keys": ["carrier_retracted"]},
                ),
            ],
            ["carrier_retracted"],
        )
        run, phases, logger = load(package, monkeypatch)
        if not barrier:
            assert check_bundle(package.directory).startswith("PASS completion-driven/src/")
        clock = FixtureClock()
        replace_wait(package, phases, monkeypatch, "long", clock.operation("long"))
        boundaries["reader"].retract_carrier.side_effect = clock.operation("short")
        boundaries["reader"].extend_carrier.side_effect = clock.operation("next")
        flow = asyncio.create_task(run())
        assert [await clock.started(), await clock.started()] == ["long", "short"]
        await clock.finish("short", 2)
        if barrier:
            await clock.finish("long", 10)
            assert await clock.started() == "next"
            await clock.finish("next", 14)
        else:
            assert await clock.started() == "next"
            assert "long" in clock.pending
            await clock.finish("next", 6)
            await clock.finish("long", 10)
        assert await asyncio.wait_for(flow, 2) == {"carrier_retracted": False}
        assert clock.intervals["long"] == (0, 10)
        assert clock.intervals["short"] == (0, 2)
        assert clock.intervals["next"] == ((10, 14) if barrier else (2, 6))
        makespans.append(max(end for _, end in clock.intervals.values()))
        for key in ("long", "short", "next"):
            logger.info.assert_any_call("Starting phase %r", key)
            logger.info.assert_any_call("Finished phase %r", key)
    assert makespans == [14, 10]


@pytest.mark.parametrize("stop", ["fault", "cancel"])
async def test_failure_drains_without_retry_or_admission(tmp_path, monkeypatch, boundaries, stop):
    package = compile_actions(
        tmp_path / ("drain-" + stop),
        [
            wait("long", ("bioshake",)),
            action("short", "carrier_controller.retract"),
            action("new-work", "carrier_controller.extend", deps=("long",)),
        ],
        [],
    )
    run, phases, logger = load(package, monkeypatch)
    clock = FixtureClock()
    replace_wait(package, phases, monkeypatch, "long", clock.operation("long"))
    short = clock.operation("short")

    async def maybe_fail(*args):
        await short()
        if stop == "fault":
            msg = "fixture fault"
            raise ValueError(msg)

    boundaries["reader"].retract_carrier.side_effect = maybe_fail
    flow = asyncio.create_task(run())
    assert [await clock.started(), await clock.started()] == ["long", "short"]
    if stop == "cancel":
        flow.cancel()
    await clock.finish("short", 2)
    if stop == "cancel":
        flow.cancel()
    # While an instrument is active, even a cancelled workflow must stay open.
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(asyncio.shield(flow), 0.02)
    assert not clock.pending["long"].cancelled()
    await clock.finish("long", 10)
    with pytest.raises(ValueError if stop == "fault" else asyncio.CancelledError):
        await asyncio.wait_for(flow, 2)
    assert clock.intervals["long"] == (0, 10)
    boundaries["reader"].retract_carrier.assert_awaited_once()
    boundaries["reader"].extend_carrier.assert_not_awaited()
    assert not any(c.args[0].startswith("RESULT ") for c in logger.info.call_args_list)


@pytest.mark.parametrize("barrier", ["operator", "missing", "ambiguous-alias"])
async def test_isolated_phase_waits_for_exclusive_access(tmp_path, monkeypatch, boundaries, barrier):
    if barrier == "operator":
        isolated = input_action("gate", {"continue_run": {"type": "boolean"}}, deps=("short",))
    else:
        resources = () if barrier == "missing" else ("Infinite 200 Pro - Sim 7",)
        isolated = wait("gate", resources, deps=("short",))
    package = compile_actions(
        tmp_path / ("exclusive-" + barrier),
        [
            wait("long", ("bioshake",)),
            action("short", "carrier_controller.retract"),
            isolated,
            wait("later", ("hettich",), deps=("short",)),
        ],
        [],
    )
    run, phases, _ = load(package, monkeypatch)
    clock = FixtureClock()
    for key in ("long", "later"):
        replace_wait(package, phases, monkeypatch, key, clock.operation(key))
    boundaries["reader"].retract_carrier.side_effect = clock.operation("short")
    if barrier == "operator":

        async def answer(prompt, model, **kwargs):
            await clock.operation("gate")()
            return model.model_validate({"continue_run": True})

        monkeypatch.setattr(phases[package.action_map["gate"].function], "ask_operator", answer)
    else:
        replace_wait(package, phases, monkeypatch, "gate", clock.operation("gate"))
    flow = asyncio.create_task(run())
    assert [await clock.started(), await clock.started()] == ["long", "short"]
    await clock.finish("short", 2)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(clock.starts.get(), 0.02)
    await clock.finish("long", 10)
    assert await clock.started() == "gate"
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(clock.starts.get(), 0.02)
    await clock.finish("gate", 11)
    assert await clock.started() == "later"
    await clock.finish("later", 12)
    assert await asyncio.wait_for(flow, 2) == {}


async def test_group_holds_all_claims_until_clamp_release(tmp_path, monkeypatch, boundaries):
    group = [
        action("secure", "clamp_controller.secure", resources=("bioshake",)),
        action(
            "mix",
            "shaker_controller.start_for_time",
            resources=("bioshake", "reader"),
            deps=("secure",),
            params={"speed": 400, "duration": 3, "acceleration": 1},
        ),
        action("release", "clamp_controller.release", resources=("bioshake",), deps=("mix",)),
    ]
    package = compile_actions(tmp_path / "hold-clamp", [*group, wait("other", (" READER ",))], [])
    run, phases, _ = load(package, monkeypatch)
    clock = FixtureClock()
    boundaries["bioshake"].release_clamp.side_effect = clock.operation("release")
    boundaries["bioshake"].shake_plate.return_value = {"speed_rpm": 400}
    replace_wait(package, phases, monkeypatch, "other", clock.operation("other"))
    flow = asyncio.create_task(run())
    assert await clock.started() == "release"
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(clock.starts.get(), 0.02)
    await clock.finish("release", 5)
    assert await clock.started() == "other"
    await clock.finish("other", 7)
    assert await asyncio.wait_for(flow, 2) == {}


def estimated(*rows):
    return Schedule(
        plan_version="v1",
        basis="estimated",
        baseline=(),
        intervals=tuple(
            Interval(action_id=key, resources=resources, start_s=start, end_s=end)
            for key, resources, start, end in rows
        ),
    )


async def test_compile_uses_candidate_order_and_rejects_bad_claims(tmp_path, monkeypatch, boundaries):
    actions = [action("open", "carrier_controller.extend"), action("close", "carrier_controller.retract")]
    candidate = estimated(("close", ("reader",), 0, 1), ("open", ("reader",), 1, 2))
    package = compile_actions(tmp_path / "reserved-order", actions, [], schedule=candidate)
    run, _, logger = load(package, monkeypatch)
    assert await run() == {}
    assert [c.args[1] for c in logger.info.call_args_list if c.args[0] == "Starting phase %r"] == ["close", "open"]
    for bad in (
        candidate.model_copy(update={"plan_version": "old"}),
        estimated(("open", ("reader",), 0, 1)),
        estimated(("open", ("reader",), 0, 1), ("close", ("reader",), 0, 1)),
        estimated(("open", ("reader",), 0, 1), ("close", ("bioshake",), 1, 2)),
    ):
        dest = tmp_path / "bad-reservations"
        assert isinstance(compile_actions(dest, actions, [], schedule=bad), ErrorEnvelope)
        assert not dest.exists()


async def test_native_sdk_dispatches_successor_while_long_phase_active(tmp_path, monkeypatch):
    import importlib
    import sys
    from pathlib import Path

    from prefect.flows import load_flow_from_entrypoint

    from ._prefect_api import local_prefect_api

    package = compile_actions(
        tmp_path / "bench-handoff",
        [wait("long", ("bioshake",)), wait("short", ("reader",)), wait("follow", ("reader",), deps=("short",))],
        [],
    )
    assert check_bundle(package.directory).startswith("PASS bench-handoff/src/bench_handoff/workflow.py:compiled_flow")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    source = package.directory / "src"
    flow = load_flow_from_entrypoint(f"{source}/bench_handoff/workflow.py:compiled_flow", use_placeholder_flow=False)
    assert str(source) not in sys.path
    entry = sys.modules[flow.fn.__module__]
    phases = {
        loc.function: importlib.import_module("." + Path(loc.path).stem, entry.__package__)
        for loc in package.action_map.values()
    }
    active, follow = asyncio.Event(), asyncio.Event()

    async def hold(_seconds):
        active.set()
        try:
            await asyncio.wait_for(follow.wait(), 5)
        finally:
            active.clear()

    async def use_reader(_seconds):
        await asyncio.wait_for(active.wait(), 5)

    async def reuse_reader(_seconds):
        assert active.is_set()
        follow.set()

    for key, operation in (("long", hold), ("short", use_reader), ("follow", reuse_reader)):
        replace_wait(package, phases, monkeypatch, key, operation)
    async with local_prefect_api(tmp_path, monkeypatch):
        assert await asyncio.wait_for(flow(), 15) == {}
    assert follow.is_set()


def test_schedule_cannot_split_a_clamp_phase_or_shorten_a_wait(tmp_path):
    clamp = ("bioshake",)
    actions = [
        action("hold", "clamp_controller.secure", resources=clamp),
        action(
            "mix",
            "shaker_controller.start_for_time",
            resources=clamp,
            deps=("hold",),
            params={"speed": 400, "duration": 3, "acceleration": 1},
        ),
        action("release", "clamp_controller.release", resources=clamp, deps=("mix",)),
        wait("outside", ("reader",)),
    ]
    # Each row fits individually, but enforcing both edges to "outside" would
    # require the dispatcher to suspend and split the acquired clamp phase.
    interleaved = estimated(
        ("hold", clamp, 0, 1),
        ("outside", ("reader",), 1, 2),
        ("mix", clamp, 2, 5),
        ("release", clamp, 5, 6),
    )
    dest = tmp_path / "interleaved"
    failed = compile_actions(dest, actions, [], schedule=interleaved)
    assert isinstance(failed, ErrorEnvelope) and "grouped phases" in failed.message
    assert not dest.exists()
    delay = action("settle", "wait", kind="wait", params={"duration_s": 3})
    short = estimated(("settle", ("reader",), 0, 2))
    failed = compile_actions(dest, [delay], [], schedule=short)
    assert isinstance(failed, ErrorEnvelope) and "mandatory duration" in failed.message
    assert not dest.exists()
