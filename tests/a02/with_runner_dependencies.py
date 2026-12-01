"""Run an offline composition gate before the remaining role packages reach this branch.

Usage: python tests/a02/with_runner_dependencies.py {cli|pytest} ...
Read the integrated role modules, A13 scheduler and B04 store from pinned Git objects.
Only the named packages are overlaid, inside a temporary directory.
"""

import io
import runpy
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def unpack(ref, paths, destination):
    data = subprocess.check_output(["git", "archive", ref, *paths], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(destination, filter="data")


def main():
    import nightshift
    import shared

    command, *args = sys.argv[1:]
    with TemporaryDirectory() as temp:
        sandbox = Path(temp)
        packages = (
            "capabilities",
            "compiler",
            "chaos",
            "evidence",
            "guardian",
            "intake",
            "local_execution",
            "model_api",
            "planning",
            "recovery",
            "resilience",
            "scheduling",
            "verification",
        )
        unpack("513f6ae", ["shared/src/shared", *("nightshift/" + p for p in packages)], sandbox)
        unpack("0527c17", ["nightshift/storage"], sandbox)
        overlay = sandbox / "nightshift"
        nightshift.__path__.insert(0, str(overlay))
        shared.__path__.insert(0, str(sandbox / "shared/src/shared"))
        if command == "cli":
            sys.argv = ["nightshift.runner", *args]
            runpy.run_module("nightshift.runner", run_name="__main__")
        if command == "pytest":
            import pytest

            return pytest.main(args)
        msg = "Expected cli or pytest"
        raise SystemExit(msg)


if __name__ == "__main__":
    raise SystemExit(main())
