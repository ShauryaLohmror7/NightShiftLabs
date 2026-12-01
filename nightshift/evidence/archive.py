"""Content-addressed scientific artifacts and run checkpoints, suitable for offline readback."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

SOURCES = {"protocol", "development", "openai", "local_mock", "injected_fault", "estimate", "platform", "replay"}
SECRET_NAMES = {"authorization", "client_secret", "openai_api_key", "access_token", "refresh_token", "api_key",
                "password", "private_key"}
SECRET_VALUE = re.compile(r"(?:\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|\bBearer\s+[A-Za-z0-9._~+/-]{16,})")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def identifier(text: str):
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", text):
        raise ValueError("Invalid archive identifier")
    return text


def json_bytes(value: Any):
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    def check(obj):
        if isinstance(obj, dict):
            for key, item in obj.items():
                if not isinstance(key, str) or key.lower() in SECRET_NAMES:
                    raise ValueError("Private or invalid field in artifact")
                check(item)
        elif isinstance(obj, (tuple, list)):
            for item in obj:
                check(item)
        elif isinstance(obj, str) and SECRET_VALUE.search(obj):
            raise ValueError("Credential-like text in artifact")
    check(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def locked(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    # Lock the directory itself; a checkout or replay export needs no tracked lock files.
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


class ArtifactArchive:
    """Pass the evidence root; one archive may hold many experiments and many runs."""
    def __init__(self, root: Path | str):
        self.root = Path(root)

    def record(self, run_id: str, kind: str, payload: Any, *, source: str) -> dict:
        run = self.root / "runs" / identifier(run_id)
        identifier(kind)
        if source not in SOURCES:
            raise ValueError("Unknown evidence source")
        data = json_bytes(payload)
        digest = hashlib.sha256(data).hexdigest()
        dest = self.root / "objects" / digest[:2] / (digest + ".json")
        if not dest.exists():
            atomic(dest, data)
        with locked(run):
            history = sorted(run.glob("[0-9]" * 8 + ".json"))
            if history:
                last = json.loads(history[-1].read_bytes())
                if (kind, source, digest) == (last["kind"], last["source"], last["sha256"]):
                    return last
            sequence = len(history) + 1
            entry = {"schema_version": "1", "run_id": run_id, "sequence": sequence, "timestamp": utc_now(),
                     "kind": kind, "source": source, "sha256": digest, "artifact": dest.relative_to(self.root).as_posix()}
            atomic(run / f"{sequence:08d}.json", json_bytes(entry) + b"\n")
        return entry

    def checkpoint(self, snapshot) -> dict:
        # Planning against platform mode is a development activity. Only individual observations carry platform origin.
        return self.record(snapshot.run_id, "orchestration.checkpoint", snapshot, source="development")

    def read(self, run_id: str):
        run = self.root / "runs" / identifier(run_id)
        for file in sorted(run.glob("[0-9]" * 8 + ".json")):
            entry = json.loads(file.read_bytes())
            digest = entry["sha256"]
            if not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError("Invalid artifact hash")
            data = (self.root / "objects" / digest[:2] / (digest + ".json")).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Archived artifact content changed")
            yield entry, json.loads(data)

    def record_workflow(self, run_id: str, directory: Path) -> dict:
        """Keep exactly the generated source and package manifests; exclude virtualenvs, logs and local configuration."""
        files = [directory / "pyproject.toml", *sorted((directory / "src").rglob("*.py"))]
        if (directory / "uv.lock").is_file():
            files.append(directory / "uv.lock")
        if len(files) < 2 or not (directory / "src").is_dir():
            raise ValueError("Expected a compiled workflow package")
        package = {}
        for file in files:
            if file.is_symlink() or not file.resolve().is_relative_to(directory.resolve()):
                raise ValueError("Workflow artifact outside package")
            package[file.relative_to(directory).as_posix()] = file.read_text(encoding="utf-8")
        return self.record(run_id, "compiled.workflow", {"slug": directory.name, "files": package}, source="development")
