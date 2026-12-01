"""Read the public protocols and the designated controller's sanitized platform exports."""

import json
import re
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response

from .wash_check import reconcile_wash
from nightshift.contracts import ErrorEnvelope, ExecutionEvent
from nightshift.events.mapping import RUN_STATUS
from nightshift.storage._data import check_content

from .artifacts import SHA256, catalog_artifacts, published_artifacts
from .development import development_status
from .feed import snapshot_root

ROOT = Path(__file__).resolve().parents[2]
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}")


def _read_record(path: Path) -> dict:
    # Only ordinary files inside evidence/platform/level-N/ enter the browser.
    if any(p.is_symlink() for p in (path, *path.parents[:3])):
        raise ValueError("Invalid evidence path")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError("Invalid evidence record")
    json.dumps(data, allow_nan=False)
    check_content(data)
    return data


def _utc(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Missing UTC timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("Expected a UTC timestamp")
    return parsed


def _canonical_times(events, remote_id, run_id, version, status, ended_at):
    ids = set()
    timestamps = []
    previous = 0
    event_run, event_version = run_id, version
    for raw in events:
        event = ExecutionEvent.model_validate_json(json.dumps(raw))
        event_run = event_run or event.run_id
        event_version = event_version or event.plan_version
        if (event.run_id != event_run or event.plan_version != event_version or event.source != "platform"
                or event.sequence <= previous or event.event_id in ids
                or event.payload.get("sdk_run_id", remote_id) != remote_id):
            raise ValueError("Inconsistent captured event")
        ids.add(event.event_id)
        previous = event.sequence
        timestamps.append(event.timestamp)
        if event.kind in {"COMPLETED", "FAILED", "CRASHED", "CANCELLED"} and event.payload.get("end_time") is not None:
            end = event.payload["end_time"]
            if RUN_STATUS[event.kind] != status or (ended_at and _utc(ended_at) != _utc(end)):
                raise ValueError("Conflicting terminal checkpoints")
            ended_at = end
    return timestamps, ended_at


def _timeline_times(timeline):
    timestamps = []
    previous = 0
    for row in timeline:
        if (not isinstance(row, dict) or type(row.get("sequence")) is not int or row["sequence"] <= previous
                or not isinstance(row.get("kind"), str) or not row["kind"].strip()):
            raise ValueError("Invalid projected timeline")
        previous = row["sequence"]
        timestamps.append(_utc(row["observed_at"]))
    if (not timeline or timeline[0]["kind"] != "remote_identity"
                      or timeline[0].get("receipt") not in {"started", "attached"}):
        raise ValueError("Missing authenticated receipt")
    return timestamps


def _reported_result(data, status):
    result = data["reported_result"]
    verdict = data.get("verification", data.get("scientific_verdict", "unverified"))
    if result is not None and not isinstance(result, dict):
        raise ValueError("Invalid result")
    if verdict not in {"unverified", "passed", "failed"}:
        raise ValueError("Unknown verification")
    if verdict == "passed" and (status != "completed" or not result):
        raise ValueError("Verified pass requires a completed result")
    line = data.get("original_result_line")
    if line is not None and (not isinstance(line, str) or not line.isprintable() or not line.startswith("RESULT ")
                             or not isinstance(result, dict)
                             or json.dumps(json.loads(line[7:]), sort_keys=True) != json.dumps(result, sort_keys=True)):
        raise ValueError("Original RESULT disagrees with public result")
    return result, verdict, line


def _status(value):
    if value in ("PENDING", "QUEUED"):
        return "queued"
    return RUN_STATUS.get(value, value)


def load_capture(path: Path, level: int) -> dict:
    if not RUN_ID.fullmatch(path.stem):
        raise ValueError("Invalid evidence path")
    data = _read_record(path)
    if (str(data.get("schema_version")) != "1" or data.get("source") != "platform"
            or type(data.get("level")) is not int or data["level"] != level or data.get("platform_run_id") != path.stem):
        raise ValueError("Capture identity mismatch")
    projected = "timeline" in data
    canonical = "events" in data
    if not (projected or canonical):
        raise ValueError("Missing timeline")
    run_id, version = data.get("run_id"), data.get("plan_version")
    controller_id = data.get("controller_run_id", run_id)
    if run_id is not None and controller_id != run_id:
        raise ValueError("Conflicting controller run identity")
    for identifier in (controller_id, version):
        if identifier is None and projected:
            continue
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError("Invalid canonical identity")
    if projected:
        required = {"workflow_slug", "team_name", "device_set", "workflow_status", "terminal_state",
                    "start_time", "end_time", "scientific_verdict", "original_result_line", "result_sequence"}
        if not required.issubset(data):
            raise ValueError("Incomplete controller projection")
    status = data.get("status", data.get("workflow_status"))
    status = _status(status)
    if projected and data["workflow_status"] is not None and _status(data["workflow_status"]) != status:
        raise ValueError("Conflicting execution status")
    if projected and status is None:
        status = "unknown"
    if status not in {"queued", "running", "awaiting_operator", "completed", "failed", "stopped", "blocked", "unknown"}:
        raise ValueError("Invalid capture status")
    events = data.get("events", [])
    timeline = data.get("timeline", [])
    if not isinstance(events, list) or not isinstance(timeline, list):
        raise ValueError("Invalid event list")
    started_at = data.get("start_time")
    timestamps, ended_at = _canonical_times(events, path.stem, controller_id, version, status, data.get("end_time"))
    if projected:
        timestamps = _timeline_times(timeline)
    start = _utc(started_at) if started_at is not None else None
    end = _utc(ended_at) if ended_at is not None else None
    duration = (end - start).total_seconds() if start and end else None
    if duration is not None and duration < 0:
        raise ValueError("Platform end precedes start")
    result, verdict, line = _reported_result(data, status)
    # Logs can arrive after the run starts or before it ends. This interval
    # describes only the events captured, independent of sequence order.
    first = min(timestamps, default=None)
    last = max(timestamps, default=None)
    last_recorded = events[-1]["timestamp"] if events else None
    if timeline:
        last_recorded = timeline[-1]["observed_at"]
    metadata = {k: data[k] for k in ("workflow_slug", "team_name", "device_set", "experiment_id", "controller_run_id", "workflow_status",
                                     "terminal_state", "scientific_verdict", "result_sequence") if k in data}
    wash_check = reconcile_wash(result, timeline, data.get("result_sequence")) if level == 1 else None
    return {**metadata, "wash_check": wash_check, "level": level, "platform_run_id": path.stem, "run_id": run_id, "plan_version": version,
            "source": "platform", "status": status, "verification": verdict, "events": events,
            "reported_result": result, "last_event_at": last_recorded,
            "timeline": timeline, "original_result_line": line, "start_time": started_at, "end_time": ended_at,
            "duration_s": duration,
            "event_window": {"earliest_at": first.isoformat() if first else None,
                             "latest_at": last.isoformat() if last else None,
                             "span_s": (last - first).total_seconds() if len(timestamps) >= 2 else None}}


def _error(status: int, code: str, message: str):
    return JSONResponse(ErrorEnvelope(code=code, message=message).model_dump(mode="json"), status_code=status)


def level_router(root: Path = ROOT) -> APIRouter:
    router = APIRouter(prefix="/api/levels", tags=["Challenge evidence"])

    @router.get("")
    def levels():
        evidence = snapshot_root(root)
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
            directory = evidence / "evidence" / "platform" / f"level-{number}"
            for path in sorted(directory.glob("*.json")):
                try:
                    capture = load_capture(path, number)
                except (ValueError, KeyError, TypeError, OSError):
                    unreadable += 1
                    continue
                events = capture.pop("events")
                timeline = capture.pop("timeline")
                capture.pop("original_result_line")
                capture["event_count"] = len(events or timeline)
                capture["has_result"] = capture.pop("reported_result") is not None
                captures.append(capture)
            captures.sort(key=lambda c: c["event_window"]["latest_at"] or "", reverse=True)
            development, unreadable_development = development_status(evidence, number)
            artifacts, unreadable_artifacts = catalog_artifacts(evidence, number)
            rows.append({"level": number, "title": title.partition(":")[2].strip(), "protocol": files[0].name,
                         "purpose": " ".join(purpose[1].split()) if purpose else "",
                         "workflows": workflows.get(f"Level {number}", []), "captures": captures,
                         "unreadable_captures": unreadable, "development": development,
                         "unreadable_development": unreadable_development, "artifacts": artifacts,
                         "unreadable_artifacts": unreadable_artifacts})
        return {"levels": rows}

    @router.get("/{level}/artifacts/{digest}")
    def artifact(level: int, digest: str):
        if not SHA256.fullmatch(digest) or not 1 <= level <= 7:
            return _error(404, "not_found", "Unknown development artifact.")
        try:
            _, blobs = published_artifacts(snapshot_root(root), level)
        except FileNotFoundError:
            return _error(404, "not_found", "Development artifact unavailable.")
        except (ValueError, KeyError, TypeError, OSError, AttributeError):
            return _error(422, "invalid_artifact", "The development manifest failed validation.")
        if digest not in blobs:
            return _error(404, "not_found", "Unknown development artifact.")
        return Response(blobs[digest], media_type="application/json")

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
        path = snapshot_root(root) / "evidence" / "platform" / f"level-{level}" / (run_id + ".json")
        try:
            return load_capture(path, level)
        except FileNotFoundError:
            return _error(404, "not_found", "Unknown platform recording.")
        except (ValueError, KeyError, TypeError, OSError):
            return _error(422, "invalid_recording", "The controller recording failed validation.")

    return router
