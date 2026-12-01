"""Read the latest credential-free connector lookup published by the assigned team."""
import json
import re
from datetime import datetime
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException

from nightshift.storage._data import check_content
from .feed import snapshot_root

FILENAME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}(?:\.[0-9]{1,6})?\+00-00\.json")
MAX_SIZE = 64 * 1024
MAX_FILES = 1024
HISTORY_LIMIT = 7


def read_inventory(path: Path) -> dict:
    if not FILENAME.fullmatch(path.name) or path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_SIZE:
        raise ValueError("Invalid connector inventory file")
    with path.open("rb") as file:
        data = file.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise ValueError("Connector inventory exceeds size limit")
    doc = json.loads(data)
    if not isinstance(doc, dict) or set(doc) != {"schema_version", "source", "team_name", "device_set", "observed_at", "devices"}:
        raise ValueError("Invalid connector inventory fields")
    if (doc["schema_version"], doc["source"], doc["team_name"], doc["device_set"]) != ("1", "platform", "team-pipette", "sim-1"):
        raise ValueError("Unexpected connector inventory assignment")
    observed = doc["observed_at"]
    if not isinstance(observed, str) or observed.replace(":", "-") != path.stem:
        raise ValueError("Connector inventory observation identity mismatch")
    datetime.fromisoformat(observed)
    devices = doc["devices"]
    if not isinstance(devices, list) or len(devices) > 64:
        raise ValueError("Invalid connector inventory size")
    names = set()
    ids = set()
    for device in devices:
        if not isinstance(device, dict) or set(device) != {"display_name", "services"}:
            raise ValueError("Invalid connector entry")
        name, services = device["display_name"], device["services"]
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .(),_/-]{0,112} - Sim 1", name)
                or name in names or not isinstance(services, list) or len(services) > 16):
            raise ValueError("Invalid assigned connector")
        names.add(name)
        for service in services:
            if not isinstance(service, dict):
                raise ValueError("Invalid connector lookup")
            keys = {"service_id", "status"}
            if service.get("status") == "lookup_failed":
                keys.add("error_type")
                if not isinstance(service.get("error_type"), str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", service["error_type"]):
                    raise ValueError("Invalid lookup error class")
            elif service.get("status") != "available":
                raise ValueError("Invalid connector lookup status")
            service_id = service.get("service_id")
            if set(service) != keys or not isinstance(service_id, str) or str(UUID(service_id)) != service_id or service_id in ids:
                raise ValueError("Invalid connector service identity")
            ids.add(service_id)
    check_content(doc)
    return doc


def lookup_summary(doc: dict) -> dict:
    services = [(device["display_name"], service) for device in doc["devices"] for service in device["services"]]
    failures = [{"name": name, "service_id": service["service_id"], "error_type": service["error_type"]}
                for name, service in services if service["status"] == "lookup_failed"]
    return {"observed_at": doc["observed_at"], "total": len(services), "available": len(services) - len(failures),
            "failures": failures}


def inventory_router(root: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/inventory")
    def inventory():
        base = snapshot_root(root).resolve()
        directory = base / "evidence/platform/inventory"
        try:
            if directory.resolve() != directory:
                raise ValueError("Invalid inventory path")
            if not directory.exists():
                return {"inventory": None, "history": []}
            candidates = []
            for index, file in enumerate(directory.iterdir()):
                if index >= MAX_FILES:
                    raise ValueError("Too many inventory entries")
                if FILENAME.fullmatch(file.name):
                    candidates.append(file)
            recent = sorted(candidates, reverse=True)[:HISTORY_LIMIT + 1]
            return {"inventory": read_inventory(recent[0]) if recent else None,
                    "history": [lookup_summary(read_inventory(file)) for file in recent[1:]]}
        except (ValueError, OSError, RecursionError):
            raise HTTPException(503, "Published connector inventory could not be verified") from None

    return router
