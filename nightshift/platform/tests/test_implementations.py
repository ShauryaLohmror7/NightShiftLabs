from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from nightshift.platform.implementations import implementation_router, official_implementation


def test_exact_protocol_uses_manifest_display_name_and_real_python_sources(tmp_path):
    challenges = tmp_path / "challenges"
    challenges.mkdir()
    protocol = "# Level 6: Kinetic read\n\n## Purpose\nRead a plate twice.\n"
    (challenges / "level-6-kinetic-read.md").write_text(protocol)
    package = tmp_path / "w07-kinetic"
    src = package / "src/w07_kinetic"
    src.mkdir(parents=True)
    (package / "pyproject.toml").write_text(
        '[project]\nname="w07-kinetic"\n[tool.unitelabs.workflow]\ndisplay_name="Level 6"\n'
        'entrypoint="workflow.py:measure"\n'
    )
    (src / "workflow.py").write_text(
        'from asyncio import gather as concurrent\nfrom .phase_work import mix as mixing, warm\n\n'
        'async def measure():\n    await concurrent(mixing(), warm())\n'
    )
    (src / "phase_work.py").write_text(
        '@phase(name="Mix plate")\nasync def mix():\n    pass\n\n'
        '@phase(name="Warm plate")\nasync def warm():\n    pass\n'
    )
    result = official_implementation(protocol, tmp_path)
    assert result["level"] == 6 and result["development"] is None
    pkg, = result["packages"]
    assert pkg["entrypoint"]["source"].startswith("async def measure")
    assert pkg["entrypoint"]["path"].endswith("/workflow.py")
    assert pkg["phases"][0]["source"].startswith('@phase(name="Mix plate")')
    assert pkg["parallel_calls"] == [{"line": 5, "source": "concurrent(mixing(), warm())",
                                      "phases": ["Mix plate", "Warm plate"]}]
    assert official_implementation(protocol.rstrip(), tmp_path) is None
    assert official_implementation("# Level 6: Kinetic read", tmp_path) is None


def test_absent_package_is_separate_from_custom_and_unreleased_levels(tmp_path):
    challenges = tmp_path / "challenges"
    challenges.mkdir()
    (challenges / "level-4-lights-out.md").write_text("Official four")
    (challenges / "level-8-unseen.md").write_text("Not public")
    assert official_implementation("Official four", tmp_path)["packages"] == []
    assert official_implementation("Not public", tmp_path) is None


def test_endpoint_resolves_selected_experiment_against_checked_in_source():
    root = Path(__file__).resolve().parents[3]
    official = (root / "challenges/level-1-wash-check.md").read_bytes().decode("utf-8")
    app = FastAPI()
    app.include_router(implementation_router({"official": official, "edited": official + " revised"}.__getitem__))
    with TestClient(app) as client:
        response = client.get("/api/experiments/official/implementation").json()
        assert response["experiment_id"] == "official" and response["official"]["level"] == 1
        assert response["official"]["protocol_path"] == "challenges/level-1-wash-check.md"
        assert client.get("/api/experiments/edited/implementation").json()["official"] is None
