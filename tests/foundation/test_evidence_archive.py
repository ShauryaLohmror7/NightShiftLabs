from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from nightshift.evidence import ArtifactArchive, LevelRegister


def test_concurrent_artifacts_replay_and_detect_tampering(tmp_path):
    archive = ArtifactArchive(tmp_path)
    def save(n):
        return archive.record("run-1", "schedule", {"duration_s": n}, source="estimate")
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(save, range(16)))
    rows = list(archive.read("run-1"))
    assert [entry["sequence"] for entry, _ in rows] == list(range(1, 17))
    assert {doc["duration_s"] for _, doc in rows} == set(range(16))
    last, payload = rows[-1]
    assert archive.record("run-1", "schedule", payload, source="estimate") == last
    (tmp_path / last["artifact"]).write_text("{}")
    with pytest.raises(ValueError, match="content changed"):
        list(archive.read("run-1"))


def test_no_credential_material_or_traversal(tmp_path):
    archive = ArtifactArchive(tmp_path)
    for payload in ({"meta": {"Authorization": "example"}}, {"log": "Bearer " + "x" * 24}):
        with pytest.raises(ValueError):
            archive.record("run-1", "log", payload, source="local_mock")
    with pytest.raises(ValueError):
        archive.record("../other", "schedule", {}, source="estimate")


def test_level_stages_require_evidence_and_support_idempotent_updates(tmp_path):
    levels = LevelRegister(tmp_path)
    params = dict(source="development", reason="Worker is generating the workflow", evidence_refs=["branch/A07"])
    first = levels.update(2, "generating", expected_revision=0, **params)
    assert levels.update(2, "generating", expected_revision=0, **params) == first
    with pytest.raises(ValueError, match="revision"):
        levels.update(2, "validating", expected_revision=0, **params)
    with pytest.raises(ValueError, match="live stage"):
        levels.update(2, "completed", **params)
    assert len(levels.get(2)["history"]) == 1


def test_completed_and_verified_are_distinct(tmp_path):
    register = LevelRegister(tmp_path)
    run = "observed-run"
    target = tmp_path / "platform/level-1" / f"{run}.json"
    target.parent.mkdir(parents=True)
    capture = {"level": 1, "source": "platform", "platform_run_id": run, "workflow_status": "COMPLETED",
               "reported_result": {"passed": False}, "scientific_verdict": "unverified"}
    target.write_text(json.dumps(capture))
    params = dict(source="platform", reason="Terminal run and original RESULT", evidence_refs=["log-1"], platform_run_id=run)
    assert register.update(1, "completed", **params)["stage"] == "completed"
    with pytest.raises(ValueError, match="independent"):
        register.update(1, "verified", **params)
    capture["scientific_verdict"] = "failed"
    target.write_text(json.dumps(capture))
    assert register.update(1, "verified", **params)["history"][0]["stage"] == "completed"
