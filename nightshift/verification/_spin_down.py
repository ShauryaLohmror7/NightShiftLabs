"""Verify the L2 balance decision and submitted Hettich command from A15 observations."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from .report import _equal

SPIN = "hettich.spin.completed"
SPIN_OP = "configure and spin to standstill"
ACK_OP = "acknowledge rotor cycle limit"

# Level 2 procedure 3, with the SBS_300_R radius documented in DEVICES.md.
REQUIRED_SETTINGS = {
    "rcf_mode": True,
    "target_rcf": 1000,
    "target_speed": 2930,
    "radius": 104,
    "runtime": 120,
    "time_at_speed": True,
    "ramp": 9,
    "brake": 9,
    "brake_cutoff_speed": 50,
}


def check_spin(audit):
    receipts = audit.events(SPIN)
    operations = [
        r
        for r in audit.rows
        if r["kind"].startswith("instrument.operation.") and r.get("operation") in (SPIN_OP, ACK_OP)
    ]
    if not receipts:
        audit.note("spin", "unverified", "Missing submitted Hettich settings and returned start path", operations)
        return
    if len(receipts) != 1:
        audit.note("spin", "failed", "Multiple completions for one prescribed spin", receipts)
        return
    from nightshift.controller import _structured as wire

    (row,) = receipts
    envelope = {k: row[k] for k in ("kind", "device_id", "action_id", "plate_id", "timestamp") if k in row}
    envelope["payload"] = {k: row[k] for k in ("attempts", "acknowledgement") if k in row}
    record = wire.observation(envelope, audit.device_set, audit.workflow_slug)
    if record is None or not wire.safe_id(row.get("log_id")):
        audit.note("spin", "failed", "Invalid workflow, device, log identity or returned spin sequence", receipts)
        return

    attempts = record["payload"]["attempts"]
    ack = record["payload"]["acknowledgement"]
    audit.computed["spin_attempts"] = attempts
    audit.computed["spin_acknowledgement"] = ack
    for i, attempt in enumerate(attempts, 1):
        wrong = [k for k, v in REQUIRED_SETTINGS.items() if not _equal(attempt["settings"][k], v)]
        audit.note(
            f"spin.attempt_{i}.settings",
            "failed" if wrong else "passed",
            "Incorrect submitted settings: " + ", ".join(wrong) if wrong else "All prescribed settings submitted",
            receipts,
        )
    sent = attempts[-1]["settings"]
    audit.compare(
        "spin",
        {
            "rcf": sent["target_rcf"],
            "runtime_s": sent["runtime"],
            "ramp": sent["ramp"],
            "brake": sent["brake"],
            "time_at_speed": sent["time_at_speed"],
            "brake_cutoff_speed": sent["brake_cutoff_speed"],
            "max_cycles_acknowledged": ack is not None,
        },
        receipts,
    )
    # Generic helper logs may be absent. Visible operations cannot exceed the closed receipt's path.
    permitted = {(SPIN_OP, "started"): len(attempts), (SPIN_OP, "completed"): 1}
    if ack is not None:
        permitted.update({(SPIN_OP, "interrupted"): 1, (ACK_OP, "started"): 1, (ACK_OP, "completed"): 1})
    observed = defaultdict(list)
    for event in operations:
        observed[event["operation"], event["kind"].removeprefix("instrument.operation.")].append(event)
    for (operation, outcome), events in observed.items():
        if len(events) > permitted.get((operation, outcome), 0):
            audit.note("spin.path", "failed", f"Conflicting {operation} {outcome} observations", [row, *events])

    # These are workflow-side UTC timestamps. Controller ingestion can be delayed.
    for read in audit.events("instrument.measurement"):
        if read.get("read_started_at") and datetime.fromisoformat(read["read_started_at"]) < datetime.fromisoformat(
            row["timestamp"]
        ):
            audit.note("spin.read_order", "failed", "Reader acquisition began before standstill", [row, read])


def expects_read_after_balance(audit):
    """Check the accepted weighing sequence and the RESULT fields of a balance stop."""
    keys = ("sample_plate_g", "counterweight_g")
    masses = [r for r in audit.events("operator_answer_accepted") if any(k in r["answers"] for k in keys)]
    if not masses or any(not all(k in r["answers"] for k in keys) for r in masses):
        audit.note("weighings", "unverified", "Missing paired accepted weights", masses)
        return True  # Available command and measurement evidence can still be checked.

    pairs = [{k: r["answers"][k] for k in keys} for r in masses]
    audit.compare("weighings", pairs, masses)
    if any(type(x) not in (int, float) or x <= 0 for pair in pairs for x in pair.values()):
        audit.note("balance", "failed", "Invalid observed mass", masses)
        return False

    differences = [abs(Decimal(str(p["sample_plate_g"])) - Decimal(str(p["counterweight_g"]))) for p in pairs]
    if len(pairs) > 3 or any(d <= 2 for d in differences[:-1]):
        audit.note("balance", "failed", "Weighing sequence continued past its decision", masses)
        return False
    if differences[-1] <= 2:
        audit.note("balance", "passed", "Final accepted masses are within 2 g", masses)
        return True
    if len(pairs) < 3:
        if _equal(audit.result.get("weighings"), pairs):
            audit.note("balance", "failed", "Reported weighings end before an allowed balance decision", masses)
        else:
            audit.note("balance", "unverified", "Missing next weigh-in or balance decision", masses)
        return True

    for key, value in (("spin", None), ("readings", {}), ("mean", None), ("wavelength_nm", 492)):
        audit.compare(key, value, masses)
    forbidden = [
        r
        for r in audit.rows
        if r["kind"] in (SPIN, "reader_measurement", "instrument.measurement")
        or (
            r["kind"].startswith("instrument.operation.") and r.get("operation") in (SPIN_OP, ACK_OP, "read absorbance")
        )
    ]
    if forbidden:
        audit.note("stop", "failed", "Spin or read observed despite three failed weighings", masses + forbidden)
    return False
