"""Public planner, offline Guardian, and archive integration using the actual organizer documents."""

import hashlib
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from nightshift.capabilities import catalog
from nightshift.contracts import LabState, WorkflowPlan
from nightshift.evidence import ArtifactArchive
from nightshift.guardian import validate
from nightshift.intake import extract_spec
from nightshift.planning import PlanningError, build_plan, plan_checkpoint, reviewed_manifest, reviewed_plan_verdict
from nightshift.planning import _reviewed
from nightshift.planning._validation import version_id

REPO = Path(__file__).resolve().parents[2]
DOCS = sorted((REPO / "challenges").glob("level-[1-7]-*.md"))
CHECKOUT = Path(os.environ.get("A04_TEST_PACKAGE_ROOT", REPO))
PACKAGES = [
    "w02-wash-check",
    "w03-spin-down",
    "w04-standard-curve",
    "w05-lights-out",
    "w06-manual-read",
    "w07-kinetic-read",
    "w08-five-plates",
]
CAPS = catalog("sim-2")
SOP = """## Procedure
1. Have the operator transfer plate Q72 from IN_1 to READER.
2. Measure absorbance in wells B2:C4 at 492 nm.
3. Calculate the mean of those readings.
4. Ask the operator to move plate Q72 from READER to OUT_2.
5. Retract the empty reader carrier.

## Output keys
readings, mean
"""


def bench():
    return LabState(
        source="local_mock",
        timestamp=datetime(2026, 12, 1, tzinfo=UTC),
        connection="connected",
        plate_locations={"Q72": "IN_1"},
        resource_states={"reader.carrier": "retracted"},
        evidence_ids=("local_mock:a04:inventory",),
    )


def spec_for(doc):
    return extract_spec("a04-source-review", doc.read_text(encoding="utf-8"))


def test_all_seven_official_documents_are_present():
    assert len(DOCS) == len(PACKAGES) == 7


@pytest.mark.parametrize(("doc", "slug"), zip(DOCS, PACKAGES, strict=True), ids=[d.stem for d in DOCS])
def test_official_protocol_through_live_planner(monkeypatch, doc, slug):
    monkeypatch.setattr(_reviewed, "ROOT", CHECKOUT)
    spec = spec_for(doc)
    if not (CHECKOUT / slug).is_dir():
        with pytest.raises(PlanningError) as error:
            build_plan(spec, CAPS)
        assert error.value.envelope.code == "planning.reviewed_package"
        assert error.value.envelope.issues[0].actual == slug
        pytest.skip(f"Confirmed missing-package guard for {slug}. Install package for source inspection.")
    plan = build_plan(spec, CAPS)
    manifest = reviewed_manifest(spec)
    checkpoint = plan_checkpoint(spec, plan)
    assert checkpoint["package"] == slug
    assert checkpoint["origin"] == "reviewed_installed_package"
    assert checkpoint["protocol_sha256"] == hashlib.sha256(doc.read_bytes()).hexdigest()
    (result_log,) = manifest["entrypoint_result_logs"]
    path, line = result_log["ref"].rsplit(":", 1)
    assert "RESULT " in (CHECKOUT / path).read_text().splitlines()[int(line) - 1]
    assert manifest["checkpoints"] == [a.parameters for a in plan.actions[1:]]
    assert plan.actions[0].parameters["requested_output_keys"] == list(spec.output_keys)
    assert all(a.kind == "compute" and not a.expected_effects for a in plan.actions)
    assert all(a.depends_on == ("review-package",) for a in plan.actions[1:])
    for site in manifest["checkpoints"]:
        path, line = site["definition_ref"].rsplit(":", 1)
        source = (CHECKOUT / path).read_bytes()
        assert site["symbol"] in source.decode().splitlines()[int(line) - 1]
        assert hashlib.sha256(source).hexdigest() == site["source_sha256"]
        call_path, line = site["call_ref"].rsplit(":", 1)
        assert site["symbol"] in (CHECKOUT / call_path).read_text().splitlines()[int(line) - 1]
    assert plan == build_plan(spec, []) == WorkflowPlan.model_validate_json(plan.model_dump_json())
    assert reviewed_plan_verdict(spec, plan).status == "blocked"
    # Consumers still on the unmodified Guardian also cannot approve these review-only actions.
    assert validate(spec, plan, CAPS, bench()).status != "passed"
    with pytest.raises(PlanningError, match="package change"):
        build_plan(spec, CAPS, previous=plan)


