"""Immutable assigned PF400 targets stored by the platform. This module never connects to a device."""
import hashlib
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

DIRECTORY = Path("evidence/platform/teach-points")
NAME = re.compile(r"[a-f0-9]{64}\.json")
MAX_SIZE = 256 * 1024
MAX_SNAPSHOTS = 128
ASSIGNMENT = ("team-pipette","sim-1")
NativeId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")]


def arm_name(device_set: str) -> str:
    return "PF400 750 mm, extended reach, on rail - Sim " + device_set.removeprefix("sim-")


def station_names(device_set: str) -> dict[str,str]:
    from shared.steps.robot.routing import KINDS, STATIONS
    suffix = "SIM " + device_set.removeprefix("sim-")
    return {f"{kind}_{name.format(suffix=suffix)}": station
            for station,name in STATIONS.items() for kind in KINDS}


class Device(Model):
    id: NativeId
    display_name: str
    service_id: NativeId


class Joints(Model):
    column: float
    shoulder: float
    elbow: float
    wrist: float
    rail: float
    gripper: float | None = None


class Target(Model):
    id: NativeId
    name: Annotated[str, Field(min_length=1,max_length=200,pattern=r"^[^\x00-\x1f\x7f]+$")]
    kind: Literal["SAFE","TRANSITION","APPROACH","NEST","HOTEL","HOTEL_APPROACH"]
    station: str | None
    joints: Joints
    origin: Literal["TAUGHT","CALCULATED","VERIFIED"] | None
    created_at: UTC | None
    updated_at: UTC | None


class Snapshot(Model):
    schema_version: Literal["1"]
    kind: Literal["pf400.teach_points"]
    source: Literal["platform"]
    observed_at: UTC
    team_name: str
    device_set: Annotated[str,Field(pattern=r"^sim-([1-9]|10)$")]
    device: Device
    points: Annotated[list[Target], Field(max_length=512)]
    snapshot_sha256: Annotated[str,Field(pattern=r"^[a-f0-9]{64}$")]


def content_id(body: dict) -> str:
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def validate_snapshot(doc: dict, *, assignment=ASSIGNMENT) -> dict:
    checked = Snapshot.model_validate_json(json.dumps(doc, allow_nan=False))
    if ((checked.team_name,checked.device_set) != assignment or checked.device.display_name != arm_name(checked.device_set)
            or content_id({k:v for k,v in doc.items() if k != "snapshot_sha256"}) != checked.snapshot_sha256):
        raise ValueError("Teach-point inventory identity mismatch")
    known = station_names(checked.device_set)
    ids, names = set(), set()
    for point in checked.points:
        if (point.id in ids or point.name in names or point.station != known.get(point.name)
                or point.station is not None and not point.name.startswith(point.kind+"_")):
            raise ValueError("Invalid assigned target identity")
        ids.add(point.id)
        names.add(point.name)
    check_content(doc)
    return doc


def read_snapshot(path: Path) -> dict:
    if (not NAME.fullmatch(path.name) or path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SIZE):
        raise ValueError("Invalid teach-point file")
    with path.open("rb") as file:
        body = file.read(MAX_SIZE+1)
    if len(body) > MAX_SIZE:
        raise ValueError("Teach-point file exceeds size limit")
    doc = validate_snapshot(json.loads(body))
    if path.stem != doc["snapshot_sha256"]:
        raise ValueError("Teach-point filename digest mismatch")
    return doc


def target_router(root: Path) -> APIRouter:
    router = APIRouter(prefix="/api/workcell/teach-points",tags=["Published workcell targets"])

    def directory():
        base = snapshot_root(root).resolve()
        target_dir = base / DIRECTORY
        if target_dir.resolve() != target_dir:
            raise ValueError("Invalid assigned target directory")
        return target_dir

    @router.get("")
    def latest(at: datetime | None = None, device_id: NativeId | None = None, service_id: NativeId | None = None):
        if at is not None and (at.utcoffset() is None or at.utcoffset().total_seconds() != 0):
            raise HTTPException(422, "A UTC inventory cutoff is required")
        try:
            target_dir = directory()
            latest_doc, latest_time = None, None
            if target_dir.is_dir():
                for index,path in enumerate(target_dir.iterdir()):
                    if index >= MAX_SNAPSHOTS:
                        raise ValueError("Too many teach-point snapshots")
                    if NAME.fullmatch(path.name):
                        doc = read_snapshot(path)
                        order = (datetime.fromisoformat(doc["observed_at"]),doc["snapshot_sha256"])
                        if ((at is not None and order[0] > at)
                                or (device_id is not None and doc["device"]["id"] != device_id)
                                or (service_id is not None and doc["device"]["service_id"] != service_id)):
                            continue
                        if latest_time is None or order > latest_time:
                            latest_doc, latest_time = doc, order
            return {"snapshot": latest_doc}
        except (ValueError,OSError,RecursionError):
            raise HTTPException(503,"Published teach-point inventory failed validation") from None

    @router.get("/{digest}")
    def pinned(digest: str):
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise HTTPException(404,"Unknown teach-point snapshot")
        try:
            file = directory() / (digest+".json")
            if not file.exists():
                raise HTTPException(404,"Unknown teach-point snapshot")
            return read_snapshot(file)
        except (ValueError,OSError,RecursionError):
            raise HTTPException(503,"Published teach-point inventory failed validation") from None

    return router
