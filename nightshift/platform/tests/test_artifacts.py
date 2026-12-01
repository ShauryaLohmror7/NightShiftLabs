import hashlib
import json
from pathlib import Path
from shutil import copyfile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.platform.artifacts import catalog_artifacts, published_artifacts
from nightshift.platform.levels import level_router


ROOT = Path(__file__).resolve().parents[3]


def test_all_published_level_manifests_resolve_to_exact_objects(monkeypatch):
    monkeypatch.setattr("nightshift.platform.levels.snapshot_root", lambda root: root)
    app = FastAPI()
    app.include_router(level_router(ROOT))
    client = TestClient(app)
    for level in range(1, 8):
        index, objects = published_artifacts(ROOT, level)
        assert [ref["kind"] for ref in index["objects"]][:3] == ["workflow.source_manifest", "workflow.source", "experiment.spec"]
        for ref in index["objects"]:
            response = client.get(ref["href"])
            assert response.content == objects[ref["sha256"]]
            assert hashlib.sha256(response.content).hexdigest() == ref["sha256"]
        assert next(ref for ref in index["objects"] if ref["kind"] == "pytest.junit")["source"] == "local_mock"
        assert {ref["kind"] for ref in index["objects"] if ref.get("group") == "review"} == {
            "plan", "reviewed.checkpoint", "package.review"}
        for ref in index["objects"]:
            if ref.get("group") == "controller":
                assert ref["source"] == "platform" and ref["run_id"]
    other_level = next(ref for ref in index["objects"] if ref["kind"] == "experiment.spec")
    assert client.get("/api/levels/1/artifacts/" + other_level["sha256"]).status_code == 404
    assert catalog_artifacts(ROOT, 8) == (None, False)


def test_changed_object_invalidates_a_manifest(tmp_path):
    source = ROOT / "evidence/development"
    target = tmp_path / "evidence/development"
    pointer = Path("level-1/artifacts.json")
    data = json.loads((source / pointer).read_bytes())
    paths = [pointer, *(Path(ref["artifact"]) for ref in
                        [data["manifest"], data["workflow"], data["spec"], *data["local_validation"]])]
    for relative in paths:
        (target / relative).parent.mkdir(parents=True, exist_ok=True)
        copyfile(source / relative, target / relative)
    assert catalog_artifacts(tmp_path, 1)[0] is not None
    (target / data["spec"]["artifact"]).write_text("{}")
    assert catalog_artifacts(tmp_path, 1) == (None, True)
