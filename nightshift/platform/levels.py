"""Read the public protocols and the designated controller's sanitized platform exports."""

import json
import re
import tomllib
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from nightshift.contracts import ErrorEnvelope, ExecutionEvent
from nightshift.storage._data import check_content

ROOT = Path(__file__).resolve().parents[2]
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}")
_COMPAT = {"COMPLETED": "completed", "RUNNING": "running", "SCHEDULED": "queued",
           "PAUSED": "awaiting_operator", "AWAITING_INPUT": "awaiting_operator",
           "CRASHED": "failed", "FAILED": "failed", "CANCELLED": "stopped"}


def load_capture(path: Path, level: int) -> dict:
    if path.is_symlink() or path.parent.is_symlink() or not RUN_ID.fullmatch(path.stem):
        raise ValueError("Invalid evidence path")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError("Invalid capture")
    check_content(data)
    if (str(data.get("schema_version")) != "1" or data.get("source") != "platform"
            or data.get("level") != level or data.get("platform_run_id") != path.stem):
        raise ValueError("Capture identity mismatch")
    run_id, version = data["run_id"], data["plan_version"]
    status = _COMPAT.get(data["status"], data["status"])
    if (not isinstance(run_id, str) or not run_id.strip() or not isinstance(version, str) or not version.strip()
            or status not in {"queued", "running", "awaiting_operator", "completed", "failed", "stopped", "blocked"}):
        raise ValueError("Invalid capture metadata")
    events = data["events"]
    if not isinstance(events, list):
        raise ValueError("Invalid event list")
    ids = set()
    for i, raw in enumerate(events, 1):
        event = ExecutionEvent.model_validate_json(json.dumps(raw))
        if (event.run_id != run_id or event.plan_version != version or event.source != "platform"
                or event.sequence != i or event.event_id in ids):
            raise ValueError("Inconsistent captured event")
        ids.add(event.event_id)
    result = data["reported_result"]
    verdict = data.get("verification", "unverified")
    if result is not None and not isinstance(result, dict):
        raise ValueError("Invalid result")
    if verdict not in {"unverified", "passed", "failed"}:
        raise ValueError("Unknown verification")
    return {"level": level, "platform_run_id": path.stem, "run_id": run_id, "plan_version": version,
            "source": "platform", "status": status, "verification": verdict, "events": events,
            "reported_result": result, "last_event_at": events[-1]["timestamp"] if events else None}


def _error(status: int, code: str, message: str):
    return JSONResponse(ErrorEnvelope(code=code, message=message).model_dump(mode="json"), status_code=status)


def level_router(root: Path = ROOT) -> APIRouter:
    router = APIRouter(prefix="/api/levels", tags=["Challenge evidence"])

    @router.get("")
    def levels():
        workflows: dict[str, list[str]] = {}
        for path in sorted(root.glob("w[0-9][0-9]-*/pyproject.toml")):
            config = tomllib.loads(path.read_text())
            name = config.get("tool", {}).get("unitelabs", {}).get("workflow", {}).get("display_name")
            if name:
                workflows.setdefault(name, []).append(path.parent.name)
        rows = []
        for number in range(1, 9):
            files = sorted((root / "challenges").glob(f"level-{number}-*.md"))
            if len(files) != 1:
                return _error(503, "protocol_unavailable", "A published challenge document is unavailable.")
            protocol = files[0].read_text()
            title, _, tail = protocol.partition("\n")
            purpose = re.search(r"^## Purpose\s*\n(.*?)(?=\n## |\Z)", tail, re.S | re.M)
            captures = []
            unreadable = 0
            directory = root / "evidence" / "platform" / f"level-{number}"
            for path in sorted(directory.glob("*.json")):
                try:
                    capture = load_capture(path, number)
                except (ValueError, KeyError, TypeError, OSError):
                    unreadable += 1
                    continue
                events = capture.pop("events")
                capture["event_count"] = len(events)
                capture["has_result"] = capture.pop("reported_result") is not None
                captures.append(capture)
            rows.append({"level": number, "title": title.partition(":")[2].strip(), "protocol": files[0].name,
                         "purpose": " ".join(purpose[1].split()) if purpose else "",
                         "workflows": workflows.get(f"Level {number}", []), "captures": captures,
                         "unreadable_captures": unreadable})
        return {"levels": rows}

    @router.get("/{level}/protocol")
    def protocol(level: int):
        if not 1 <= level <= 7:
            return _error(404, "not_found", "Select one of the seven published protocols.")
        paths = list((root / "challenges").glob(f"level-{level}-*.md"))
        if len(paths) != 1:
            return _error(503, "protocol_unavailable", "The published protocol is unavailable.")
        text = paths[0].read_bytes().decode("utf-8")
        return {"level": level, "title": text.splitlines()[0].partition(":")[2].strip(),
                "filename": paths[0].name, "protocol_text": text}

    @router.get("/{level}/captures/{run_id}")
    def capture(level: int, run_id: str):
        if not 1 <= level <= 8 or not RUN_ID.fullmatch(run_id):
            return _error(404, "not_found", "Unknown platform recording.")
        path = root / "evidence" / "platform" / f"level-{level}" / (run_id + ".json")
        try:
            return load_capture(path, level)
        except FileNotFoundError:
            return _error(404, "not_found", "Unknown platform recording.")
        except (ValueError, KeyError, TypeError, OSError):
            return _error(422, "invalid_recording", "The controller recording failed validation.")

    return router
