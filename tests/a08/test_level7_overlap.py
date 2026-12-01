"""Independent, chronological replay of reservations, device interlocks and protocol limits."""

from collections import defaultdict
from copy import deepcopy
import os
from pathlib import Path

import pytest

from level7_overlap import Schedule, capture

CAPTURE = Path(
    os.environ.get(
        "A08_L7_CAPTURE",
        Path(__file__).resolve().parents[2] / "evidence/platform/level-7/5f456f1c-a68b-4b1b-8200-8b6e7f185e9d.json",
    )
)


def validate(rows):
    loc = {f"P{i}": f"STX_C1_L{i}" for i in range(1, 6)} | {"CW": "IN_1"}
    initial = loc.copy()
    routes = {p: [pos] for p, pos in loc.items()}
    active, pairs, spins, reads = {}, defaultdict(list), {}, defaultdict(dict)
    door, extended, warm = None, False, False
    initialized = set()
    done_moves = 0
    instrument = {}
    for dev, names in {
        "hettich": (
            "expose rotor position",
            "close rotor door",
            "configure and spin to standstill",
            "prewarm and observe temperature",
        ),
        "vspin": ("initialize centrifuge and Access2", "home rotor", "spin balanced buckets"),
        "robot": ("home PF400",),
        "reader": ("extend carrier", "retract carrier", "read absorbance"),
        "stx": ("initialize incubator", "set CO2"),
    }.items():
        instrument.update(dict.fromkeys(names, dev))
    endpoints = []
    for i, r in enumerate(rows):
        assert r["end"] > r["start"]
        endpoints += [(r["start"], 1, i), (r["end"], 0, i)]
    for t, starting, i in sorted(endpoints):
        r = rows[i]
        op = r["op"]
        claims = set(r["claims"])
        p = r.get("p")
        if starting:
            if op in instrument:
                assert instrument[op] in claims
            if op == "prewarm and observe temperature":
                assert r["target_c"] == 37 and r["required_observed_min_c"] == 36.5
            if op == "set CO2":
                assert r["target_percent"] == 5 and "initialize incubator" in initialized
            if op == "home rotor":
                assert "initialize centrifuge and Access2" in initialized
            assert all(claims.isdisjoint(resources) for resources in active.values()), "resource overlap"
            active[i] = claims
            if "src" in r:
                src, dst = r["src"], r["dst"]
                assert {src, dst} <= claims and loc[p] == src and dst not in loc.values(), "occupancy"
                for pos in (src, dst):
                    if pos.startswith("HETTICH_"):
                        assert "hettich" in claims and door == int(pos[-1])
                    if pos == "READER":
                        assert "reader" in claims and extended
                    if pos.startswith("VSPIN_"):
                        assert "vspin" in claims and "home rotor" in initialized
                    if pos.startswith("STX_"):
                        assert "stx" in claims and "set CO2" in initialized
                if op == "transfer plate":
                    assert "robot" in claims and "home PF400" in initialized
                if op in ("load incubator slot", "unload incubator slot"):
                    assert "STX_TRANSFER" in (src, dst)
                if op in ("load bucket from Access2 stage", "unload bucket onto Access2 stage"):
                    assert "VSPIN_LOADER" in (src, dst)
            elif op == "expose rotor position":
                assert door is None
            elif op == "close rotor door":
                assert door is not None
            elif op == "extend carrier":
                assert not extended
            elif op == "retract carrier":
                assert extended
            elif op in ("configure and spin to standstill", "spin balanced buckets"):
                pair = tuple(r["pair"])
                assert pair in (("P1", "P2"), ("P3", "P4"), ("P5", "CW"))
                hettich = op.startswith("configure")
                if hettich:
                    assert warm and door is None
                    assert (r["runtime_s"], r["target_rcf"], r["target_speed"], r["time_at_speed"], r["rcf_mode"]) == (
                        60,
                        300,
                        1600,
                        True,
                        True,
                    )
                    assert (r["ramp"], r["brake"], r["brake_cutoff_speed"]) == (9, 9, 50)
                else:
                    assert "home rotor" in initialized and (r["runtime_s"], r["speed_rpm"]) == (20, 1000)
                base = "HETTICH_POSITION_" if hettich else "VSPIN_BUCKET_"
                assert all(loc[plate] == f"{base}{j}" for j, plate in enumerate(pair, 1))
                if not hettich:
                    assert all(1 in reads[plate] for plate in pair if plate != "CW")
                pairs[op].append(pair)
            elif op == "read absorbance":
                n = r["read"]
                assert loc[p] == "READER" and not extended and r["wells"] == 96 and r["nm"] == 492
                assert n not in reads[p] and (p, n) in spins
                if n == 1:
                    assert 0 <= t - spins[p, 1] <= 300
                else:
                    assert 540 <= t - reads[p][1] <= 660 and spins[p, 2] <= t
                reads[p][n] = t
            continue
        del active[i]
        if "src" in r:
            loc[p] = r["dst"]
            routes[p].append(loc[p])
            done_moves += 1
        elif op == "expose rotor position":
            door = r["position"]
        elif op == "close rotor door":
            door = None
        elif op == "retract carrier":
            extended = False
        elif op == "extend carrier":
            extended = True
        elif op == "prewarm and observe temperature":
            warm = True
        elif op in ("configure and spin to standstill", "spin balanced buckets"):
            n = 1 if op.startswith("configure") else 2
            for plate in r["pair"]:
                spins[plate, n] = t
            if n == 1:
                warm = False
        else:
            initialized.add(op)
    assert done_moves == 65 and loc == initial and not active and door is None and not extended
    assert len(pairs) == 2 and all(len(g) == len(set(g)) == 3 for g in pairs.values())
    for i in range(1, 6):
        p = f"P{i}"
        pos = str(1 if i % 2 else 2)
        s = initial[p]
        assert routes[p] == [
            s,
            "STX_TRANSFER",
            "HETTICH_POSITION_" + pos,
            "READER",
            "STX_TRANSFER",
            s,
            "STX_TRANSFER",
            "VSPIN_LOADER",
            "VSPIN_BUCKET_" + pos,
            "VSPIN_LOADER",
            "READER",
            "STX_TRANSFER",
            s,
        ]
        assert reads[p].keys() == {1, 2}
    assert routes["CW"] == ["IN_1", "HETTICH_POSITION_2", "VSPIN_LOADER", "VSPIN_BUCKET_2", "VSPIN_LOADER", "IN_1"]
    waits = {p: round(v[2] - v[1], 3) for p, v in reads.items()}
    last_move = max(r["end"] for r in rows if "dst" in r)
    return {
        "makespan_s": round(last_move - min(r["start"] for r in rows), 3),
        "moves": done_moves,
        "wells_per_read": 96,
        "reads": {p: {str(n): round(v, 3) for n, v in obs.items()} for p, obs in reads.items()},
        "second_intervals_s": waits,
        "min_early_slack_s": min(waits.values()) - 540,
        "min_late_slack_s": 660 - max(waits.values()),
        "min_first_read_deadline_slack_s": min(300 - (reads[p][1] - spins[p, 1]) for p in reads),
        "final_locations": loc,
    }


