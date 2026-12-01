"""Poll the published A01 evidence through read-only GitHub APIs. Run from the repository root."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nightshift.platform.development import development_status
from nightshift.platform.feed import cache_dir, feed_status, snapshot_root
from nightshift.platform.inventory import FILENAME as INVENTORY_NAME, MAX_SIZE as INVENTORY_SIZE, read_inventory
from nightshift.platform.levels import load_capture
from nightshift.platform.joint_positions import FILENAME_JOINT, MAX_SIZE as JOINT_SIZE, advance as advance_joints, read_session
from nightshift.midnight.capture import read as read_midnight, advance as advance_midnight, LIMIT as MIDNIGHT_LIMIT
from nightshift.platform.teach_points import NAME as TARGET_NAME, MAX_SIZE as TARGET_SIZE, read_snapshot
from nightshift.storage._data import check_content

REPO = "ShauryaLohmror7/NightShiftLabs"
BRANCH = "codex/a01-foundation"
BASE = f"repos/{REPO}"
SHA = re.compile(r"[a-f0-9]{40}")
LEVEL = re.compile(r"level-[1-8]")
FORMAT = 7
OBJECT = re.compile(r"objects/([a-f0-9]{2})/([a-f0-9]{64})\.json")
MAX_BYTES = 16 * 1024 * 1024
TERMINAL = {"completed", "stopped", "failed", "cancelled", "crashed"}


def github(endpoint, *, raw=False):
    args = ["gh", "api", "--hostname", "github.com"]
    if raw:
        args += ["-H", "Accept: application/vnd.github.raw+json"]
    # A transport error may contain credential or Git diagnostics. Only its
    # exception class appears in the feed status and terminal.
    proc = subprocess.run([*args, f"{BASE}/{endpoint}"], capture_output=True, check=True, timeout=30)
    return proc.stdout if raw else json.loads(proc.stdout)


def commit_sha():
    value = github(f"git/ref/heads/{BRANCH}")["object"]["sha"]
    if not SHA.fullmatch(value):
        raise ValueError("Invalid commit")
    return value


def allowed(area, group, name):
    if area == "platform" and group == "joint-positions":
        return bool(FILENAME_JOINT.fullmatch(name))
    if area == "platform" and group == "teach-points":
        return bool(TARGET_NAME.fullmatch(name))
    if area == "platform" and group == "inventory":
        return bool(INVENTORY_NAME.fullmatch(name))
    if area == "development":
        return bool(LEVEL.fullmatch(group) and (
            name in ("status.json", "operator-inputs.json", "verification.json")
            or group != "level-8" and name in ("artifacts.json", "plan.json")))
    if area != "platform" or (group not in ("smoke","midnight-express") and not LEVEL.fullmatch(group)):
        return False
    try:
        return name.endswith(".json") and str(UUID(name[:-5])) == name[:-5]
    except ValueError:
        return False


def blob_id(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def descriptor_refs(rel, raw):
    level = int(rel.parent.name[-1])
    if rel.name == "artifacts.json":
        if (raw.get("level"), raw.get("kind"), raw.get("source")) != (level, "workflow.source_manifest", "development"):
            raise ValueError("Invalid source manifest")
        fields = [(raw["manifest"], "workflow.source_manifest", "development"),
                  (raw["spec"], "experiment.spec", "protocol"), (raw["workflow"], "workflow.source", "development")]
        fields.extend((test, "pytest.junit", "local_mock") for test in raw["local_validation"])
    elif rel.name == "plan.json":
        refs = raw["artifacts"]
        kinds = ("plan", "reviewed.checkpoint", "package.review")
        if (raw["origin"] != "reviewed_installed_package" or not raw["plan_version"]
                or [r["kind"] for r in refs] != list(kinds)
                or any(r["run_id"] != f"level-{level}-plan" for r in refs)):
            raise ValueError("Invalid reviewed plan")
        fields = [(row, kind, "development") for row, kind in zip(refs, kinds)]
    else:
        expected = {"verification.json": "scientific.verification", "operator-inputs.json": "operator.inputs"}
        if str(UUID(raw["run_id"])) != raw["run_id"] or type(raw.get("sequence")) is not int:
            raise ValueError("Invalid platform evidence receipt")
        fields = [(raw, expected[rel.name], "platform")]
    result = []
    for row, kind, source in fields:
        match = OBJECT.fullmatch(row["artifact"])
        if (row["kind"] != kind or row["source"] != source or match is None or
                match[1] != match[2][:2] or match[2] != row["sha256"]):
            raise ValueError("Invalid artifact descriptor")
        result.append(Path("evidence/development") / row["artifact"])
    return result


def blob(item, existing):
    if (item["type"] != "blob" or item["mode"] != "100644" or not SHA.fullmatch(item["sha"])
            or not 0 < item["size"] <= MAX_BYTES):
        raise ValueError("Invalid published file")
    data = existing if existing is not None and blob_id(existing) == item["sha"] else github(
        f"git/blobs/{item['sha']}", raw=True)
    if len(data) != item["size"] or blob_id(data) != item["sha"]:
        raise ValueError("Incomplete published file")
    return data


def tree_rows(tree_id, recursive=False):
    if not SHA.fullmatch(tree_id):
        raise ValueError("Invalid tree")
    tree = github(f"git/trees/{tree_id}" + ("?recursive=1" if recursive else ""))
    if tree.get("truncated"):
        raise ValueError("Incomplete tree")
    return tree["tree"]


def remote_records(commit, cached):
    output = {}
    objects = None
    references = set()
    for area in ("platform", "development"):
        for folder in github(f"contents/evidence/{area}?ref={commit}"):
            group = folder["name"]
            if folder["type"] != "dir":
                continue
            if area == "development" and group == "objects":
                objects = folder["sha"]
            if not (LEVEL.fullmatch(group) or (area == "platform" and group in ("smoke", "inventory", "teach-points", "joint-positions", "midnight-express"))):
                continue
            for item in tree_rows(folder["sha"]):
                name = item["path"]
                if not allowed(area, group, name):
                    continue
                if group == "joint-positions" and item["size"] > JOINT_SIZE:
                    raise ValueError("Joint observer session exceeds size limit")
                if group == "midnight-express" and item["size"] > MIDNIGHT_LIMIT:
                    raise ValueError("Oversized custom capture")
                if group == "teach-points" and item["size"] > TARGET_SIZE:
                    raise ValueError("Teach-point inventory exceeds size limit")
                if group == "inventory" and item["size"] > INVENTORY_SIZE:
                    raise ValueError("Connector inventory exceeds size limit")
                rel = Path("evidence", area, group, name)
                output[rel] = blob(item, cached.get(rel))
                if area == "development" and name != "status.json":
                    references.update(descriptor_refs(rel, json.loads(output[rel])))
                if len(output) + len(references) > 1024:
                    raise ValueError("Evidence feed too large")
    if references:
        items = {item["path"]: item for item in tree_rows(objects, recursive=True)}
        for path in references:
            key = path.relative_to("evidence/development/objects").as_posix()
            output[path] = blob(items[key], cached.get(path))
    return output


def local_records(root):
    records = {}
    for area in ("platform", "development"):
        for path in (root / "evidence" / area).glob("*/*.json"):
            rel = path.relative_to(root)
            if (allowed(area, path.parent.name, path.name) and path.resolve() == root.resolve() / rel
                    and path.is_file() and path.stat().st_size <= {"midnight-express": MIDNIGHT_LIMIT, "inventory": INVENTORY_SIZE, "teach-points": TARGET_SIZE, "joint-positions": JOINT_SIZE}.get(path.parent.name, MAX_BYTES)):
                records[rel] = path.read_bytes()
                if area == "development" and rel.name != "status.json":
                    for obj in descriptor_refs(rel, json.loads(records[rel])):
                        file = root / obj
                        if file.is_file() and file.resolve() == root.resolve() / obj and file.stat().st_size <= MAX_BYTES:
                            records[obj] = file.read_bytes()
    return records


def validated(root, rel):
    path = root / rel
    if rel.parts[1:3] == ("platform","midnight-express"):
        return read_midnight(path)
    if rel.parts[1:3] == ("platform", "joint-positions"):
        return read_session(path)
    if rel.parts[1:3] == ("platform", "teach-points"):
        return read_snapshot(path)
    if rel.parts[1:3] == ("platform", "inventory"):
        return read_inventory(path)
    raw = json.loads(path.read_bytes())
    check_content(raw)
    if len(rel.parts) == 5:
        if hashlib.sha256(path.read_bytes()).hexdigest() != path.stem or not isinstance(raw, dict):
            raise ValueError("Evidence object digest mismatch")
        return raw
    area, group, name = rel.parts[1:]
    if area == "development" and name != "status.json":
        descriptor_refs(rel, raw)
        return raw
    if area == "development":
        record, invalid = development_status(root, int(group[-1]))
        if invalid or record is None:
            raise ValueError("Invalid development register")
        return record
    if (raw.get("source"), raw.get("team_name"), raw.get("device_set"), raw.get("platform_run_id")) != (
            "platform", "team-pipette", "sim-1", name[:-5]):
        raise ValueError("Unexpected capture identity")
    if group == "smoke":
        if (raw.get("workflow_slug") != "w01-hello-world" or not isinstance(raw.get("logs"), list)
                or not isinstance(raw.get("status"), str) or not raw["status"].strip()):
            raise ValueError("Invalid smoke receipt")
        return raw
    return load_capture(path, int(group[-1]))


def preserves(previous, current):
    """Allow enrichment, but keep already attributed values and event identities."""
    if isinstance(previous, dict):
        return isinstance(current, dict) and all(key in current and preserves(v, current[key])
                                                for key, v in previous.items() if v is not None)
    if isinstance(previous, list):
        return isinstance(current, list) and len(current) >= len(previous) and all(
            preserves(a, b) for a, b in zip(previous, current))
    return previous is None or previous == current


def assert_advance(rel, old, new):
    if rel.parts[1:3] == ("platform","midnight-express"):
        return advance_midnight(old,new)
    if rel.parts[1:3] == ("platform", "joint-positions"):
        return advance_joints(old,new)
    if rel.parts[1] == "platform" and rel.parts[2] in {"inventory", "teach-points"}:
        if old != new:
            raise ValueError("Published inventory observation changed")
        return
    if rel.parts[1] == "development" and rel.name != "status.json":
        if (rel.name in {"verification.json", "operator-inputs.json"} and old["run_id"] == new["run_id"]
                and old["sequence"] > new["sequence"]):
            raise ValueError("Platform receipt regressed")
        return  # A new source revision or run can have new typed object references.
    if rel.parts[1] == "development":
        if old.get("history"):
            accepted = preserves(old["history"], new.get("history"))
        else:
            accepted = datetime.fromisoformat(old["updated_at"]) <= datetime.fromisoformat(new["updated_at"])
        if not accepted:
            raise ValueError("Development history regressed")
        return
    if (old["status"].lower() in TERMINAL and old["status"].lower() != new["status"].lower()
            or old.get("verification") in {"passed", "failed"} and old["verification"] != new.get("verification")
            or any(not preserves(old.get(key), new.get(key)) for key in
                   ("start_time", "end_time", "reported_result", "original_result_line", "timeline", "events", "logs"))):
        raise ValueError("Published capture regressed")


def atomic_text(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        out.write(value)
        temp = out.name
    os.replace(temp, path)


def publish(root, commit, incoming):
    if not SHA.fullmatch(commit):
        raise ValueError("Invalid commit")
    cache = cache_dir(root)
    snapshots = cache / "snapshots"
    snapshots.mkdir(parents=True, exist_ok=True)
    old_root = snapshot_root(root)
    baseline = local_records(old_root)
    # Retain previously accepted records omitted from upstream. Compare fresh
    # blobs to their exact prior attributed values before switching any reader.
    with tempfile.TemporaryDirectory(dir=snapshots) as tmp:
        stage = Path(tmp) / "new"
        stage.mkdir()
        for rel, data in (baseline | incoming).items():
            ordinary = len(rel.parts) == 4 and rel.parts[0] == "evidence" and allowed(*rel.parts[1:])
            obj = rel.parts[:3] == ("evidence", "development", "objects") and OBJECT.fullmatch("/".join(rel.parts[2:]))
            if not (ordinary or obj):
                raise ValueError("Unexpected evidence path")
            if len(data) > MAX_BYTES:
                raise ValueError("Record too large")
            dest = stage / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if rel in baseline and baseline[rel] == data:
                if old_root != root:
                    os.link(old_root / rel, dest)
                else:
                    dest.write_bytes(data)
            else:
                dest.write_bytes(data)
            now = validated(stage, rel)
            if rel in baseline and data != baseline[rel]:
                assert_advance(rel, validated(old_root, rel), now)
        for rel in (baseline.keys() | incoming.keys()):
            if len(rel.parts) == 4 and rel.parts[1] == "development" and rel.name != "status.json":
                for obj in descriptor_refs(rel, json.loads((stage / rel).read_bytes())):
                    if not (stage / obj).is_file():
                        raise ValueError("Incomplete artifact set")
        if not incoming:
            raise ValueError("Missing published evidence")
        if old_root != root and all(baseline.get(k) == v for k, v in incoming.items()):
            return len(baseline)
        accepted = baseline | incoming
        identity = hashlib.sha1()
        for rel in sorted(accepted):
            identity.update(rel.as_posix().encode() + b"\0" + hashlib.sha256(accepted[rel]).digest())
        identity.update(commit.encode())
        snapshot_id = identity.hexdigest()
        (stage / "SOURCE").write_text(commit)
        path = snapshots / snapshot_id
        if path.exists():
            if local_records(path) != local_records(stage):
                raise ValueError("Snapshot identity changed")
        else:
            os.replace(stage, path)
        atomic_text(cache / "ACTIVE", snapshot_id + "\n")
        return len(baseline.keys() | incoming.keys())


def poll(root):
    cache = cache_dir(root)
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "feed.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = feed_status(root)
        state = {"format": FORMAT, "branch": BRANCH, "checked_at": datetime.now(UTC).isoformat()}
        try:
            head = commit_sha()
            if (head != previous.get("upstream_commit") or previous.get("state") != "current"
                    or previous.get("format") != FORMAT or snapshot_root(root) == root):
                records = remote_records(head, local_records(root) | local_records(snapshot_root(root)))
                count = publish(root, head, records)
            else:
                count = previous["records"]
            state.update(state="current", upstream_commit=head, records=count)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as err:
            state.update(state="unavailable", error=type(err).__name__)
        active = snapshot_root(root)
        state["published_commit"] = ((active / "SOURCE").read_text().strip() if (active / "SOURCE").is_file()
                                     else active.name) if active != root else None
        atomic_text(cache / "status.json", json.dumps(state) + "\n")
        return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=45, choices=range(30, 61), metavar="30–60")
    args = parser.parse_args()
    origin = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", "origin"],
                            check=True, capture_output=True, text=True).stdout.strip()
    if origin.removesuffix(".git") not in (f"https://github.com/{REPO}", f"git@github.com:{REPO}"):
        parser.error("This feed requires the configured NIGHTSHIFT origin")
    while True:
        status = poll(ROOT)
        print(json.dumps(status), flush=True)
        if args.once:
            return 0 if status["state"] == "current" else 1
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
