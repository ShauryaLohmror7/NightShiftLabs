"""Opt-in A08 real-clock run retaining original workflow records for independent replay.

Run explicitly with the w07 source and tests on PYTHONPATH. A08's fixture blocks
the UniteLabs transport and routes Prefect to its in-process fixture.
"""

import asyncio
import json
import os
from pathlib import Path

import pytest

from nightshift.verification.local_workcell import verify_local_workcell

pytest_plugins = ("soak_kinetic_read",)

pytestmark = pytest.mark.skipif(os.environ.get("NIGHTSHIFT_L6_SOAK") != "1", reason="explicit local real-clock soak")


async def test_retained_soak(soak_lab, tmp_path, monkeypatch):
    import soak_kinetic_read as baseline

    timing_path = tmp_path / "timing.json"
    monkeypatch.setenv("NIGHTSHIFT_SOAK_REPORT", str(timing_path))
    await baseline.test_real_elapsed_kinetics(soak_lab, tmp_path, monkeypatch)
    (result,) = soak_lab.results()
    recording = {
        "source": "local_mock",
        "level": 6,
        "device_set": "sim-8",
        "clock": "real UTC and monotonic",
        "records": soak_lab.events(),
        "result": result,
        "soak": json.loads(timing_path.read_bytes()),
    }
    path = Path(os.environ.get("NIGHTSHIFT_A14_RECORDING", tmp_path / "recording.json"))

    def save():
        with path.open("x") as stream:
            json.dump(recording, stream, allow_nan=False)

    await asyncio.to_thread(save)
    assert verify_local_workcell(recording)["scientific_verdict"] == "passed"
