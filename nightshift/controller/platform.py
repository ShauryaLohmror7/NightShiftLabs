"""Adapter for the event checkout and its official deploy/run commands."""

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import dotenv_values
from scripts import deploy

ROOT = Path(__file__).resolve().parents[2]
EVENT_CLOSE = datetime(2026, 12, 1, 16, 15, tzinfo=ZoneInfo("Europe/Berlin"))


def reviewed_revision(root: Path, slug: str) -> str:
    """Fingerprint the inputs shipped by the official bundler and its runtime manifests."""
    if not re.fullmatch(r"w\d+-[a-z0-9]+(?:-[a-z0-9]+)*", slug) or not (root / slug / "pyproject.toml").is_file():
        raise ValueError("Unknown workflow slug")
    paths = [root / "shared/pyproject.toml", root / "scripts/deploy.py", root / "scripts/run.py"]
    for directory in (root / slug, root / "shared/src/shared"):
        paths.extend(
            path
            for path in directory.rglob("*")
            if path.is_file() and not deploy._excluded(path.relative_to(directory))
        )
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


class OfficialPlatform:
    source = "platform"
    database = ROOT / ".env.controller/db.sqlite3"

    def __init__(self, team: str, device_set: str):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", team) or not re.fullmatch(r"sim-(?:[1-9]|10)", device_set):
            raise ValueError("Invalid team or device set")
        self.assignment = (team, device_set)

    def _environment(self) -> dict[str, str]:
        # Only the designated controller invokes this adapter. Never emit credential values.
        values = dotenv_values(ROOT / ".env", interpolate=False)
        if (values.get("TEAM_NAME"), values.get("DEVICE_SET")) != self.assignment:
            raise PermissionError("Controller .env does not match the confirmed team and device set")
        template = dotenv_values(ROOT / ".env.example", interpolate=False)
        realm = template["AUTH_URL"].removesuffix("/.well-known/openid-configuration")
        if (values.get("BASE_URL") or "").rstrip("/") != template["BASE_URL"].rstrip("/") or (
            (values.get("AUTH_URL") or "").rstrip("/") not in {template["AUTH_URL"], realm + "/protocol/openid-connect"}
        ):
            raise PermissionError("Expected the assigned event tenant and login endpoint")
        keys = ("TEAM_NAME", "DEVICE_SET", "BASE_URL", "AUTH_URL", "CLIENT_ID", "CLIENT_SECRET")
        if not all(values.get(key) for key in keys):
            raise PermissionError("Controller credentials are incomplete")
        return {**os.environ, **{key: values[key] for key in keys}}

    def _run(self, argv: list[str], *, mutate: bool = False) -> str:
        if mutate and datetime.now(EVENT_CLOSE.tzinfo) >= EVENT_CLOSE:
            raise PermissionError("The organizer scoring window has begun")
        result = subprocess.run(argv, cwd=ROOT, env=self._environment(), text=True, capture_output=True, timeout=360)
        if result.returncode:
            # Errors can contain authentication responses. Keep them out of receipts and API errors.
            raise RuntimeError(f"Official command exited {result.returncode}. Reconcile before repeating a mutation.")
        return result.stdout

    def preflight(self, slug: str, revision: str) -> None:
        self._environment()
        if reviewed_revision(ROOT, slug) != revision:
            raise PermissionError("Current checkout differs from the approved revision")
        if datetime.now(EVENT_CLOSE.tzinfo) >= EVENT_CLOSE:
            raise PermissionError("The organizer scoring window has begun")

    def deploy(self, slug: str) -> None:
        self._run(["uv", "run", "scripts/deploy.py", slug], mutate=True)

    def start(self, slug: str, run_id: str) -> str:
        output = self._run(["uv", "run", "scripts/run.py", "start", slug, "--name", run_id], mutate=True)
        match = re.search(r"^run ([a-zA-Z0-9_-]+) started \(", output, re.MULTILINE)
        if not match:
            raise RuntimeError("Run ID missing from official start receipt")
        return match[1]

    def observe(self, platform_id: str, run_id: str, slug: str) -> dict:
        # Use the official read helpers for JSON forms, log IDs and untruncated measurements.
        output = self._run([sys.executable, "-m", "nightshift.controller.observe", platform_id, run_id, slug])
        return json.loads(output)

    def observe_started(self, platform_id: str, run_id: str, slug: str) -> dict:
        output = self._run([sys.executable, "-m", "nightshift.controller.observe", platform_id, run_id, slug, "started"])
        return json.loads(output)

    def resume(self, platform_id: str, answers: dict) -> None:
        self._run(["uv", "run", "scripts/run.py", "resume", platform_id, "--data", json.dumps(answers)], mutate=True)
