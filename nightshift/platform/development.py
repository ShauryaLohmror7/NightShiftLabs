"""Read the A01 development register independently of A15 platform captures."""

import json
from datetime import datetime, timedelta
from pathlib import Path

from nightshift.storage._data import check_content


STAGES = {
    "not_started", "generating", "validating", "repairing", "ready", "executing",
    "awaiting_operator", "completed", "verified", "failed",
}


def development_status(root: Path, level: int) -> tuple[dict | None, bool]:
    """Return (published status, unreadable); preserve missing evidence as unknown."""
    path = root / "evidence" / "development" / f"level-{level}" / "status.json"
    try:
        if path.resolve() != root.resolve() / path.relative_to(root):
            raise ValueError("Invalid register path")
        record = json.loads(path.read_bytes())
        if not isinstance(record, dict) or type(record.get("level")) is not int or record["level"] != level:
            raise ValueError("Invalid level")
        current = _entry(record)
        public = {"level": level, **current}
        if "history" in record or "revision" in record:
            history = [_entry(entry) for entry in record["history"]]
            if (not history or history[-1] != current
                    or any(entry.get("revision") != i for i, entry in enumerate(history, 1))):
                raise ValueError("Development revision history disagrees with current entry")
            public["history"] = history
        check_content(public)
        return public, False
    except FileNotFoundError:
        return None, False
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, RecursionError):
        return None, True


def _entry(record: dict) -> dict:
    if not isinstance(record, dict) or record["stage"] not in STAGES:
        raise ValueError("Invalid stage")
    fields = {key: record[key] for key in ("stage", "source", "updated_at", "reason", "evidence_refs")}
    if any(not isinstance(fields[k], str) or not fields[k].strip() for k in ("source", "updated_at", "reason")):
        raise ValueError("Invalid development record")
    if datetime.fromisoformat(fields["updated_at"]).utcoffset() != timedelta(0):
        raise ValueError("Expected UTC timestamp")
    refs = fields["evidence_refs"]
    if not isinstance(refs, list) or not all(isinstance(s, str) and s.strip() for s in refs):
        raise ValueError("Invalid references")
    if "revision" in record:
        if type(record["revision"]) is not int or record["revision"] < 1:
            raise ValueError("Invalid revision")
        remote_id = record.get("platform_run_id")
        if remote_id is not None and not isinstance(remote_id, str):
            raise ValueError("Invalid run ID")
        fields.update(revision=record["revision"], platform_run_id=remote_id)
    return fields
