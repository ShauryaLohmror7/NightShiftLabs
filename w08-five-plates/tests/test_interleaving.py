"""Replay observed v5 command durations through the candidate's actual step bodies."""

from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import json

import pytest
from shared.steps import hettich, reader, robot, stx, vspin
from w08_five_plates import protocol
from w08_five_plates.cell import Cell

from reviewed_timing import TIMINGS, install_v5_durations


@pytest.mark.parametrize(
    ("arm_placement_s", "device_factor"),
    [(None, 1.0), (None, 1.15), (18, 1.0), (30, 1.0)],
    ids=["reviewed-v5", "longer-device-commands", "slow-arm", "slower-arm"],
)
async def test_interleaved_timeline(run_fixture, monkeypatch, arm_placement_s, device_factor, record_property):
    lab = run_fixture
    reference = json.loads(TIMINGS.read_text())
    if arm_placement_s is None:
        for durations in reference["operations_s"].values():
            durations[:] = [duration * device_factor for duration in durations]
        operations, routes = install_v5_durations(lab, monkeypatch, reference)
    else:
        lab.robot_seconds = arm_placement_s

    # Audit EVERY command claim across the spin and foreground tasks, independently of Cell.
    owners = {}
    overlaps = []
    claim = Cell.claim

    @contextmanager
    def audited_claim(cell, *resources):
        assert not owners.keys() & set(resources)
        if owners:
            overlaps.append((set(owners), set(resources)))
        with claim(cell, *resources):
            for key in resources:
                owners[key] = cell.run_id
            try:
                yield
            finally:
                for key in resources:
                    assert owners.pop(key) == cell.run_id

    monkeypatch.setattr(Cell, "claim", audited_claim)
    result = await lab.run()
    if arm_placement_s is None:
        assert not any(routes.values()) and not any(operations.values())
    assert not owners and overlaps and all(a == {"hettich"} and "hettich" not in b for a, b in overlaps)
    assert len(result["history"]) == len(lab.history) == 65 and lab.locations == lab.initial
    assert all(
        (m["plate"], m["from"], m["to"]) == (n["plate"], n["from"], n["to"])
        for m, n in zip(result["history"], lab.history, strict=True)
    )
    assert Counter(m["payload"]["mover"] for m in lab.events("workcell.transfer.completed")) == {
        "robot": 33,
        "stx": 20,
        "vspin": 12,
    }
    assert len(lab.spins) == 6 and list(lab.read_count.values()) == [2] * 5

    def instant(row, field, key):
        return datetime.fromisoformat(row[field][key])

    rows = result["plates"]
    for row in rows:
        a, b = [instant(row, field, "at") for field in ("read_1", "read_2")]
        assert 0 <= (a - instant(row, "settle_spin", "ended_at")).total_seconds() <= 300
        assert 540 <= (b - a).total_seconds() <= 660
    for previous, following in [(rows[0], rows[2]), (rows[2], rows[4])]:
        assert instant(following, "settle_spin", "started_at") < instant(previous, "read_2", "at")
    assert instant(rows[2], "read_1", "at") < instant(rows[0], "read_2", "at")
    assert instant(rows[4], "read_1", "at") < instant(rows[3], "read_2", "at")
    record_property("makespan_s", result["makespan_s"])
    record_property(
        "read_spacing_s", [(instant(r, "read_2", "at") - instant(r, "read_1", "at")).total_seconds() for r in rows]
    )
    assert result["makespan_s"] < reference["makespan_s"] * 0.9
    if arm_placement_s is None and device_factor == 1:
        assert result["makespan_s"] <= 1500


def test_platform_flows_and_physical_steps_disable_retries():
    from w08_five_plates.workflow import five_plates_flow

    for fn in [
        five_plates_flow,
        protocol.run_five_plates,
        protocol.phase_setup,
        protocol.phase_settle,
        protocol.phase_first_reads,
        protocol.phase_quick,
        protocol.phase_second_reads,
    ]:
        assert fn.retries == 0
    for module in (robot, hettich, reader, stx, vspin):
        for name in module.__all__:
            assert getattr(module, name).retries == 0


async def test_uncertain_overlapping_hettich_cycle_stops_dispatch(run_fixture, monkeypatch):
    from unitelabs.sdk.core.error import OutcomeUnknownError

    lab = run_fixture
    spin = hettich.spin_plates
    attempted = []

    async def lose_standstill(*args, **kwargs):
        attempted.append(kwargs["position_1"])
        if kwargs["position_1"] == "P3":
            await lab.clock.delay(25)
            msg = "Hettich standstill"
            raise OutcomeUnknownError(msg)
        return await spin(*args, **kwargs)

    monkeypatch.setattr(hettich, "spin_plates", lose_standstill)
    with pytest.raises(OutcomeUnknownError):
        await lab.run()
    assert attempted == ["P1", "P3"]
    messages = [row.getMessage() for row in lab.caplog.records]
    kinds = [
        json.loads(m.removeprefix("NIGHTSHIFT_EVENT "))["kind"] for m in messages if m.startswith("NIGHTSHIFT_EVENT ")
    ]
    assert "workcell.transfer.started" not in kinds[kinds.index("connection.stale") + 1 :]
    assert not any(message.startswith("RESULT ") for message in messages)
    assert all(event["plate_id"] not in {"P3", "P4"} for event in lab.events("plate.spin.observed"))
