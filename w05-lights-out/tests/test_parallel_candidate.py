"""Apply the proposed source diff only in a temporary Level 4 package and exercise both graphs."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

PACKAGE = Path(__file__).resolve().parents[1]
APPROVED = "33ec13f207a41367ca7ec873fba628d41f3f5be3f2afeb0fdcb7e2b087a07821"


def test_serial_and_parallel_candidate(tmp_path):
    inputs = [PACKAGE / "pyproject.toml", PACKAGE / "uv.lock", *sorted((PACKAGE / "src").rglob("*.py"))]
    files = {f.relative_to(PACKAGE).as_posix(): f.read_text(encoding="utf-8") for f in inputs}
    archive = json.dumps(
        {"slug": PACKAGE.name, "files": files}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    assert hashlib.sha256(archive.encode()).hexdigest() == APPROVED, (
        "Rebase and review candidate against new A15 source"
    )
    shutil.copytree(PACKAGE / "src", tmp_path / "src", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "tests").mkdir()
    shutil.copy(PACKAGE / "pyproject.toml", tmp_path)
    for name in ("test_local_entrypoint.py", "parallel_probe.py"):
        shutil.copy(PACKAGE / "tests" / name, tmp_path / "tests")
    reports = {}
    for variant in ("serial", "candidate"):
        if variant == "candidate":
            subprocess.run(
                ["patch", "-p1", "-F", "0", "-i", str(PACKAGE / "tests/parallel_candidate/stage-cw.patch")],
                cwd=tmp_path,
                check=True,
                capture_output=True,
            )
        report = tmp_path / f"{variant}.json"
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join(map(str, (tmp_path / "src", PACKAGE.parent / "shared/src"))),
            "LIGHTS_OUT_TEST_ENGINE": "offline",
            "L4_VARIANT": variant,
            "L4_EVIDENCE_ROOT": str(PACKAGE.parent / "evidence/platform"),
            "L4_CLOCK_REPORT": str(report),
        }
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "--color=no",
            "-p",
            "no:cacheprovider",
            str(tmp_path / "tests/parallel_probe.py"),
        ]
        cmd.extend(["-c", str(PACKAGE.parent / "pytest.ini")])
        if variant == "serial":
            cmd.extend(["-k", "makespan"])
        else:
            cmd.append(str(tmp_path / "tests/test_local_entrypoint.py"))
        result = subprocess.run(cmd, cwd=tmp_path, env=env, text=True, capture_output=True, timeout=60, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        sys.stdout.write(f"{variant} checks: {result.stdout.strip().splitlines()[-1]}\n")
        reports[variant] = json.loads(report.read_bytes())
    serial, candidate = reports.values()
    gain = serial["makespan_s"] - candidate["makespan_s"]
    assert gain == pytest.approx(candidate["cw_robot_s"] + candidate["cw_loader_s"])
    assert candidate["mix_s"] >= gain > 0
    sys.stdout.write(json.dumps({"serial": serial, "candidate": candidate, "saving_s": gain}, sort_keys=True) + "\n")
