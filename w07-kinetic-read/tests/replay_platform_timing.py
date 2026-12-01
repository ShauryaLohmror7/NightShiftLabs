"""Offline cross-level timing replay. All generated times and measurements are local fixtures."""

from collections import defaultdict
from datetime import datetime, timedelta
import json
import logging
import os
from pathlib import Path

import pytest
from shared.steps import reader, robot, vspin
import test_kinetic_read
from w07_kinetic_read import workflow

# The run fixture requests the lab fixture by its original name.
lab = test_kinetic_read.lab
replay_flow = test_kinetic_read.run
EVIDENCE = Path(os.environ.get("A08_CAPTURE_ROOT", Path(__file__).resolve().parents[2] / "evidence/platform"))
CAPTURES = {
    4: "677eaf52-cc75-4313-a14a-605fa9659cdd",
    5: "f8acb75d-1fca-47d5-b3ae-41270bb074f9",
    6: "edc1942e-5927-43ea-91b7-e298d7c5d64a",
    7: "5f456f1c-a68b-4b1b-8200-8b6e7f185e9d",
}


def observations():
    durations = defaultdict(list)
    dispatch = []
    first_reads = {}
    for level, run_id in CAPTURES.items():
        capture = json.loads((EVIDENCE / f"level-{level}" / f"{run_id}.json").read_text())
        assert capture["source"] == "platform" and capture["platform_run_id"] == run_id
        route = None
        retracted = None
        for e in capture["events"]:
            payload = e["payload"]
            kind = e["kind"]
            if kind == "instrument.operation.completed":
                op = payload["operation"]
                durations[op].append(payload["duration_s"])
                if level == 7 and op == "transfer plate":
                    # The receipt timestamp precedes the arm retreat. Use full command duration.
                    assert route is not None
                    durations[route].append(payload["duration_s"])
            if level != 7:
                continue
            if kind == "action.requested":
                route = payload["from"], payload["to"]
            if (
                kind == "workcell.resources.observed"
                and payload.get("resources", {}).get("reader.carrier") == "retracted"
            ):
                retracted = datetime.fromisoformat(e["timestamp"])
            if kind == "plate.read.observed":
                assert retracted is not None
                at = datetime.fromisoformat(payload["at"])
                if payload["read"] == "read_1":
                    first_reads[e["plate_id"]] = at
                    dispatch.append((at - retracted).total_seconds())
                else:
                    # Level 7 waits until first read +540 s after staging. Only use already-staged reads.
                    wait_target = first_reads[e["plate_id"]] + timedelta(seconds=540)
                    if retracted < wait_target:
                        dispatch.append((at - wait_target).total_seconds())
        if level == 7:
            events = {e["sequence"]: e for e in capture["events"]}
    # Measured time from spin completion to the next phase's bucket request. Charge it on every replay call.
    assert events[183]["payload"]["operation"] == "spin balanced buckets" and events[187]["kind"] == "action.requested"
    gap = (
        datetime.fromisoformat(events[187]["timestamp"]) - datetime.fromisoformat(events[183]["timestamp"])
    ).total_seconds()
    return durations, dispatch, gap


@pytest.mark.parametrize("slow_first", [False, True])
async def test_measured_kinetic_schedule(replay_flow, lab, monkeypatch, slow_first):
    durations, dispatch, gap = observations()
    n = 0
    cycles = []
    parks = []
    original_read = workflow.phase_read

    def latency(key):
        # Exercise a shorter prep followed by the envelope of observed maxima. Include orchestration per call.
        samples = durations[key]
        return (min(samples) if (n in (1, 2, 4)) != slow_first else max(samples)) + gap

    def internal(source, dest):
        (plate,) = [p for p, loc in lab.plates.items() if loc == source]
        assert dest not in lab.plates.values()
        lab.plates[plate] = dest

    monkeypatch.setattr(lab, "internal", internal)

    async def carry(device, stations, *args):
        route = tuple(stations)
        # Exact terminal OUT routes were absent in this capture; use the slowest observed arm transfer.
        lab.t += latency(route) if route in durations else max(durations["transfer plate"]) + gap
        return await lab.carry(device, stations, *args)

    def delayed(method, key):
        async def run(*args, **kwargs):
            lab.t += latency(key)
            return await method(*args, **kwargs)

        return run

    monkeypatch.setattr(robot._helpers, "carry", carry)
    monkeypatch.setattr(lab, "load", delayed(lab.load, "load incubator slot"))
    monkeypatch.setattr(lab, "unload", delayed(lab.unload, "unload incubator slot"))
    monkeypatch.setattr(vspin, "load_bucket", delayed(lab.vload, "load bucket from Access2 stage"))
    monkeypatch.setattr(vspin, "unload_bucket", delayed(lab.vunload, "unload bucket onto Access2 stage"))
    for extended, name in ((True, "extend"), (False, "retract")):

        async def carrier(device, extended=extended):
            await lab.carrier(extended)

        monkeypatch.setattr(reader, name + "_carrier", delayed(carrier, name + " carrier"))

    async def spin(device, **settings):
        assert settings["balanced"] and lab.plates == {"P1": "VSPIN_BUCKET_1", "CW": "VSPIN_BUCKET_2"}
        assert (settings["speed_rpm"], settings["duration_s"]) == (1000, 20)
        start = lab.at()
        lab.t += latency("spin balanced buckets")
        return {"started_at": start, "ended_at": lab.at(), "duration_s": 20, "speed_rpm": 1000}

    async def measure(device, wells):
        assert lab.plates["P1"] == "READER" and not lab.carrier_extended and len(wells) == 96
        lab.t += dispatch[(n - 1) % len(dispatch)]
        lab.read_times.append(lab.t)
        elapsed_min = (lab.t - lab.read_times[0]) / 60
        start = lab.at()
        lab.t += latency("read absorbance")
        return {"at": start, "readings": dict.fromkeys(wells, elapsed_min)}

    async def phase(cell, number, first_at, allowances):
        nonlocal n
        n = number
        before = lab.t
        value = await original_read(cell, number, first_at, allowances)
        after = value[2]
        cycles.append((number, allowances["prep_s"], after["prep_s"] - 15 if number > 1 else None, after["dispatch_s"]))
        if number < 5:
            assert lab.plates == {"P1": "STX_C1_L1", "CW": "VSPIN_BUCKET_2"}
            parks.append(lab.t - lab.read_times[-1])
            assert lab.t - before < 330
        return value

    monkeypatch.setattr(vspin, "spin_plates", spin)
    monkeypatch.setattr(reader, "read_absorbance_timed", measure)
    monkeypatch.setattr(workflow, "phase_read", phase)
    await replay_flow()
    starts = [t - lab.read_times[0] for t in lab.read_times]
    assert len(starts) == 5 and all(abs(t - i * 300) <= 30 for i, t in enumerate(starts))
    assert lab.plates == {"P1": "OUT_1", "CW": "OUT_2"} and not lab.carrier_extended
    logging.getLogger(__name__).info(
        json.dumps(
            {
                "source": "local_mock",
                "slow_first": slow_first,
                "offsets_s": starts,
                "cycles": cycles,
                "post_read_store_s": parks,
                "last_read_to_park_s": lab.t - lab.read_times[-1],
                "per_operation_gap_s": gap,
            }
        )
    )
