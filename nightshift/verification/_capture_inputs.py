"""Validate A15's linked export projections and select independent observations."""

import json
from datetime import datetime

from nightshift.contracts import ExecutionEvent
from nightshift.evidence.archive import identifier, json_bytes
from shared.library.science import WELLS, validated_readings

from .report import _equal

MISSING = object()


class MissingObservation(ValueError):
    """The exported observations cannot uniquely establish a requested input."""


def parse_json(data):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return obj

    def reject_constant(value):
        raise ValueError(f"Invalid JSON number {value}")

    return json.loads(data, object_pairs_hook=unique, parse_constant=reject_constant)


def capture_timeline(capture):
    if capture.get("schema_version") != "1" or capture.get("source") != "platform":
        raise ValueError("Expected A15 schema v1 platform export")
    if type(capture.get("level")) is not int or capture["level"] not in range(1, 9):
        raise ValueError("Expected an event level 1–8")
    for field in ("platform_run_id", "team_name", "workflow_slug", "device_set"):
        identifier(capture.get(field))
    rows = capture["timeline"]
    if not isinstance(rows, list) or not rows or rows[0].get("kind") != "remote_identity":
        raise ValueError("Missing authenticated receipt in export")
    if rows[0].get("receipt") not in ("started", "attached"):
        raise ValueError("Unknown identity receipt")
    sequence = 0
    logs = set()
    for row in rows:
        seq = row["sequence"]
        if type(seq) is not int or seq <= sequence or (sequence and row["kind"] == "remote_identity"):
            raise ValueError("Invalid timeline identity or sequence")
        sequence = seq
        if row.get("source", "platform") != "platform" or row.get("platform_run_id", capture["platform_run_id"]) != capture["platform_run_id"]:
            raise ValueError("Mixed capture provenance")
        if "log_id" in row:
            if row["log_id"] in logs:
                raise ValueError("Duplicate platform log ID")
            logs.add(row["log_id"])
    statuses = [e["status"] for e in rows if e["kind"] == "run_state"]
    status = statuses[-1] if statuses else None
    terminal = status if status in ("COMPLETED", "FAILED", "CANCELLED", "CRASHED") else None
    if status != capture["workflow_status"] or terminal != capture["terminal_state"]:
        raise ValueError("Capture status conflicts with the timeline")
    results = [e for e in rows if e["kind"] == "reported_result"]
    last = results[-1] if results else {}
    for header, key in (("reported_result", "result"), ("result_sequence", "sequence"), ("original_result_line", "original_line")):
        if not _equal(capture[header], last.get(key)):
            raise ValueError("Capture RESULT index conflicts with its log")
    logs_to_check = results if capture["level"] == 8 else results[-1:]
    for row in logs_to_check:
        line = row.get("original_line")
        result = row.get("result")
        if capture["level"] == 8 and (result is not None or line is not None) and not isinstance(result, dict):
            raise ValueError("Expected a public RESULT object")
        if line is not None and (
            not isinstance(line, str) or not line.startswith("RESULT ") or not _equal(parse_json(line[7:]), result)
        ):
            raise ValueError("Original RESULT log conflicts with its projection")
    return rows


def replay_ids(capture, rows, *, include_metadata=False):
    """Match A15's dense replay to the sparse controller sequence without trusting either projection alone."""
    if "events" not in capture:
        return {}
    ids = {}
    seen = set()
    for cursor, (row, raw) in enumerate(zip(rows, capture["events"], strict=True), 1):
        event = ExecutionEvent.model_validate_json(json_bytes(raw))
        seq = row["sequence"]
        metadata = {"sequence", "kind", "observed_at", "timestamp", "device_id", "action_id", "plate_id"}
        projected = {k: v for k, v in row.items() if k not in metadata}
        if (event.run_id != capture["controller_run_id"] or event.source != "platform"
                or event.plan_version != capture["plan_version"] or event.kind != row["kind"]
                or event.sequence != cursor or event.event_id in seen
                or not _equal(event.payload, {**projected, "controller_sequence": seq})
                or any(getattr(event, k) != row.get(k) for k in ("device_id", "action_id", "plate_id"))
                or event.timestamp != datetime.fromisoformat(row.get("timestamp", row["observed_at"]))):
            raise ValueError("Timeline and replay disagree on observed data or identity")
        seen.add(event.event_id)
        if include_metadata or event.kind not in ("remote_identity", "run_state", "reported_result"):
            ids[seq] = event.event_id
    return ids


