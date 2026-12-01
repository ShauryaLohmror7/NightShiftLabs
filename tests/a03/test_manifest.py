"""Reproduce the evidence chain using an isolated Git checkout and real pytest JUnit XML."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nightshift.contracts import ExperimentSpec
from nightshift.evidence.manifest import main, publish, read_junit
from nightshift.intake import extract_spec

ROOT = Path(__file__).resolve().parents[2]


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def commit(repo):
    git(repo, "add", ".")
    git(repo, "-c", "user.name=Local fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "snapshot")


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    git(root, "init", "-q")
    pkg = root / "w42-audit"
    pkg.mkdir()
    (pkg / "pyproject.toml").write_text(
        '[project]\nname="w42-audit"\nversion="0.1.0"\n[tool.unitelabs.workflow]\n'
        'display_name="Level 5"\nentrypoint="workflow.py:manual_read_flow"\n'
    )
    (pkg / "uv.lock").write_text("version = 1\n")
    src = pkg / "src" / "audit"
    src.mkdir(parents=True)
    (src / "workflow.py").write_text(
        '@workflow(name="fixture")\nasync def manual_read_flow():\n    await phase_read()\n'
    )
    (src / "read.py").write_text('@phase(name="Read")\nasync def phase_read():\n    pass\n')
    (root / "challenges").mkdir()
    text = (ROOT / "challenges/level-5-manual-read.md").read_text().replace("\n", "\r\n")
    (root / "challenges/level-5-manual-read.md").write_bytes(text.encode())
    (root / "shared").mkdir()
    (root / "shared" / "shared.py").write_text('VALUE = "測"\n')
    commit(root)
    return root


def resolve(dev, ref):
    raw = (dev / ref["artifact"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ref["sha256"]
    return json.loads(raw)


def test_cli_committed_package_and_canonical_spec(checkout, tmp_path):
    pkg = checkout / "w42-audit"
    dev = checkout / "evidence/development"
    status = dev / "level-5/status.json"
    status.parent.mkdir(parents=True)
    status.write_bytes(b'{"stage":"test sentinel"}')
    # A symlink at an excluded name must never be dereferenced.
    (pkg / ".env").symlink_to(tmp_path / "absent")
    (pkg / ".venv").mkdir()
    (pkg / ".venv/private.txt").write_text("excluded sentinel")
    assert main(["--repo", str(checkout)]) == 0
    file = dev / "level-5/artifacts.json"
    index = json.loads(file.read_bytes())
    original = file.read_bytes()
    assert index["local_validation"] == []
    assert index["git_revision"] == git(checkout, "rev-parse", "HEAD").decode().strip()
    assert resolve(dev, index["manifest"]) == {k: v for k, v in index.items() if k != "manifest"}
    text = (checkout / index["protocol"]["path"]).read_bytes()
    assert index["protocol"]["sha256"] == hashlib.sha256(text).hexdigest()
    spec = ExperimentSpec.model_validate_json((dev / index["spec"]["artifact"]).read_bytes())
    assert spec == extract_spec("level-5", text.decode())
    assert all(text.decode()[r.source.start : r.source.end] == r.source.quote for r in spec.requirements)
    workflow = resolve(dev, index["workflow"])
    assert (workflow["directory"], workflow["display_name"]) == ("w42-audit", "Level 5")
    (phase,) = workflow["phases"]
    assert (phase["symbol"], phase["line"], phase["end_line"]) == ("phase_read", 1, 3)
    records = workflow["files"] + resolve(dev, workflow["shared_package"])["files"]
    assert {r["path"] for r in records} == {
        "w42-audit/src/audit/read.py",
        "w42-audit/src/audit/workflow.py",
        "w42-audit/uv.lock",
        "w42-audit/pyproject.toml",
        "shared/shared.py",
    }
    for record in records:
        raw = git(checkout, "show", f"{index['git_revision']}:{record['path']}")
        assert raw == git(checkout, "cat-file", "blob", record["git_blob"])
        assert hashlib.sha256(raw).hexdigest() == record["sha256"] and "working_tree_text" not in record
    assert phase["source_sha256"] == next(r["sha256"] for r in records if r["path"] == phase["path"])
    assert not list(dev.glob("level-1"))
    before = sorted(dev.rglob("*.json"))
    assert main(["--repo", str(checkout)]) == 0
    assert before == sorted(dev.rglob("*.json")) and file.read_bytes() == original
    assert status.read_bytes() == b'{"stage":"test sentinel"}'


def test_real_junit_records_and_changed_sources(checkout, tmp_path):
    testfile = tmp_path / "test_local.py"
    testfile.write_text(
        "import pytest\n\ndef test_ok(): pass\n"
        'def test_failed(): pytest.fail("output must stay private")\n'
        'def test_skip(): pytest.skip("output must stay private")\n'
        '@pytest.fixture\ndef unavailable(): raise RuntimeError("private setup output")\n'
        "def test_error(unavailable): pass\n"
    )
    xml = tmp_path / "actual.xml"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", testfile.name, f"--junitxml={xml}"],
        cwd=tmp_path,
        env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 1 and xml.is_file()
    dev = tmp_path / "development"
    (path,) = publish(checkout, dev, junit={5: [xml]})
    index = json.loads(path.read_bytes())
    (ref,) = index["local_validation"]
    data = resolve(dev, ref)
    assert data["xml_sha256"] == hashlib.sha256(xml.read_bytes()).hexdigest()
    assert ref["source"] == data["source"] == "local_mock"
    assert data["counts"] == {"passed": 1, "failed": 1, "skipped": 1, "error": 1}
    assert [c["outcome"] for c in data["cases"]] == ["passed", "failed", "skipped", "error"]
    assert all(c["duration_s"] >= 0 for c in data["cases"])
    assert data["suites"][0]["timestamp"] and data["suites"][0]["duration_s"] >= 0
    assert "private" not in json.dumps(data)
    publish(checkout, dev, junit={5: [xml]})
    assert json.loads(path.read_bytes()) == index
    (checkout / "unrelated.md").touch()
    commit(checkout)
    publish(checkout, dev)
    assert json.loads(path.read_bytes())["local_validation"] == [ref]
    changed = checkout / "w42-audit/src/audit/read.py"
    changed.write_text(changed.read_text() + "# revised source\n")
    publish(checkout, dev)
    new = json.loads(path.read_bytes())
    assert new["local_validation"] == [] and new["inputs"] != index["inputs"]
    (record,) = [r for r in resolve(dev, new["workflow"])["files"] if r["path"].endswith("read.py")]
    assert "git_blob" not in record and record["working_tree_text"] == changed.read_text()
    assert resolve(dev, index["manifest"])["local_validation"] == [ref]


def test_lock_and_symlink_are_never_copied(checkout, tmp_path):
    dev = tmp_path / "development"
    (path,) = publish(checkout, dev)
    before = path.read_bytes()
    (checkout / "w42-audit/uv.lock").write_text("uncommitted lockfile\n")
    with pytest.raises(ValueError, match=r"Commit .*uv\.lock"):
        publish(checkout, dev)
    assert path.read_bytes() == before
    git(checkout, "restore", "w42-audit/uv.lock")
    (checkout / "w42-audit/linked.txt").symlink_to(checkout / "shared/shared.py")
    with pytest.raises(ValueError, match="regular source file"):
        publish(checkout, dev)
    assert path.read_bytes() == before


def test_reject_invalid_bindings_and_reports(checkout, tmp_path):
    dev = tmp_path / "development"
    report = tmp_path / "bad.xml"
    report.write_text("<other/>")
    with pytest.raises(ValueError, match="JUnit"):
        publish(checkout, dev, junit={5: [report]})
    with pytest.raises(ValueError, match="installed"):
        publish(checkout, dev, levels=[2])
    report.write_text('<testsuite><testcase name="bad" time="NaN"/></testsuite>')
    with pytest.raises(ValueError, match="duration"):
        read_junit(report)
    with pytest.raises(SystemExit) as exc:
        main(["--repo", str(checkout), "--junit", "missing-level"])
    assert exc.value.code == 1 and not dev.exists()
