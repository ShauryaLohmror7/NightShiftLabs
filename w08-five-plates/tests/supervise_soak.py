"""Launch exactly one detached, credential-free Level 7 real-clock mock run per invocation."""

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import subprocess
import sys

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

    save()
    try:
        with (directory / "pytest.log").open("w") as log:
            child = subprocess.Popen(
                [sys.executable, "-m", "pytest", "-q", "--color=no", "--tb=short", str(TESTS / "soak_five_plates.py")],
                cwd=ROOT,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            status.update(status="running", pytest_pid=child.pid)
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


def launch():
    directory = TESTS / "soak-artifacts" / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}")
    directory.mkdir(parents=True, exist_ok=False)
    for name in ("home", "tmp"):
        (directory / name).mkdir()
    env = {
        "HOME": str(directory / "home"),
        "TMPDIR": str(directory / "tmp"),
        "PATH": "/usr/bin:/bin",
        "LANG": "en_US.UTF-8",
        "PYTHONPATH": os.pathsep.join(map(str, (ROOT, ROOT / "w08-five-plates/src", ROOT / "shared/src"))),
        "PYTHONUNBUFFERED": "1",
        "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
        "PREFECT_HOME": str(directory / "home"),
        "NIGHTSHIFT_L7_SOAK": "1",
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
    if len(sys.argv) != 1:
        sys.exit("Usage: python supervise_soak.py")
    launch()
