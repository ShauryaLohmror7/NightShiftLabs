"""Offline sensitivity checks on four fixed captures and the locked Prefect pause loop."""

import json
import logging
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import prefect.flow_runs as flow_runs
import pytest
from prefect.states import Paused, Running
from unitelabs.sdk.automate.hitl import OperatorConfirmation


PLATFORM = Path(__file__).resolve().parents[2] / "evidence/platform"
CAPTURES = {
    1: "d19de0a1-61d6-464c-b971-2e20c19fba30",
    2: "1c2a016f-1b7e-45af-b524-b15af25438e6",
    3: "284c8156-23b4-4280-adc2-397b3638ee56",
    5: "f8acb75d-1fca-47d5-b3ae-41270bb074f9",
}


def capture(level):
    return json.loads((PLATFORM / f"level-{level}" / f"{CAPTURES[level]}.json").read_bytes())


def seconds(start, end):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def events(doc, kind):
    return [row for row in doc["timeline"] if row["kind"] == kind]


def historical_handoffs(doc):
    prompts = {row["log_id"]: row for row in events(doc, "operator_prompt_logged")}
    for answer in events(doc, "operator_answer_accepted"):
        yield prompts.pop(answer["form_id"].rsplit("/", 1)[1]), answer
    assert not prompts


def test_level2_success_budget():
    doc = capture(2)
    starts = sorted(row["timestamp"] for row in events(doc, "instrument.operation.started"))
    pairs = list(historical_handoffs(doc))
    intervals = [(p["logged_at"], next(t for t in starts if t > p["logged_at"])) for p, _ in pairs]
    intervals.sort()
    assert len(intervals) == 8
    assert all(end <= following for (_, end), (following, _) in zip(intervals, intervals[1:]))
    elapsed = seconds(doc["start_time"], doc["end_time"])
    fixed = elapsed - sum(seconds(start, end) for start, end in intervals)
    assert fixed == pytest.approx(481.641617)
    seen_to_submit = sum(seconds(p["observed_at"], a["submitted_at"]) for p, a in pairs)
    assert elapsed - seen_to_submit == pytest.approx(602.655092)
    for handoffs in (8, 9, 10):
        print(
            f"{handoffs} handoffs: {(600 - fixed) / handoffs:.3f}s mean budget; "
            f"10s each: {fixed + handoffs * 10:.3f}s; 15s each: {fixed + handoffs * 15:.3f}s"
        )


def test_other_manual_levels():
    wash, curve, manual = (capture(n) for n in (1, 3, 5))
    elapsed = [seconds(doc["start_time"], doc["end_time"]) for doc in (wash, curve, manual)]
    assert elapsed == [302.148, 265.64, 76.784]
    assert not events(wash, "instrument.operation.completed")
    wash_delays = [seconds(p["observed_at"], a["submitted_at"]) for p, a in historical_handoffs(wash)]
    assert max(wash_delays) == pytest.approx(136.352, abs=0.001)
    read_a, _ = [e for e in events(curve, "instrument.operation.completed") if e["operation"] == "read absorbance"]
    _, read_b = [e for e in events(curve, "instrument.operation.started") if e["operation"] == "read absorbance"]
    assert seconds(read_a["timestamp"], read_b["timestamp"]) == pytest.approx(120.221327, abs=0.000001)
    assert events(curve, "curve.wait")[0]["elapsed_s"] == pytest.approx(120.003, abs=0.001)
    decisions = events(manual, "manual_read.operator")
    assert [e["step"] for e in decisions] == ["read request", "lid", "load plate", "unload plate", "cleaned"]
    assert sum(seconds(e["asked_at"], e["answered_at"]) for e in decisions) == pytest.approx(70.625465)


@pytest.mark.parametrize("poll_interval", [None, 2], ids=["installed-default", "candidate-2s"])
async def test_worker_wakeup(monkeypatch, poll_interval):
    """Run the actual pause loop against an in-memory client with a virtual monotonic clock."""
    context = SimpleNamespace(flow_run=SimpleNamespace(id=UUID(int=1)), observed_flow_pauses={})
    monkeypatch.setattr(flow_runs.FlowRunContext, "get", lambda: context)
    monkeypatch.setattr(flow_runs, "get_run_logger", lambda **kwargs: logging.getLogger(__name__))
    monkeypatch.setattr(flow_runs, "propose_state", AsyncMock(return_value=Paused()))
    answer = OperatorConfirmation(confirmed=True)
    save = AsyncMock()
    load = AsyncMock(return_value=answer)
    monkeypatch.setattr(OperatorConfirmation, "asave", save)
    monkeypatch.setattr(OperatorConfirmation, "aload", load)
    client = MagicMock()
    client.__aenter__.return_value = client
    monkeypatch.setattr(flow_runs, "get_client", lambda: client)

    now = 0

    async def sleep(delay):
        nonlocal now
        now += delay

    # Replace the sleep used by this module only. Its timeout scope still runs normally.
    monkeypatch.setattr(flow_runs, "anyio", SimpleNamespace(sleep=sleep, move_on_after=flow_runs.anyio.move_on_after))
    doc = capture(2)
    observed = [seconds(p["logged_at"], a["observed_at"]) for p, a in historical_handoffs(doc)]
    cases = [
        ("ready at 2s", [2] * 8, {None: 80, 2: 16}),
        ("ready at 11s", [11] * 8, {None: 160, 2: 96}),
        ("historical acceptance proxy", observed, {None: 270, 2: 240}),
    ]
    options = {} if poll_interval is None else {"poll_interval": poll_interval}
    for label, delays, expected in cases:
        total = 0
        reads = 0
        for ready_at in delays:
            now = 0

            async def read_flow_run(_id):
                return SimpleNamespace(state=Running() if now >= ready_at else Paused())

            client.read_flow_run = AsyncMock(side_effect=read_flow_run)
            received = await flow_runs.apause_flow_run(wait_for_input=OperatorConfirmation, **options)
            assert received is answer
            total += now
            reads += client.read_flow_run.await_count
        assert total == expected[poll_interval]
        print(f"{label}: {total}s across eight forms, {reads} state reads")
    assert save.await_count == load.await_count == sum(len(delays) for _, delays, _ in cases)