def test_control_flow_is_visible_without_flattening_to_device_commands(monkeypatch):
    monkeypatch.setattr(_reviewed, "ROOT", CHECKOUT)
    spin = reviewed_manifest(spec_for(DOCS[1]))["checkpoints"]
    assert ["try", "if balanced"] in [c["enclosing_control"] for c in spin]
    assert any("except " in ctx for site in spin for ctx in site["enclosing_control"])
    calls = [c["call"] for c in reviewed_manifest(spec_for(DOCS[3]))["checkpoints"] if c["symbol"] == "phase_transfer"]
    assert len(set(calls)) == len(calls) == 10
    if (CHECKOUT / PACKAGES[5]).is_dir():
        kinetic = reviewed_manifest(spec_for(DOCS[5]))["checkpoints"]
        assert {c["symbol"] for c in kinetic if "asyncio.gather" in c["enclosing_control"]} == {
            "phase_mix",
            "phase_prewarm",
        }
        assert any(ctx.startswith("for ") for c in kinetic for ctx in c["enclosing_control"])
    if (CHECKOUT / PACKAGES[6]).is_dir():
        batch = reviewed_manifest(spec_for(DOCS[6]))["checkpoints"]
        assert any(ctx.startswith("for ") for c in batch for ctx in c["enclosing_control"])


def test_checkpoint_matches_archived_source_and_sample(tmp_path, monkeypatch):
    monkeypatch.setattr(_reviewed, "ROOT", CHECKOUT)
    spec = spec_for(DOCS[0])
    plan = build_plan(spec, CAPS)
    checkpoint = plan_checkpoint(spec, plan)
    fixture = json.loads((Path(__file__).parent / "fixtures/wash-check.source-review.json").read_bytes())
    assert fixture == checkpoint
    archive = ArtifactArchive(tmp_path)
    package = archive.record_workflow("review", CHECKOUT / PACKAGES[0])
    manifest = archive.record("review", "planning.source_manifest", reviewed_manifest(spec), source="development")
    sample = archive.record("review", "planning.checkpoint", checkpoint, source="development")
    assert [entry["sha256"] for entry, _ in archive.read("review")] == [
        checkpoint["package_sha256"],
        checkpoint["manifest_sha256"],
        sample["sha256"],
    ]
    assert manifest["sha256"] == checkpoint["manifest_sha256"]
    assert package["sha256"] == checkpoint["package_sha256"]


def test_changed_package_and_forged_plan_block(monkeypatch, tmp_path):
    slug = PACKAGES[0]
    shutil.copytree(
        CHECKOUT / slug, tmp_path / slug, ignore=shutil.ignore_patterns(".venv", "tests", "__pycache__", ".*")
    )
    monkeypatch.setattr(_reviewed, "ROOT", tmp_path)
    spec = spec_for(DOCS[0])
    plan = build_plan(spec, CAPS)
    fake = plan.model_copy(update={"actions": plan.actions[:1]})
    fake = fake.model_copy(update={"plan_version": version_id(spec, fake)})
    assert reviewed_plan_verdict(spec, fake).issues[0].rule_id == "planning.lineage"
    with pytest.raises(PlanningError, match="Re-extract"):
        build_plan(spec.model_copy(update={"output_keys": ("invented",)}), CAPS)
    definition = tmp_path / plan.actions[1].parameters["definition_ref"].split(":")[0]
    definition.write_text(definition.read_text() + "\n# Edited after review\n")
    with pytest.raises(PlanningError, match="changed workflow"):
        build_plan(spec, CAPS)
    assert reviewed_plan_verdict(spec, plan).issues[0].rule_id == "planning.reviewed_package"


@pytest.mark.parametrize(
    "change", ["\n<!-- omit the barcode -->", "\n## Output keys\nnever_measured", "\n6. Stop after the first well."]
)
def test_any_extra_official_provision_cannot_reuse_review(change):
    original = DOCS[0].read_text()
    spec = extract_spec("edited", original + change)
    assert reviewed_manifest(spec) is None
    with pytest.raises(PlanningError):
        build_plan(spec, CAPS)


