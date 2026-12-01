"""Verify what the organizer's offline packaging functions will hand to the runner."""

from pathlib import Path
import runpy
import subprocess
import sys
from zipfile import ZipFile


def test_deploy_bundle_and_device_scope(monkeypatch, tmp_path):
    root = Path(__file__).resolve().parents[2]
    deploy = runpy.run_path(str(root / "scripts/deploy.py"))
    package = deploy["discover_workflows"]()["w08-five-plates"]
    metadata = deploy["load_identity"](package)
    assert metadata["display_name"] == "Level 7"
    assert all(not deploy["foreign_device_names"](package, scope) for scope in deploy["known_device_sets"]())
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    archive = deploy["build_bundle"](package, metadata, "sim-4")
    with ZipFile(archive) as bundle:
        entrypoint = deploy["bundle_entrypoint"](package, metadata)
        assert entrypoint == "w08-five-plates/src/w08_five_plates/workflow.py:five_plates_flow"
        assert entrypoint.split(":")[0] in bundle.namelist()
        bundle.extractall(tmp_path)

    # A fresh interpreter loads the deployed modules and embedded fixture scope from the archive.
    probe = """
import inspect
import sys
from pathlib import Path
root = Path.cwd()
sys.path[:0] = [str(root), str(root / "w08-five-plates/src")]
from shared.devices import current_device_set
from w08_five_plates.workflow import five_plates_flow
assert current_device_set() == "sim-4"
assert five_plates_flow.name == "Workflow: Five plates"
assert not inspect.signature(five_plates_flow).parameters
"""
    subprocess.run([sys.executable, "-I", "-c", probe], cwd=tmp_path, check=True)
