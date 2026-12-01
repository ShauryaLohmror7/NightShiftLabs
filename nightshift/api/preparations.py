"""Persist local rehearsal receipts and project verified A02 archive checkpoints."""
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Header, Request
from typing import Annotated

from nightshift.contracts import ExperimentResult, Text
from nightshift.evidence import ArtifactArchive
from nightshift.evidence.archive import atomic, json_bytes, locked, utc_now
from nightshift.orchestration.interfaces import Checkpoint
from nightshift.storage._data import check_content
from .errors import Problem

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "tests" / "a02" / "practice" / "reader-state.json"
IDENTIFIER = re.compile(r"[A-Za-z0-9._:-]{1,250}")
DIGEST = re.compile(r"[a-f0-9]{64}")
SOURCES = {"protocol", "development", "local_mock", "injected_fault", "estimate"}
Key = Annotated[Text, Header(alias="Idempotency-Key")]


def hash_value(value):
    return hashlib.sha256(json_bytes(value)).hexdigest()


def receipt(directory):
    data = json.loads((directory / "receipt.json").read_bytes())
    return {key: data[key] for key in ("preparation_id", "experiment_id", "source")}


@contextmanager
def worker_lock(directory):
    # The child inherits this file description across exec. OS close-on-exit
    # releases the lock even for a killed worker or a reloaded ASGI parent.
    with (directory / "worker.lock").open("a") as out:
        fcntl.flock(out, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield out


def active(directory):
    try:
        with worker_lock(directory):
            return False
    except BlockingIOError:
        return True


def launch(directory, lock):
    env = {"PATH": os.defpath, "HOME": str(directory / "runtime-home"), "DEVICE_SET": "sim-1",
           "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "PREFECT_SERVER_ANALYTICS_ENABLED": "false"}
    process = subprocess.Popen([sys.executable, "-m", "nightshift.api.preparations", str(directory)],
                               cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, pass_fds=(lock.fileno(),), start_new_session=True)
    threading.Thread(target=process.wait, daemon=True).start()


def create(root, experiment, actor, key):
    if experiment["mode"] != "local_mock":
        raise Problem(403, "local_only", "Agent rehearsals require a local mock experiment.")
    protocol = experiment["protocol_text"]
    check_content(protocol)
    if len(protocol.encode()) > 128 * 1024:
        raise Problem(422, "protocol_too_large", "A rehearsal accepts up to 128 KiB of protocol text.")
    eid = experiment["experiment_id"]
    owner = root / hash_value(eid)
    prep_id = hash_value([eid, actor, key])
    directory = owner / prep_id
    with locked(root):
        if (directory / "receipt.json").is_file():
            return receipt(directory)
        running = [path for path in root.glob("*/*/worker.lock")
                   if not (path.parent / "finished").exists() and active(path.parent)]
        if len(running) >= 2 or any(path.parent.parent == owner for path in running):
            raise Problem(409, "preparation_busy", "A local rehearsal is already using this experiment or worker.")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with worker_lock(directory) as lock:
            public = {"preparation_id": prep_id, "experiment_id": eid, "source": "local_mock"}
            atomic(directory / "protocol.txt", protocol.encode())
            atomic(directory / "receipt.json", json_bytes({**public, "created_at": utc_now(), "protocol_sha256":
                   hashlib.sha256(protocol.encode()).hexdigest()}))
            launch(directory, lock)
            return public


def run_child(directory):
    meta = json.loads((directory / "receipt.json").read_bytes())
    if not DIGEST.fullmatch(directory.name) or directory.name != meta["preparation_id"] or meta["source"] != "local_mock":
        raise ValueError("Invalid local receipt")
    protocol_path = directory / "protocol.txt"
    if hashlib.sha256(protocol_path.read_bytes()).hexdigest() != meta["protocol_sha256"]:
        raise ValueError("Original protocol changed")

    def isolate(event, args):
        if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "os.exec", "os.system", "subprocess.Popen"}:
            raise PermissionError("External services and commands are disabled for this reader fixture")

    signal.alarm(90)
    sys.addaudithook(isolate)
    from nightshift.orchestration.interfaces import Limits
    from nightshift.runner import run_protocol
    result = run_protocol(protocol_path, state_path=STATE, output_dir=directory / "w90-reader-rehearsal",
                          archive_root=directory / "archive", device_set="sim-1", experiment_id=meta["experiment_id"],
                          model=None, use_openai=False, limits=Limits(max_plans=3, max_repairs=2, max_seconds=60))
    atomic(directory / "finished", json_bytes({"run_id": result.checkpoint.run_id}))


def project(directory, experiment):
    eid = experiment["experiment_id"]
    meta = json.loads((directory / "receipt.json").read_bytes())
    if (meta["preparation_id"] != directory.name or meta["experiment_id"] != eid or meta["source"] != "local_mock"
            or meta["protocol_sha256"] != hashlib.sha256(experiment["protocol_text"].encode()).hexdigest()):
        raise ValueError("Receipt identity mismatch")
    public = {**receipt(directory), "created_at": meta["created_at"], "status": "running", "run_id": None,
              "stage": None, "blocked_at": None, "error_code": None, "plan_attempts": None, "repairs": None,
              "versions": [], "checkpoints": [], "artifacts": [], "report": None}
    # Sample liveness before reading. An in-flight writer can finish during this read.
    alive = active(directory)
    archive = ArtifactArchive(directory / "archive")
    runs = list((archive.root / "runs").glob("*"))
    try:
        if len(runs) > 1:
            raise ValueError("Ambiguous preparation")
        if runs:
            run = runs[0].name
            if str(UUID(run)) != run or runs[0].resolve() != runs[0]:
                raise ValueError("Invalid preparation identity")
            public["run_id"] = run
            for entry_file in runs[0].glob("[0-9]" * 8 + ".json"):
                if entry_file.resolve() != entry_file:
                    raise ValueError("Invalid archive entry file")
                digest = json.loads(entry_file.read_bytes())["sha256"]
                if not DIGEST.fullmatch(digest):
                    raise ValueError("Invalid artifact hash")
                obj = archive.root / "objects" / digest[:2] / (digest + ".json")
                if obj.resolve() != obj:
                    raise ValueError("Invalid archive object path")
            for index, (entry, payload) in enumerate(archive.read(run), 1):
                digest = entry["sha256"]
                if (entry["run_id"] != run or entry["sequence"] != index or entry["source"] not in SOURCES
                        or not IDENTIFIER.fullmatch(entry["kind"]) or entry["artifact"] != f"objects/{digest[:2]}/{digest}.json"):
                    raise ValueError("Invalid archive entry")
                datetime.fromisoformat(entry["timestamp"])
                public["artifacts"].append({k: entry[k] for k in ("sequence", "kind", "source", "sha256", "timestamp")})
                if entry["kind"] == "orchestration.checkpoint":
                    point = Checkpoint.model_validate_json(json.dumps(payload))
                    if (point.experiment_id, point.run_id, point.mode) != (eid, run, "local_mock"):
                        raise ValueError("Checkpoint belongs to another preparation")
                    ids = [p.plan_version for p in point.versions]
                    if any(p.experiment_id != eid or not IDENTIFIER.fullmatch(p.plan_version) for p in point.versions):
                        raise ValueError("Invalid preparation lineage")
                    safe = [point.stage, point.blocked_at, point.error.code if point.error else None]
                    if any(value is not None and not IDENTIFIER.fullmatch(value) for value in safe):
                        raise ValueError("Invalid stage metadata")
                    state = {"stage": point.stage, "plan_attempts": point.plan_attempts, "repairs": point.repairs,
                             "versions": ids}
                    public["checkpoints"].append({"sequence": index, "timestamp": entry["timestamp"], **state})
                    public.update(state, blocked_at=point.blocked_at, error_code=safe[-1])
                    if point.report:
                        report = ExperimentResult.model_validate_json(point.report.model_dump_json())
                        if ((report.experiment_id, report.source, report.run_id) != (eid, "local_mock", point.receipt)
                                or report.plan_version not in ids):
                            raise ValueError("Report belongs to another preparation")
                        public["report"] = report.model_dump(mode="json")
        final = directory / "finished"
        if final.exists():
            if json.loads(final.read_bytes())["run_id"] != public["run_id"]:
                raise ValueError("Invalid terminal receipt")
            public["status"] = "completed" if public["stage"] == "REPORT" else "blocked"
        elif not alive:
            public["status"] = "interrupted"
        check_content(public)
    except (ValueError, KeyError, TypeError, OSError):
        # Never publish a partial chain as verified after integrity failure.
        public.update(status="invalid_evidence", run_id=None, stage=None, blocked_at=None, error_code=None,
                      plan_attempts=None, repairs=None, versions=[], checkpoints=[], artifacts=[], report=None)
    return public


def preparation_router(db, root):
    root = Path(root).resolve()
    router = APIRouter(prefix="/api/experiments", tags=["Local agent rehearsal"])

    @router.post("/{experiment_id}/agent-preparations", status_code=202)
    def prepare(experiment_id: str, request: Request, key: Key):
        experiment = db().get_experiment(experiment_id)
        actor = getattr(request.state, "nightshift_caller", "local-workbench")
        return create(root, experiment, actor, key)

    @router.get("/{experiment_id}/agent-preparations")
    def preparations(experiment_id: str):
        experiment = db().get_experiment(experiment_id)
        if experiment["mode"] != "local_mock":
            return []
        rows = [project(p.parent, experiment) for p in (root / hash_value(experiment_id)).glob("*/receipt.json")]
        return sorted(rows, key=lambda row: row["created_at"], reverse=True)

    return router


if __name__ == "__main__":
    run_child(Path(sys.argv[1]).resolve())
