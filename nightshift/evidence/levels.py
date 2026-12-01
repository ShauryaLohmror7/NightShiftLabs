"""Persistent level stages and their evidence references. A register is one atomic JSON document per level."""
from pathlib import Path
import json

from .archive import SOURCES, atomic, identifier, json_bytes, locked, utc_now

STAGES = {"not_started", "generating", "validating", "repairing", "ready", "executing",
          "awaiting_operator", "completed", "verified", "failed"}
LIVE = {"executing", "awaiting_operator", "completed", "verified"}


class LevelRegister:
    def __init__(self, root: Path | str):
        self.root = Path(root)

    def get(self, level: int):
        return json.loads(self._path(level).read_bytes())

    def _path(self, level):
        if type(level) is not int or not 1 <= level <= 8:
            raise ValueError("Level must be 1 through 8")
        return self.root / "development" / f"level-{level}" / "status.json"

    def update(self, level: int, stage: str, *, source: str, reason: str, evidence_refs=(),
               platform_run_id: str | None = None, expected_revision: int | None = None):
        path = self._path(level)
        if stage not in STAGES or source not in SOURCES or not reason.strip():
            raise ValueError("Invalid stage, source or reason")
        refs = list(evidence_refs)
        if any(not isinstance(ref, str) or not ref.strip() for ref in refs):
            raise ValueError("Each evidence reference needs a stable identifier")
        if stage != "not_started" and not refs:
            raise ValueError("A stage change requires evidence")
        if stage in LIVE:
            if source != "platform" or not platform_run_id:
                raise ValueError("A live stage requires a platform capture")
            capture = self.root / "platform" / f"level-{level}" / (identifier(platform_run_id) + ".json")
            record = json.loads(capture.read_bytes())
            statuses = {"executing": {"running","scheduled","pending","queued"}, "awaiting_operator": {"awaiting_input","awaiting_operator","paused"},
                        "completed": {"completed"}, "verified": {"completed"}}
            observed = str(record.get("workflow_status", record.get("status", ""))).lower()
            if ((record.get("level"), record.get("source"), record.get("platform_run_id")) != (level, source, platform_run_id)
                    or observed not in statuses[stage]):
                raise ValueError("Capture does not substantiate requested stage")
            if stage in {"completed", "verified"} and not isinstance(record.get("reported_result"), dict):
                raise ValueError("Completed challenge level requires the observed result")
            if stage == "verified" and record.get("scientific_verdict", record.get("verification")) not in {"passed","failed"}:
                raise ValueError("An independent scientific verdict is required")
            refs.append(capture.relative_to(self.root).as_posix())
        fields = dict(stage=stage, source=source, reason=reason, evidence_refs=refs, platform_run_id=platform_run_id)
        with locked(path.parent):
            old = self.get(level) if path.exists() else {"revision": 0, "history": []}
            if all(old.get(key) == value for key, value in fields.items()):
                return old
            if expected_revision is not None and old["revision"] != expected_revision:
                raise ValueError("Stage revision changed")
            entry = {**fields, "updated_at": utc_now(), "revision": old["revision"] + 1}
            result = {"schema_version": "1", "level": level, **entry, "history": [*old["history"], entry]}
            atomic(path, json_bytes(result) + b"\n")
            return result
