"""Reproduce the two-clock boundary observed in the 2026-12-01 local soak."""

from datetime import datetime, timedelta

from shared.steps import reader
from w08_five_plates import clock


async def test_second_read_survives_observed_clock_difference(run_fixture, monkeypatch):
    lab = run_fixture
    elapsed_clock = lab.clock.now

    def wall_now():
        # Model the measured net difference without assuming when or how the host adjusted UTC.
        offset_us = 67_532 if lab.read_count.get("P2") else 0
        return elapsed_clock() + timedelta(microseconds=offset_us)

    monkeypatch.setattr(lab.clock, "now", wall_now)
    monkeypatch.setattr(clock, "now", wall_now)
    read = reader._helpers.measure
    p2_starts = []

    async def record_start(*args):
        if lab.occupied("READER") == "P2":
            if p2_starts:
                # Match P2's observed 3.369 ms of slack at the original 540 s target.
                lab.clock.advance(0.003369)
            p2_starts.append(elapsed_clock())
        return await read(*args)

    monkeypatch.setattr(reader._helpers, "measure", record_start)
    result = await lab.run()
    plate = next(row for row in result["plates"] if row["plate"] == "P2")
    utc_spacing = datetime.fromisoformat(plate["read_2"]["at"]) - datetime.fromisoformat(plate["read_1"]["at"])
    first, second = p2_starts
    elapsed_spacing = second - first
    assert utc_spacing - elapsed_spacing == timedelta(microseconds=67_532)
    assert 540 <= utc_spacing.total_seconds() <= 660
    assert 540 <= elapsed_spacing.total_seconds() <= 660


async def test_soak_verifies_the_persisted_clock_sample(tmp_path, monkeypatch):
    import json
    from unittest.mock import AsyncMock

    from conftest import Lab
    from soak_five_plates import RecordingLab

    lab = RecordingLab(tmp_path)
    lab.locations["P2"] = "READER"
    monkeypatch.setattr(Lab, "measure", AsyncMock(return_value={}))
    await lab.measure()
    sample = json.loads((tmp_path / "journal.jsonl").read_text())
    assert sample["kind"] == "fixture.read.started" and sample["number"] == 1
    assert lab.sample_times == [("P2", sample["at"], sample["elapsed_s"])]
