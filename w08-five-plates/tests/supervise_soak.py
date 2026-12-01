"""Launch exactly one detached, credential-free Level 7 real-clock mock run per invocation."""

import argparse
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
TESTS = Path(__file__).resolve().parent


def utc():
    return datetime.now(UTC).isoformat()


def supervise(directory):
    status = {"source": "local_mock", "status": "starting", "supervisor_pid": os.getpid(), "started_at": utc()}

    def save():
        status["updated_at"] = utc()
        tmp = directory / "status.tmp"
        tmp.write_text(json.dumps(status, indent=2) + "\n")
        tmp.replace(directory / "status.json")

    manifest = json.loads((directory / "manifest.json").read_text())
    status.update(timing_profile=manifest["timing_profile"], after=manifest["after"])
    save()
    try:
        if manifest["after"]:
            status.update(status="queued")
            save()
            predecessor = Path(manifest["after"]) / "status.json"
            while json.loads(predecessor.read_text())["status"] not in {"passed", "failed"}:
                time.sleep(15)
                save()
        with (directory / "pytest.log").open("w") as log:
            child = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-c",
                    str(ROOT / "pytest.ini"),
                    "--confcutdir",
                    str(directory / "snapshot/tests"),
                    "-q",
                    "--color=no",
                    "--tb=short",
                    str(directory / "snapshot/tests/soak_five_plates.py"),
                ],
                cwd=directory / "snapshot",
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            status.update(status="running", pytest_pid=child.pid, pytest_started_at=utc())
            save()
            while child.poll() is None:
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    save()
        status.update(
            status="passed" if child.returncode == 0 and (directory / "verified.json").is_file() else "failed",
            exit_code=child.returncode,
            ended_at=utc(),
        )
    except BaseException as exc:
        status.update(status="failed", error=str(exc), ended_at=utc())
        raise
    finally:
        save()
    return int(status["status"] != "passed")


def launch(profile, after):
    artifacts = TESTS / "soak-artifacts"
    if after:
        after = after.resolve()
        if after.parent != artifacts or not (after / "status.json").is_file():
            msg = "--after must name an existing A07 soak artifact directory"
            raise SystemExit(msg)
    for heartbeat in artifacts.glob("*/status.json"):
        state = json.loads(heartbeat.read_text())["status"]
        if state in {"starting", "running", "queued"} and heartbeat.parent != after:
            msg = f"Another local soak is active: {heartbeat.parent}"
            raise SystemExit(msg)
    directory = TESTS / "soak-artifacts" / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}")
    directory.mkdir(parents=True, exist_ok=False)
    for name in ("home", "tmp"):
        (directory / name).mkdir()
    snapshot = directory / "snapshot"
    shutil.copytree(ROOT / "w08-five-plates/src", snapshot / "src", ignore=shutil.ignore_patterns("__pycache__"))
    (snapshot / "tests").mkdir()
    for name in ("conftest.py", "soak_five_plates.py", "reviewed_timing.py", "reviewed_v5_timings.json"):
        shutil.copyfile(TESTS / name, snapshot / "tests" / name)
    # Pin the tested shared wrappers and in-process Prefect harness for a queued launch as well.
    shutil.copytree(ROOT / "shared/src/shared", snapshot / "shared", ignore=shutil.ignore_patterns("__pycache__"))
    (snapshot / "tests/a06").mkdir()
    for name in ("__init__.py", "_prefect_api.py"):
        shutil.copyfile(ROOT / "tests/a06" / name, snapshot / "tests/a06" / name)
    hashes = {
        str(path.relative_to(snapshot)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(snapshot.rglob("*"))
        if path.is_file()
    }
    manifest = {
        "source": "local_mock",
        "timing_profile": profile,
        "after": str(after) if after else None,
        "sha256": hashes,
    }
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    env = {
        "HOME": str(directory / "home"),
        "TMPDIR": str(directory / "tmp"),
        "PATH": "/usr/bin:/bin",
        "LANG": "en_US.UTF-8",
        "PYTHONPATH": os.pathsep.join(map(str, (snapshot / "src", snapshot, snapshot / "tests", ROOT))),
        "PYTHONUNBUFFERED": "1",
        "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
        "PREFECT_HOME": str(directory / "home"),
        "NIGHTSHIFT_L7_SOAK": "1",
        "NIGHTSHIFT_L7_PROFILE": profile,
        "NIGHTSHIFT_L7_ARTIFACTS": str(directory),
    }
    with (directory / "supervisor.log").open("w") as log:
        proc = subprocess.Popen(
            [sys.executable, __file__, "--worker", str(directory)],
            env=env,
            cwd=ROOT,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    sys.stdout.write(
        json.dumps({"source": "local_mock", "supervisor_pid": proc.pid, "directory": str(directory)}) + "\n"
    )


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        sys.exit(supervise(Path(sys.argv[2])))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["conservative-fixture", "reviewed-v5"], default="conservative-fixture")
    parser.add_argument("--after", type=Path, help="Wait for this preceding local soak to reach a terminal state")
    args = parser.parse_args()
    launch(args.profile, args.after)