class Audit:
    def __init__(self, capture, rows):
        self.device_set = capture.get("device_set")
        self.workflow_slug = capture.get("workflow_slug")
        self.result = capture["reported_result"]
        self.has_original = capture["original_result_line"] is not None
        self.rows = rows
        self.checks = []
        self.computed = {}
        self.input_rows = []
        self.assay_passed = None

    def events(self, kind):
        return [r for r in self.rows if r["kind"] == kind]

    def note(self, name, status, reason, rows=()):
        self.checks.append(dict(check=name, verdict=status, reason=reason,
                                evidence_sequences=sorted({r["sequence"] for r in rows})))

    def compare(self, name, value, rows, *, actual=MISSING):
        self.computed[name] = value
        if actual is MISSING:
            actual = (self.result or {}).get(name, MISSING)
        if actual is MISSING and not self.has_original:
            self.note(name, "unverified", "Field absent from sanitized projection", rows)
            return
        if name == "above_threshold" and isinstance(actual, list) and all(isinstance(w, str) for w in actual):
            # The protocol calls for the wells above threshold and imposes no list ordering.
            same = sorted(value) == sorted(actual)
        else:
            same = _equal(value, actual)
        self.note(name, "passed" if same else "failed",
                  "Agrees with independent observation" if same else "Reported value differs from independent observation",
                  rows)

    def barcode(self, field="barcode", *, compare=True):
        pairs = [(r, r["answers"][field]) for r in self.events("operator_answer_accepted") if field in r["answers"]]
        if field == "barcode":
            pairs.extend((r, r["barcode"]) for r in self.events("operator_barcode"))
        if not pairs:
            raise MissingObservation(f"Missing observed {field}")
        self.input_rows = [r for r, _ in pairs]
        values = {value for _, value in pairs}
        if len(values) != 1 or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError(f"Conflicting or invalid observed {field}")
        barcode = pairs[0][1]
        rows = [r for r, _ in pairs]
        if compare:
            self.compare("plate", barcode, rows)
        return barcode, rows


def _measurement(row, wells):
    p = row
    raw = p.get("readings")
    if "WellIds" in p or "Absorbances" in p:
        ids = p.get("WellIds")
        values = p.get("Absorbances")
        if not isinstance(ids, list) or not isinstance(values, list) or len(set(ids)) != len(ids):
            raise ValueError("Invalid native reader arrays")
        native = dict(zip(ids, values, strict=True))
        if raw is not None and not _equal(raw, native):
            raise ValueError("Conflicting native and normalized observations")
        raw = native
    if raw is None:
        raise MissingObservation("Missing reader well values")
    wavelength = p.get("wavelength_nm", p.get("Wavelength"))
    if wavelength is not None and (wavelength != 492 or p.get("Wavelength", 492) != 492):
        raise ValueError("Measured wavelength differs from 492 nm")
    if "Bandwidth" in p and p["Bandwidth"] != 10:
        raise ValueError("Measured reader bandwidth differs from 10 nm")
    if isinstance(raw, dict) and set(raw) < set(wells):
        raise MissingObservation("Missing required well observations")
    return {"readings": validated_readings(raw, wells), "wavelength_nm": wavelength,
            "at": p.get("read_started_at"), "plate_id": row.get("plate_id"), "row": row}


def measurements(audit, count, wells=WELLS):
    audit.input_rows = audit.events("reader_measurement") + audit.events("instrument.measurement")
    legacy = [_measurement(r, wells) for r in audit.events("reader_measurement")]
    structured = [_measurement(r, wells) for r in audit.events("instrument.measurement")]
    if legacy and structured:
        # The wash workflow can log the same acquisition at the helper and phase boundaries.
        if len(legacy) != 1 or len(structured) != 1 or count != 1:
            raise MissingObservation("Cannot uniquely pair two streams of reader observations")
        if not _equal(legacy[0]["readings"], structured[0]["readings"]):
            raise ValueError("Independent reader logs disagree on the acquired plate")
    observed = structured or legacy
    if count is not None and len(observed) != count:
        raise MissingObservation(f"Expected {count} independent reader acquisitions, found {len(observed)}")
    if any(v["wavelength_nm"] is None for v in observed):
        audit.note("wavelength", "unverified", "Missing observed reader wavelength", [v["row"] for v in observed])
    return observed


def ordered_reads(items):
    if any(not item["at"] for item in items):
        raise MissingObservation("Missing independent read start timestamps")
    dates = [datetime.fromisoformat(item["at"]) for item in items]
    if any(date.utcoffset() is None for date in dates) or len(set(dates)) != len(dates):
        raise ValueError("Read start times must be distinct and timezone-aware")
    return [item for _, item in sorted(zip(dates, items, strict=True), key=lambda pair: pair[0])]