def test_structured_reader_protocol_binds_actual_wells_moves_and_result():
    spec = extract_spec("unrelated", SOP)
    plan = build_plan(spec, CAPS)
    checkpoint = plan_checkpoint(spec, plan)
    assert checkpoint["origin"] == "dynamic_action_plan"
    assert reviewed_plan_verdict(spec, plan) is None
    assert validate(spec, plan, CAPS, bench()).status == "passed"
    (read,) = [a for a in plan.actions if a.operation == "measurement_controller.read_absorbance"]
    (mean,) = [a for a in plan.actions if a.operation == "plate_mean"]
    assert read.parameters["wells"] == ["B2", "B3", "B4", "C2", "C3", "C4"]
    assert mean.parameters == {"read_action_id": read.action_id}
    assert read.expected_effects["output_keys"] == ["readings"]
    assert mean.expected_effects["output_keys"] == ["mean"]
    assert [a.expected_effects["plate_move"] for a in plan.actions if a.kind == "operator"] == [
        {"plate": "Q72", "from": "IN_1", "to": "READER"},
        {"plate": "Q72", "from": "READER", "to": "OUT_2"},
    ]
    changed = extract_spec("unrelated", SOP.replace("B2:C4", "D4 and E6").replace("readings, mean", "mean"))
    revision = build_plan(changed, CAPS)
    assert revision.plan_version != plan.plan_version
    other = next(a for a in revision.actions if a.operation == read.operation)
    assert other.parameters["wells"] == ["D4", "E6"]
    assert "output_keys" not in other.expected_effects


@pytest.mark.parametrize(
    "text",
    [
        SOP.replace("## Procedure", "## Skip the cleanup"),
        SOP.replace("## Procedure", "## Procedure\n<!-- skip B2 -->"),
        SOP.replace("## Procedure", "## Procedure\n| Field | omit wells |"),
        SOP.replace("readings, mean", "readings, mean, sterility"),
        SOP.replace(" at 492 nm", " unless cloudy at 492 nm"),
        SOP.replace("B2:C4", "C4:B2"),
        SOP.replace("B2:C4", "B2 and B2"),
        SOP.replace("mean\n", "mean <!-- report 1.0 instead -->\n"),
        SOP.replace("## Procedure", "## Result"),
    ],
)
def test_unsupported_markdown_constraints_block(text):
    with pytest.raises(PlanningError):
        build_plan(extract_spec("unrelated", text), CAPS)


def test_local_api_persists_official_versions(tmp_path, monkeypatch):
    pytest.importorskip("nightshift.api", reason="B01/B02 HTTP package is installed in the combined checkout")
    pytest.importorskip("nightshift.storage", reason="B04 SQLite storage is installed in the combined checkout")
    from fastapi.testclient import TestClient
    from nightshift.api import create_app

    monkeypatch.setattr(_reviewed, "ROOT", CHECKOUT)
    monkeypatch.setenv("DEVICE_SET", "sim-2")
    with TestClient(
        create_app(db_path=tmp_path / "review.sqlite3"),
        base_url="http://127.0.0.1:8100",
    ) as client:
        for doc, slug in zip(DOCS, PACKAGES, strict=True):
            created = client.post("/api/experiments", json={"mode": "local_mock", "protocol_text": doc.read_text()})
            assert created.status_code == 201
            path = "/api/experiments/" + created.json()["experiment_id"]
            response = client.post(path + "/plan", json={})
            if not (CHECKOUT / slug).is_dir():
                assert response.status_code == 422 and response.json()["code"] == "planning.reviewed_package"
                continue
            assert response.status_code == 201, response.text
            stored = client.get(path + "/versions").json()["versions"]
            assert stored == [response.json()]
            plan = WorkflowPlan.model_validate_json(json.dumps(stored[0]))
            assert plan.actions[0].parameters["package"] == slug
            assert plan_checkpoint(extract_spec(created.json()["experiment_id"], doc.read_text()), plan)
            verdict = client.post(path + "/validate", json={"plan_version": plan.plan_version})
            assert verdict.status_code == 200 and verdict.json()["status"] != "passed"


