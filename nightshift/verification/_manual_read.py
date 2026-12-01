"""Verify manual-read clocks at the workflow boundaries that produced them."""

import re
from datetime import UTC, datetime

from .report import _equal


OPERATOR_KIND = "manual_read.operator"
CARRIER_KIND = "manual_read.carrier"
STEP_FIELDS = {
    "read request": {"barcode", "initials", "read_mode", "lid_removed"},
    "lid": {"lid_removed"},
    "load plate": {"confirmed"},
    "unload plate": {"plate_removed", "spill"},
    "cleaned": {"cleaned"},
}


def _instant(value):
    # datetime.fromisoformat silently truncates fractional digits beyond microseconds.
    if re.search(r"[.,]\d{6}\d*[1-9]\d*(?:Z|[+-]|$)", value):
        raise ValueError("Sub-microsecond instant cannot match the workflow clock")
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("A workflow clock lacks its timezone")
    return instant.astimezone(UTC).isoformat(timespec="microseconds")


def _reported(audit, field, clocks):
    # Normalize only timestamp notation. Preserve array order, precision and every other RESULT field.
    observed = audit.result.get(field)
    if not isinstance(observed, list):
        return observed
    try:
        return [{**record, **{key: _instant(record[key]) for key in clocks}} for record in observed]
    except (ValueError, KeyError, TypeError, OverflowError):
        return observed


def _step_names(accepted):
    """Determine completed pause sequence from accepted form shapes and decisions alone."""
    names = []
    next_step = "read request"
    spill = False
    for row in accepted:
        answer = row["answers"]
        if next_step is None or answer.keys() != STEP_FIELDS[next_step]:
            return None
        names.append(next_step)
        if next_step in ("read request", "lid"):
            if answer["lid_removed"]:
                next_step = "load plate"
            else:
                next_step = None if len(names) == 3 else "lid"
        elif next_step == "load plate":
            if answer["confirmed"] is not True:
                return None
            next_step = "unload plate"
        elif next_step == "unload plate":
            spill |= answer["spill"]
            if answer["plate_removed"]:
                next_step = "cleaned" if spill else None
            elif names.count("unload plate") == 3:
                return None
        elif answer["cleaned"]:
            next_step = None
        elif names.count("cleaned") == 3:
            return None
    return names if next_step is None else None


def check_operator_steps(audit, accepted):
    rows = audit.events(OPERATOR_KIND)
    expected_names = _step_names(accepted)
    required = {"log_id", "step", "asked_at", "answered_at", "answer"}
    if (not rows or len(rows) != len(accepted) or expected_names is None
            or any(not required <= row.keys() for row in rows)):
        audit.note("operator_steps", "unverified",
                   "Need a workflow pause record for each accepted form on the completed branch", rows + accepted)
        return
    try:
        records = [dict(step=r["step"], answer=r["answer"], asked_at=_instant(r["asked_at"]),
                        answered_at=_instant(r["answered_at"])) for r in rows]
    except (ValueError, TypeError, OverflowError):
        audit.note("operator_steps", "failed", "Invalid workflow pause timestamp", rows)
        return
    records.sort(key=lambda r: r["asked_at"])
    for i, record in enumerate(records):
        if (record["asked_at"] > record["answered_at"]
                or (i and records[i - 1]["answered_at"] > record["asked_at"])
                or record["step"] != expected_names[i] or not _equal(record["answer"], accepted[i]["answers"])):
            audit.note("operator_steps", "failed", "Workflow pause order, interval or answer conflicts with accepted forms",
                       rows + accepted)
            return
    audit.compare("operator_steps", records, rows + accepted,
                  actual=_reported(audit, "operator_steps", ("asked_at", "answered_at")))


def check_carrier(audit, stopped):
    rows = audit.events(CARRIER_KIND)
    if stopped:
        movements = [row for row in audit.events("instrument.operation.completed")
                     if row.get("operation") in ("extend carrier", "retract carrier")]
        extended = [row for row in audit.events("workcell.resources.observed")
                    if row.get("resources", {}).get("reader.carrier") == "extended"]
        if rows or movements or extended:
            audit.note("carrier", "failed", "Observed carrier activity on the lid-stop branch", rows + movements + extended)
        return
    if len(rows) != 4:
        audit.note("carrier", "unverified" if len(rows) < 4 else "failed",
                   f"Expected four workflow carrier returns, found {len(rows)}", rows)
        return
    if any(not {"action", "at", "log_id"} <= row.keys() for row in rows):
        audit.note("carrier", "unverified", "Returned-command fields or source log ID unavailable", rows)
        return
    try:
        records = [dict(action=r["action"], at=_instant(r["at"])) for r in rows]
    except (ValueError, TypeError, OverflowError):
        audit.note("carrier", "failed", "Invalid workflow command-return timestamp", rows)
        return
    records.sort(key=lambda r: r["at"])
    if [r["action"] for r in records] != ["extend", "retract", "extend", "retract"]:
        audit.note("carrier", "failed", "Workflow carrier returns conflict with loading and unloading order", rows)
        return
    audit.compare("carrier", records, rows, actual=_reported(audit, "carrier", ("at",)))
    audit.compare("carrier_retracted", records[-1]["action"] == "retract", rows)

    # Pause bounds and carrier returns originate on the same workflow clock.
    steps = audit.computed.get("operator_steps")
    if steps:
        load = next(s for s in steps if s["step"] == "load plate")
        unload = next(s for s in steps if s["step"] == "unload plate")
        lid = steps[steps.index(load) - 1]
        if not (lid["answered_at"] <= records[0]["at"] <= load["asked_at"]
                and load["answered_at"] <= records[1]["at"]
                and records[2]["at"] <= unload["asked_at"]
                and steps[-1]["answered_at"] <= records[3]["at"]):
            audit.note("carrier", "failed", "Returned command occurred outside its workflow handoff",
                       rows + audit.events(OPERATOR_KIND))