@pytest.mark.parametrize("mode", ["nominal", "bound", "stress"])
def test_candidate(mode):
    profile, samples = capture(CAPTURE)
    result = validate(Schedule(profile, samples, mode).build())
    assert result["min_early_slack_s"] >= 19 and result["min_late_slack_s"] >= 20


def test_rejects_resource_contention():
    profile, samples = capture(CAPTURE)
    trace = Schedule(profile, samples, "nominal").build()
    duplicate = deepcopy(next(r for r in trace if r["op"] == "transfer plate"))
    with pytest.raises(AssertionError, match="resource overlap"):
        validate([*trace, duplicate])


def test_mixed_jitter():
    profile, samples = capture(CAPTURE)
    for seed in range(500):
        checked = validate(Schedule(profile, samples, "jitter", seed).build())
        assert checked["min_late_slack_s"] >= 20 and checked["min_early_slack_s"] >= 19


def test_rejects_missed_deadline():
    profile, samples = capture(CAPTURE)
    trace = Schedule(profile, samples, "nominal").build()
    # Shift the entire last read and its handling, preserving its resource ordering.
    read = next(r for r in trace if r["op"] == "read absorbance" and r["p"] == "P5" and r["read"] == 2)
    boundary = read["start"]
    for row in trace:
        if row["start"] >= boundary:
            row["start"] += 150
            row["end"] += 150
    with pytest.raises(AssertionError):
        validate(trace)


def export(input_path, output_path):
    import json
    from statistics import median

    profile, samples = capture(input_path)
    scenarios = {}
    for mode in ("nominal", "bound", "stress"):
        rows = Schedule(profile, samples, mode).build()
        scenarios[mode] = {"validation": validate(rows), "trace": rows}
    draws = [validate(Schedule(profile, samples, "jitter", seed).build()) for seed in range(500)]
    times = sorted(r["makespan_s"] for r in draws)
    jitter = {
        "seeds": "0..499",
        "min_s": times[0],
        "median_s": median(times),
        "p95_nearest_rank_s": times[474],
        "max_s": times[-1],
        "min_early_slack_s": min(r["min_early_slack_s"] for r in draws),
        "min_late_slack_s": min(r["min_late_slack_s"] for r in draws),
        "min_first_read_deadline_slack_s": min(r["min_first_read_deadline_slack_s"] for r in draws),
    }
    output = {
        "source": "local_model",
        "units": "seconds relative to first device command",
        "baseline": profile,
        "candidate": scenarios,
        "mixed_jitter": jitter,
    }
    Path(output_path).write_text(json.dumps(output, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    import sys

    export(*sys.argv[1:])
