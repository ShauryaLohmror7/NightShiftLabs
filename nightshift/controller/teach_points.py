"""A15 read-only export of assigned PF400 platform targets. Run on the controller host."""
import asyncio
import json
import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from shared.devices import DEVICE_SETS, check_device, current_device_set
from unitelabs.sdk import Client

from nightshift.platform.teach_points import DIRECTORY, arm_name, content_id, station_names, validate_snapshot

from .platform import ROOT, OfficialPlatform


def timestamp(value):
    if value is None:
        return None
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Invalid platform teach-point timestamp")
    return value.astimezone(UTC).isoformat()


async def assigned_targets(team: str, device_set: str):
    if current_device_set() != device_set or os.environ.get("TEAM_NAME") != team or device_set not in DEVICE_SETS:
        raise PermissionError("Teach-point scope differs from the controller assignment")
    name = arm_name(device_set)
    service_id = check_device(name)
    async with Client() as client:
        arms = [arm for arm in await client.list_devices(auto=True)
                if arm.name == name and service_id in (arm.server_uuids or ())]
        if len(arms) != 1:
            raise ValueError("Assigned PF400 device identity is ambiguous or missing")
        arm = arms[0]
        targets = await client.list_teach_points(arm.id, auto=True)
        observed = datetime.now(UTC).isoformat()
        known = station_names(device_set)
        points = []
        for point in targets:
            if point.device_id not in (None, arm.id):
                raise ValueError("Teach point belongs to a different device")
            points.append({"id":point.id, "name":point.name, "kind":point.kind, "station":known.get(point.name),
                           "joints":point.joints, "origin":point.origin, "created_at":timestamp(point.created_at),
                           "updated_at":timestamp(point.updated_at)})
    doc = {"schema_version":"1", "kind":"pf400.teach_points", "source":"platform",
           "team_name":team, "device_set":device_set, "device":{"id":arm.id, "display_name":name, "service_id":service_id},
           "observed_at":observed, "points":sorted(points, key=lambda p:p["name"])}
    return validate_snapshot({**doc, "snapshot_sha256":content_id(doc)}, assignment=(team,device_set))


def write_snapshot(root: Path, doc: dict):
    validate_snapshot(doc, assignment=(doc["team_name"],doc["device_set"]))
    directory = root / DIRECTORY
    if directory.resolve() != root.resolve() / DIRECTORY:
        raise ValueError("Invalid teach-point export directory")
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / (doc["snapshot_sha256"] + ".json")
    encoded = (json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(encoded)
            file.flush()
            os.fsync(file.fileno())
            try:
                os.link(temporary, dest)
            except FileExistsError:
                if dest.is_symlink() or dest.read_bytes() != encoded:
                    raise ValueError("Conflicting immutable teach-point snapshot") from None
        finally:
            temporary.unlink(missing_ok=True)
    return dest.relative_to(root)


def main():
    try:
        config = json.loads((ROOT / ".env.controller/approvals.json").read_bytes())
        team, device_set = config["team"], config["device_set"]
        os.environ.update(OfficialPlatform(team, device_set)._environment())
        doc = asyncio.run(assigned_targets(team, device_set))
        print(write_snapshot(ROOT, doc))
        return 0
    except Exception as error:
        # SDK exceptions can contain private HTTP bodies.
        print("Assigned teach-point lookup failed ("+type(error).__name__+").", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
