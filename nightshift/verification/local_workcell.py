"""Offline-only verification of retained workflow emissions from a local mock run."""

import hashlib

from nightshift.controller import _structured
from nightshift.evidence.archive import json_bytes

from ._capture_inputs import Audit, MissingObservation
from .capture import RESULT_KEYS
from .workcell_results import check_workcell, command_evidence_gaps
from ._workcell import instant
from .soak import verify_soak_timing


SLUGS = {4: "w05-lights-out", 6: "w07-kinetic-read", 7: "w08-five-plates"}


def _local_rows(records, slug, device_set):
    # The A15 projector checks the reviewed shape and device scope. Its trusted input
    # here is a retained local array; its identity is always the original JSON pointer.
    bindings = _structured.service_roles(records, slug)
    for index, record in enumerate(records):
        projection = _structured.observation(record, device_set, slug, bindings)
        if projection is None:
            continue
        row = dict(projection)
        row.update(row.pop("payload"))
        row.update(sequence=index + 1, log_id=f"#/records/{index}")
        if row["kind"] == "workcell.transfer.completed":
            row["emitted_kind"] = row["kind"]
            row["kind"] = (
                "workcell.transfer.uncertain"
                if row.get("plate_locations", {}).get(row.get("plate_id"), True) is None
                else "plate.location.observed"
            )
            if "receipt" in row:
                row["timestamp"] = row["receipt"]["at"]
        elif row["kind"] == "workcell.transfer.started":
            row["emitted_kind"] = row["kind"]
            row["kind"] = "action.requested"
        yield row


def verify_local_workcell(recording):
    """Report scientific agreement for a recorded local workflow. Never emits a platform report."""
    if (
        recording.get("source") != "local_mock"
        or type(recording.get("level")) is not int
        or recording["level"] not in SLUGS
    ):
        message = "Expected a Level 4, 6 or 7 local_mock workflow recording"
        raise ValueError(message)
    level = recording["level"]
    result = recording.get("result")
    rows = list(_local_rows(recording["records"], SLUGS[level], recording["device_set"]))
    audit = Audit({"reported_result": result, "original_result_line": None}, rows)
    if not isinstance(result, dict):
        audit.note("RESULT", "unverified", "Missing separately retained workflow RESULT")
    else:
        audit.compare("protocol", f"L{level}", [])
        if set(result) != set(RESULT_KEYS[level].split()):
            audit.note("result_keys", "failed", "Unexpected protocol RESULT fields")
        try:
            check_workcell(level, audit)
        except MissingObservation as error:
            audit.note("observations", "unverified", str(error), audit.input_rows)
        except (ValueError, KeyError, TypeError, ArithmeticError, IndexError) as error:
            audit.note("observations", "failed", str(error), audit.input_rows)
    for check in audit.checks:
        check["evidence_paths"] = [f"#/records/{seq - 1}" for seq in check["evidence_sequences"]]
    if "soak" in recording:
        soak = recording["soak"]
        timing = verify_soak_timing(soak)
        for check in timing["checks"]:
            audit.checks.append(
                {
                    **check,
                    "check": "soak." + check["check"],
                    "evidence_paths": [path.replace("#/", "#/soak/", 1) for path in check["evidence_paths"]],
                }
            )
        # Both recordings must describe precisely the same read starts and transfer receipts.
        phase_reads = sorted(audit.events("measurement.observed"), key=lambda r: instant(r["started_at"]))
        same_reads = [instant(r["started_at"]) for r in phase_reads] == [instant(r["at"]) for r in soak["reads"]]
        audit.checks.append(
            {
                "check": "soak.same_reads",
                "verdict": "passed" if same_reads else "failed",
                "evidence_paths": ["#/soak/reads", *[row["log_id"] for row in phase_reads]],
            }
        )
        moves = [r for r in rows if r.get("emitted_kind") == "workcell.transfer.completed"]

        def move_key(row):
            return row["action_id"], row["plate_id"], row["from"], row["to"], instant(row["timestamp"])

        same_moves = sorted(map(move_key, moves)) == sorted(
            move_key(r) for r in soak["transfers"] if r["kind"] == "workcell.transfer.completed"
        )
        audit.checks.append(
            {
                "check": "soak.same_moves",
                "verdict": "passed" if same_moves else "failed",
                "evidence_paths": ["#/soak/transfers", *[row["log_id"] for row in moves]],
            }
        )
    statuses = {c["verdict"] for c in audit.checks}
    return {
        "source": "local_mock",
        "scope": "protocol_result",
        "command_evidence_gaps": command_evidence_gaps(level, rows),
        "level": level,
        "recording_sha256": hashlib.sha256(json_bytes(recording)).hexdigest(),
        "scientific_verdict": "failed"
        if "failed" in statuses
        else "unverified"
        if "unverified" in statuses
        else "passed",
        "checks": audit.checks,
        "recomputed": audit.computed,
    }


def main():
    """Replay a retained local recording, without creating any files."""
    import argparse
    import gzip
    import json
    import sys
    from pathlib import Path

    from ._capture_inputs import parse_json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    args = parser.parse_args()
    data = args.recording.read_bytes()
    recording = parse_json(gzip.decompress(data) if args.recording.suffix == ".gz" else data)
    report = verify_local_workcell(recording) if "records" in recording else verify_soak_timing(recording)
    sys.stdout.write(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
