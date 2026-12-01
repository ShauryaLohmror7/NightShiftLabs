"""Public observations from the two audit boundaries in w06-manual-read."""

import re
from collections import defaultdict
from datetime import datetime

from ._public_fields import CREDENTIAL_NAME, SECRET

SLUG = "w06-manual-read"
OPERATOR = "manual_read.operator"
CARRIER = "manual_read.carrier"
PREFIXES = {"MANUAL_READ_OPERATOR ": OPERATOR, "MANUAL_READ_CARRIER ": CARRIER}
STEP_FIELDS = {
    "read request": ("barcode", "initials", "read_mode", "lid_removed"),
    "lid": ("lid_removed",),
    "load plate": ("confirmed",),
    "unload plate": ("plate_removed", "spill"),
    "cleaned": ("cleaned",),
}

# audit.utc_now uses datetime.isoformat(). Reject precision that datetime would silently discard.
CLOCK = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")


def project(kind, payload, timestamp):
    clock_fields = ("at",) if kind == CARRIER else ("asked_at", "answered_at")
    for field in clock_fields:
        value = payload.get(field)
        if not isinstance(value, str) or not CLOCK.fullmatch(value) or not timestamp(value):
            return None
    if kind == CARRIER:
        if payload.get("action") in ("extend", "retract"):
            return {"action": payload["action"], "at": payload["at"]}
        return None

    step, raw = payload.get("step"), payload.get("answer")
    if not isinstance(step, str) or step not in STEP_FIELDS or not isinstance(raw, dict):
        return None
    if datetime.fromisoformat(payload["asked_at"]) > datetime.fromisoformat(payload["answered_at"]):
        return None
    answer = {}
    for key in STEP_FIELDS[step]:
        value = raw.get(key)
        if key in ("barcode", "initials"):
            if (
                not isinstance(value, str)
                or not value.strip()
                or not value.isprintable()
                or SECRET.search(value)
                or CREDENTIAL_NAME.search(value)
            ):
                return None
        elif key == "read_mode":
            if value not in ("full plate", "columns 1-6"):
                return None
        elif type(value) is not bool:
            return None
        answer[key] = value
    return {"step": step, "asked_at": payload["asked_at"], "answered_at": payload["answered_at"], "answer": answer}


def link_receipts(timeline, events):
    """Match within this run. Repeated identical responses need equally many distinct, ordered pauses."""
    audits, receipts = defaultdict(list), defaultdict(list)
    steps_by_fields = {frozenset(keys): step for step, keys in STEP_FIELDS.items()}
    for row, event in zip(timeline, events, strict=True):
        if row["kind"] == OPERATOR:
            answer = row.pop("answer")
            del event["payload"]["answer"]
            audits[row["step"]].append((row, event, answer))
        elif row["kind"] == "operator_answer_accepted":
            step = steps_by_fields.get(frozenset(row["answers"]))
            if step:
                receipts[step].append((row, event["event_id"]))
    for step, group in audits.items():
        matches = receipts[step]
        if len(group) != len(matches):
            continue
        group.sort(key=lambda audit: datetime.fromisoformat(audit[0]["asked_at"]))
        intervals = [
            (datetime.fromisoformat(row["asked_at"]), datetime.fromisoformat(row["answered_at"])) for row, _, _ in group
        ]
        if any(
            end > next_start or start == next_start for (start, end), (next_start, _) in zip(intervals, intervals[1:])
        ):
            continue
        for (row, event, answer), (accepted, event_id) in zip(group, matches, strict=True):
            if answer != accepted["answers"]:
                continue
            linked = {"answer": accepted["answers"], "form_id": accepted["form_id"], "accepted_event_id": event_id}
            row.update(linked)
            event["payload"].update(linked)
