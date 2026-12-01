"""Read-only replay of A08's compact real-clock local soak artifact."""

import hashlib

from nightshift.evidence.archive import json_bytes

from ._workcell import instant


def verify_soak_timing(recording):
    if recording.get("source") != "local_mock" or recording.get("clock") != "real UTC and monotonic":
        message = "Expected A08's local real-clock soak format"
        raise ValueError(message)
    checks = []

    def check(name, ok, paths):
        checks.append({"check": name, "verdict": "passed" if ok else "failed", "evidence_paths": paths})

    reads = recording["reads"]
    errors = []
    check("five_acquisitions", len(reads) == 5, ["#/reads"])
    for i, read in enumerate(reads):
        utc_elapsed = (instant(read["at"]) - instant(reads[0]["at"])).total_seconds()
        mono_elapsed = read["monotonic_s"] - reads[0]["monotonic_s"]
        target = 300 * i
        errors.append(utc_elapsed - target)
        check(
            f"read_{i + 1}.window",
            read["number"] == i + 1 and abs(utc_elapsed - target) <= 30 and abs(mono_elapsed - target) <= 30,
            ["#/reads/0", f"#/reads/{i}"],
        )

    phases = {r["flow"]: (i, r) for i, r in enumerate(recording["prefect_runs"])}
    names = ("Phase: 02: Mix sample", "Phase: 03: Prewarm Hettich")
    overlap = None
    if all(name in phases for name in names):
        pair = [phases[name] for name in names]
        overlap = (min(instant(r["to"]) for _, r in pair) - max(instant(r["from"]) for _, r in pair)).total_seconds()
        check(
            "native_phase_overlap",
            overlap > 0 and all(r["state"] == "Completed" for _, r in pair),
            [f"#/prefect_runs/{i}" for i, _ in pair],
        )
    else:
        checks.append(dict(check="native_phase_overlap", verdict="unverified", evidence_paths=["#/prefect_runs"]))

    previous = {}
    for i, r in sorted(enumerate(recording["operations"]), key=lambda item: item[1]["start_s"]):
        resource = r["resource"]
        prev = previous.get(resource)
        refs = [f"#/operations/{n}" for n in ([prev[0], i] if prev else [i])]
        valid = r["start_s"] <= r["end_s"] and (not prev or prev[1] <= r["start_s"])
        check(f"{resource}.exclusive_interval", valid, refs)
        previous[resource] = (i, r["end_s"])

    # A08's resource claim around start_for_time spans the shake only, on its monotonic clock.
    shakes = [(i, r) for i, r in enumerate(recording["operations"]) if r["resource"] == "bioshake"]
    shake_elapsed = None
    if len(shakes) == 1:
        i, shake = shakes[0]
        shake_elapsed = shake["end_s"] - shake["start_s"]
        check("shake_elapsed", shake_elapsed >= 60, [f"#/operations/{i}"])
    else:
        checks.append(dict(check="shake_elapsed", verdict="unverified", evidence_paths=["#/operations"]))

    positions = dict(P1="IN_1", CW="IN_2")
    pending, finished = {}, set()
    for i, r in enumerate(recording["transfers"]):
        action = r["action_id"]
        path = f"#/transfers/{i}"
        if r["kind"] == "workcell.transfer.started":
            check("distinct_transfer", action not in pending and action not in finished, [path])
            pending[action] = (path, r)
        elif r["kind"] == "workcell.transfer.completed":
            begin = pending.pop(action, None)
            plate = r["plate_id"]
            ok = (
                begin
                and begin[1]["plate_id"] == plate
                and begin[1]["device_id"] == r["device_id"]
                and instant(begin[1]["timestamp"]) <= instant(r["timestamp"])
                and positions.get(plate) == r["from"]
                and r["to"] not in positions.values()
            )
            check("returned_transfer", bool(ok), ([begin[0]] if begin else []) + [path])
            positions[plate] = r["to"]
            finished.add(action)
        else:
            check("uncertain_transfer", False, [path])
    check("final_inventory", not pending and positions == {"P1": "OUT_1", "CW": "OUT_2"}, ["#/transfers"])
    status = {c["verdict"] for c in checks}
    verdict = "failed" if "failed" in status else "unverified" if "unverified" in status else "passed"
    return {
        "source": "local_mock",
        "scope": "soak_timing_and_transfers",
        "timing_verdict": verdict,
        "scientific_verdict": "failed" if verdict == "failed" else "unverified",
        "recording_sha256": hashlib.sha256(json_bytes(recording)).hexdigest(),
        "read_window_errors_s": errors,
        "native_phase_overlap_s": overlap,
        "completed_moves": len(finished),
        "shake_elapsed_s": shake_elapsed,
        "final_inventory": positions,
        "checks": checks,
        "missing_for_result": ["per-read raw wells", "temperature and spin receipts", "separately retained RESULT"],
    }
