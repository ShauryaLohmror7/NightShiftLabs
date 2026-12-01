"""Offline scientific verification of a trusted A15 export. No controller connection."""

from __future__ import annotations

import hashlib
import json

from nightshift.contracts import ExperimentResult
from nightshift.evidence import ArtifactArchive
from nightshift.evidence.archive import json_bytes
from shared.library.science import WELLS, plate_mean, wash_result

from ._capture_inputs import Audit, MissingObservation, capture_timeline, measurements, parse_json, replay_ids
from .advanced import check_advanced
from .workcell_results import command_evidence_gaps, partial_workcell

# Top-level RESULT declarations in challenges/level-{1..7}-*.md. Manual read also has a lid-stop shape.
RESULT_KEYS = {
    1: "protocol plate wavelength_nm readings mean above_threshold passed",
    2: "protocol plate weighings spin wavelength_nm readings mean",
    3: "protocol plate raw read_difference_pct used blank fit samples",
    4: "protocol plate history readings mean",
    5: "protocol plate initials read_mode wavelength_nm readings mean operator_steps spill carrier carrier_retracted",
    6: "protocol plate prewarm mix settle_spin reads rates mean_rate history",
    7: "protocol plates started_at ended_at makespan_s history",
}


def _wash(audit):
    try:
        barcode, _ = audit.barcode()
    except MissingObservation as error:
        audit.note("plate", "unverified", str(error))
        barcode = None
    read, = measurements(audit, 1)
    rows = [read["row"]]
    # The barcode and wavelength do not affect the numerical calculation. Verify them independently.
    values = read["readings"]
    if barcode and read["wavelength_nm"] is not None:
        expected = wash_result(barcode, values, 0.005, read["wavelength_nm"])
    else:
        above = [w for w in WELLS if values[w] > 0.005]
        expected = dict(readings=values, mean=plate_mean(values), above_threshold=above, passed=not above)
    for field in ("readings", "mean", "above_threshold", "passed"):
        audit.compare(field, expected[field], rows)
    audit.assay_passed = expected["passed"] if read["wavelength_nm"] is not None else None
    if read["wavelength_nm"] is not None:
        audit.compare("wavelength_nm", read["wavelength_nm"], rows)


def verify_capture(capture: dict) -> dict:
    """Compare one sanitized export against independent observations, preserving the original capture."""
    # Snapshot before checking so the returned evidence binding and numerical inputs agree.
    encoded = json_bytes(capture)
    capture = parse_json(encoded)
    rows = capture_timeline(capture)
    event_ids = replay_ids(capture, rows)
    level = capture["level"]
    audit = Audit(capture, rows)
    result_logs = audit.events("reported_result")
    if not isinstance(audit.result, dict):
        audit.note("RESULT", "unverified", "Missing reported RESULT")
        if level in (4, 6, 7):
            try:
                partial_workcell(level, audit)
            except (ValueError, KeyError, TypeError, ArithmeticError, IndexError) as error:
                audit.note("observations", "unverified", f"Incomplete partial capture: {error}", audit.input_rows)
    else:
        if len(result_logs) != 1:
            audit.note("RESULT", "failed", "Multiple distinct RESULT logs", result_logs)
        if capture["original_result_line"] is None:
            audit.note("original_result_line", "unverified", "Only the sanitized RESULT projection is available", result_logs)
        audit.compare("protocol", f"L{level}", [rows[0]])
        keys = set(RESULT_KEYS[level].split())
        if level == 5 and audit.result.get("stopped") == "lid":
            keys.add("stopped")
        if audit.has_original and set(audit.result) != keys:
            audit.note("result_keys", "failed", "Unexpected or missing protocol RESULT keys", result_logs)
        try:
            if level == 1:
                _wash(audit)
            else:
                check_advanced(level, audit)
        except MissingObservation as error:
            audit.note("observations", "unverified", str(error), audit.input_rows)
        except (ValueError, ArithmeticError, TypeError, KeyError, IndexError, AttributeError) as error:
            audit.note("observations", "failed", f"Invalid or inconsistent scientific inputs: {error}", audit.input_rows)
    if capture["terminal_state"] != "COMPLETED":
        audit.note("terminal_state", "unverified", "Missing a completed platform run", audit.events("run_state")[-1:])
    statuses = {check["verdict"] for check in audit.checks}
    verdict = "failed" if "failed" in statuses else "unverified" if "unverified" in statuses else "passed"
    evidence = {}
    for check in audit.checks:
        ids = [event_ids[seq] for seq in check["evidence_sequences"] if seq in event_ids]
        check["event_ids"] = ids
        if ids:
            evidence.setdefault(check["check"], []).extend(i for i in ids if i not in evidence[check["check"]])
    wire_report = None
    terminal = capture["terminal_state"]
    if "events" in capture and terminal:
        wire_report = ExperimentResult(
            experiment_id=capture["experiment_id"], run_id=capture["controller_run_id"],
            plan_version=capture["plan_version"], source="platform",
            run_status={"COMPLETED": "completed", "CANCELLED": "stopped"}.get(terminal, "failed"),
            verification=verdict if evidence else "unverified", result=capture["reported_result"] or {},
            evidence_by_requirement={k: tuple(v) for k,v in evidence.items()},
        ).model_dump(mode="json")
    # Match the A15 binder's canonical JSON digest, including its default ASCII escaping.
    basis = json.dumps(capture, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return {
        "schema_version": "1",
        "verifier": "nightshift.capture.v1",
        "scope": "protocol_result",
        **({"command_evidence_gaps": command_evidence_gaps(level, rows)} if level in (4, 6, 7) else {}),
        "platform_run_id": capture["platform_run_id"],
        "source": "platform",
        "level": level,
        "capture_sha256": hashlib.sha256(basis).hexdigest(),
        "result_sequence": capture["result_sequence"],
        "terminal_state": terminal,
        "scientific_verdict": verdict,
        "assay_passed": audit.assay_passed,
        "recomputed": audit.computed,
        "checks": audit.checks,
        "experiment_result": wire_report,
    }


def verify_platform_capture(capture: dict) -> ExperimentResult:
    """Return A15's canonical verification-report object for an enriched terminal export."""
    data = verify_capture(capture)["experiment_result"]
    if data is None:
        raise MissingObservation("Canonical report needs a terminal export with stable events and controller identity")
    return ExperimentResult.model_validate_json(json_bytes(data))


def record_capture_verification(capture: dict, archive: ArtifactArchive) -> dict:
    """Append the exact canonical capture and its independent verdict together in one immutable record."""
    snapshot = parse_json(json_bytes(capture))
    report = verify_capture(snapshot)
    receipt = archive.record(report["platform_run_id"], "scientific.verification", {"capture": snapshot, "report": report},
                             source="platform")
    return {"report": report, "receipt": receipt}
