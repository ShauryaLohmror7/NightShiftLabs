"""Join bounded, source-attributed PF400 observations to their original platform capture."""
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field

from nightshift.contracts import Model, UTC
from nightshift.storage._data import check_content
from .feed import snapshot_root
from .inventory import FILENAME, read_inventory
from .levels import load_capture
from .teach_points import ASSIGNMENT, Device, DIRECTORY as TARGET_DIR, NAME as TARGET_NAME, arm_name, read_snapshot

GROUP = Path("evidence/platform/joint-positions")
ID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
FILENAME_JOINT = re.compile(ID + r"\.json")
Identifier = Annotated[str, Field(pattern="^"+ID+"$")]
Label = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,199}$")]
MAX_SIZE = 512 * 1024
MAX_SAMPLES = 1200
TERMINAL = {"duration_limit","sample_limit","stream_closed","stale","invalid_sample","scope_lost","unavailable"}


class Axes(Model):
    column: float
    shoulder: float
    elbow: float
    wrist: float
    gripper: float
    rail: float


class Sample(Model):
    sequence: Annotated[int, Field(ge=1)]
    received_at: UTC
    sensor_at: None
    joints: Axes


class Session(Model):
    schema_version: Literal["1"]
    session_id: Identifier
    kind: Literal["pf400.joint_positions"]
    source: Literal["platform"]
    team_name: Literal["team-pipette"]
    device_set: Literal["sim-1"]
    device: Device
    controller_run_id: Identifier
    platform_run_id: Identifier
    start_event_id: Identifier
    experiment_id: Label
    plan_version: Label
    workflow_slug: Annotated[str, Field(pattern=r"^w\d+-[a-z0-9-]+$")]
    started_at: UTC
    updated_at: UTC
    status: Literal["observing","duration_limit","sample_limit","stream_closed","stale","invalid_sample","scope_lost","unavailable"]
    stale_after_ms: Literal[3000]
    samples: Annotated[list[Sample],Field(max_length=MAX_SAMPLES)]


def validate_session(raw: bytes, filename: str):
    if len(raw) > MAX_SIZE or not FILENAME_JOINT.fullmatch(filename):
        raise ValueError("Invalid joint observer file")
    doc = json.loads(raw)
    session = Session.model_validate_json(raw)
    if (filename != session.session_id+".json" or session.device.display_name != arm_name(session.device_set)
            or not re.fullmatch(ID,session.device.service_id) or session.updated_at < session.started_at):
        raise ValueError("Invalid joint observer identity")
    last = None
    for i, sample in enumerate(session.samples,1):
        if (sample.sequence != i or not session.started_at <= sample.received_at <= session.updated_at or
                last is not None and (sample.received_at-last).total_seconds() < .245 or
                (sample.received_at-session.started_at).total_seconds() > 300.1):
            raise ValueError("Invalid joint observer sample order")
        last = sample.received_at
    check_content(doc)
    return doc


def read_session(path: Path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SIZE:
        raise ValueError("Invalid joint observer file")
    with path.open("rb") as file:
        return validate_session(file.read(MAX_SIZE+1),path.name)


def advance(previous: dict,current: dict):
    fixed = set(previous)-{"status","updated_at","samples"}
    if (any(previous[k] != current[k] for k in fixed)
            or previous["samples"] != current["samples"][:len(previous["samples"])]
            or datetime.fromisoformat(previous["updated_at"]) > datetime.fromisoformat(current["updated_at"])
            or previous["status"] in TERMINAL and previous != current):
        raise ValueError("Published joint observations regressed")


def at(value):
    return datetime.fromisoformat(value)


def assigned_identity(root, doc):
    start = at(doc["started_at"])
    # Only independently published metadata captured before this session may corroborate its identity.
    folders = ((Path("evidence/platform/inventory"),FILENAME,read_inventory),
               (TARGET_DIR,TARGET_NAME,read_snapshot))
    for relative,pattern,reader in folders:
        directory = root / relative
        if directory.resolve() != directory:
            raise ValueError("Invalid assignment metadata directory")
        latest = None
        for path in directory.glob("*.json"):
            if pattern.fullmatch(path.name):
                row = reader(path)
                instant = at(row["observed_at"])
                if instant <= start and (latest is None or instant > latest[0]):
                    latest = instant,row
        if latest:
            row = latest[1]
            if relative == TARGET_DIR:
                if doc["device"] != row["device"]:
                    return False
            else:
                matched = [d for d in row["devices"] if d["display_name"] == doc["device"]["display_name"]]
                if not any(s["service_id"] == doc["device"]["service_id"] for d in matched for s in d["services"]):
                    return False
    return True


def matched(doc, capture):
    identities = ("platform_run_id","controller_run_id","experiment_id","plan_version","workflow_slug","team_name","device_set")
    if any(doc[k] != capture.get(k) for k in identities):
        return None
    receipts = [e for e in capture["events"] if e["kind"] == "remote_identity"]
    if len(receipts) != 1 or receipts[0]["event_id"] != doc["start_event_id"] or not capture.get("start_time"):
        return None
    begin = max(at(receipts[0]["timestamp"]),at(capture["start_time"]))
    end = at(capture["end_time"]) if capture.get("end_time") else None
    return {**doc, "samples":[s for s in doc["samples"] if at(s["received_at"]) >= begin and
                              (end is None or at(s["received_at"]) <= end)]}


def joint_router(root: Path, *, designated_host=False):
    router = APIRouter(prefix="/api/workcell/runs",tags=["Measured PF400 axes"])

    @router.get("/{platform_id}/joint-positions")
    def sessions(platform_id: str):
        if not re.fullmatch(ID,platform_id):
            raise HTTPException(404,"Unknown platform run")
        base = root.resolve() if designated_host else snapshot_root(root).resolve()
        try:
            captures = []
            for level in range(1,9):
                path = base / "evidence/platform" / f"level-{level}" / (platform_id+".json")
                if path.exists():
                    captures.append(load_capture(path,level))
            if len(captures) != 1:
                return {"sessions":[]}
            directory = base / GROUP
            if directory.resolve() != directory:
                raise ValueError("Invalid joint observer directory")
            result = []
            for index,path in enumerate(directory.glob("*.json")):
                if index >= 128:
                    raise ValueError("Too many joint observer sessions")
                if FILENAME_JOINT.fullmatch(path.name):
                    doc = read_session(path)
                    bound = matched(doc,captures[0])
                    if bound and assigned_identity(base,doc):
                        result.append(bound)
            return {"sessions":sorted(result,key=lambda d:(d["started_at"],d["session_id"]))}
        except (ValueError,TypeError,KeyError,OSError,RecursionError):
            raise HTTPException(503,"Published joint observations failed validation") from None
    return router
