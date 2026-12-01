"""Opt-in native Prefect run at 30x with the wall-clock soak's command and evidence checks."""

import asyncio
from datetime import UTC, datetime, timedelta
import os
import time
from types import SimpleNamespace

import pytest
from shared.steps import hettich, reader, vspin
from w08_five_plates import clock

import soak_five_plates as soak


@pytest.mark.skipif(os.environ.get("NIGHTSHIFT_L7_SCALED") != "1", reason="opt-in 30x native Prefect timing test")
async def test_scaled_prefect_candidate(tmp_path, monkeypatch):
    origin = datetime.now(UTC)
    start = time.monotonic()

    def elapsed():
        return (time.monotonic() - start) * 30

    def now():
        return origin + timedelta(seconds=elapsed())

    async def sleep(seconds):
        await asyncio.sleep(seconds / 30)

    monkeypatch.setattr(soak, "time", SimpleNamespace(monotonic=elapsed))
    monkeypatch.setattr(soak, "now", now)
    monkeypatch.setattr(soak.RealClock, "delay", staticmethod(sleep))
    monkeypatch.setattr(clock, "now", now)
    monkeypatch.setattr(clock, "asyncio", SimpleNamespace(sleep=sleep))
    for module in (reader, hettich, vspin):
        monkeypatch.setattr(module._helpers, "datetime", SimpleNamespace(now=lambda tz: now()))
    directory = tmp_path / "scaled-local-fixture"
    directory.mkdir()
    await soak.run_native(monkeypatch, tmp_path, directory, reviewed_v5=True)