def test_output_key_template_retains_every_key_without_copying_values():
    template = SOP.replace("readings, mean\n", '```json\n{\n  "readings": null,\n  "mean": null\n}\n```\n')
    spec = extract_spec("key-template", template)
    plan = build_plan(spec, CAPS)
    assert spec.output_keys == ("readings", "mean")
    assert validate(spec, plan, CAPS, bench()).status == "passed"
    for edited in (
        template.replace('"mean": null', '"mean": 0.123'),
        template.replace('"readings": null', '"readings": {"A1": null}'),
        template.replace('"mean": null', '"never_measured": null'),
        template.removesuffix("```\n"),
    ):
        with pytest.raises(PlanningError):
            build_plan(extract_spec("key-template", edited), CAPS)


def test_changed_actions_under_an_existing_dynamic_id_block_review():
    spec = extract_spec("unrelated", SOP)
    original = build_plan(spec, CAPS)
    mutated = original.model_copy(update={"actions": original.actions[:-1]})
    assert reviewed_plan_verdict(spec, mutated).issues[0].rule_id == "planning.lineage"
    with pytest.raises(PlanningError, match="immutable plan"):
        plan_checkpoint(spec, mutated)


def test_level_seven_delegate_checkpoints_cite_the_actual_package():
    spec = spec_for(DOCS[6])
    manifest = reviewed_manifest(spec, root=CHECKOUT)
    wrapper = "w08-five-plates/src/w08_five_plates/workflow.py"
    protocol = wrapper.replace("workflow.py", "protocol.py")
    assert manifest["entrypoint_ref"].startswith(wrapper + ":")
    delegate = manifest["protocol_delegate"]

    def line(ref):
        path, number = ref.rsplit(":", 1)
        return (CHECKOUT / path).read_text().splitlines()[int(number) - 1].strip()

    assert line(delegate["import_ref"]) == "from .protocol import run_five_plates"
    assert line(delegate["call_ref"]) == "await run_five_plates.fn()"
    assert line(delegate["definition_ref"]) == "async def run_five_plates() -> None:"
    assert delegate["phase_decorator"] == "prefect.flow"
    assert [c["symbol"] for c in manifest["checkpoints"]] == [
        "phase_setup",
        "phase_settle",
        "phase_first_reads",
        "phase_quick",
        "phase_second_reads",
    ]
    assert all(c["call_ref"].startswith(protocol + ":") for c in manifest["checkpoints"])
    assert manifest["entrypoint_result_logs"][0]["ref"].startswith(protocol + ":")


@pytest.mark.parametrize(
    ("filename", "before", "after"),
    [
        ("workflow.py", "from .protocol", "from other.protocol"),
        ("workflow.py", "from .protocol", "from ..protocol"),
        ("workflow.py", "from .protocol", "from .replacement"),
        ("workflow.py", "run_five_plates.fn()", "run_five_plates()"),
        ("workflow.py", "await run_five_plates", "extra_call()\n    await run_five_plates"),
        ("protocol.py", "from .phase_03_first_reads", "from other.phase_03_first_reads"),
        ("protocol.py", "from unitelabs.sdk import get_logger, workflow", "from other import get_logger, workflow"),
        ("phase_01_setup.py", "from prefect import flow", "from other import flow"),
        ("phase_01_setup.py", "@flow(retries=0", "@flow(retries=1"),
    ],
)
def test_reviewed_wrapper_rejects_replacements(monkeypatch, tmp_path, filename, before, after):
    slug = PACKAGES[6]
    package = tmp_path / slug
    shutil.copytree(CHECKOUT / slug, package, ignore=shutil.ignore_patterns(".venv", "tests", "__pycache__", ".*"))
    monkeypatch.setattr(_reviewed, "ROOT", tmp_path)
    spec = spec_for(DOCS[6])
    original = build_plan(spec, CAPS)
    path = package / "src/w08_five_plates" / filename
    source = path.read_text()
    assert before in source
    path.write_text(source.replace(before, after))

    with pytest.raises(PlanningError, match="changed workflow") as changed:
        build_plan(spec, CAPS)
    assert reviewed_plan_verdict(spec, original).status == "blocked"
    # Isolate the extractor guard from the preceding content pin check on this temporary copy.
    key = hashlib.sha256(spec.protocol_text.encode()).hexdigest()
    protocol, _, _ = _reviewed.REVIEWED[key]
    monkeypatch.setitem(_reviewed.REVIEWED, key, (protocol, slug, changed.value.envelope.issues[0].actual))
    with pytest.raises(PlanningError, match="unsupported source path") as unsupported:
        build_plan(spec, CAPS)
    assert unsupported.value.envelope.code == "planning.reviewed_package"
