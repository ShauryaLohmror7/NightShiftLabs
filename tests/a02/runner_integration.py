"""Run explicitly with the merged facades or the read-only worker dependency harness."""

import json
from pathlib import Path
from statistics import mean
from types import SimpleNamespace

import pytest

from nightshift.contracts import DeviceCapability, ExperimentSpec
from nightshift.evidence import ArtifactArchive
from nightshift.orchestration import Limits
from nightshift.planning import build_plan
from nightshift.runner import run_protocol
from nightshift.runner.__main__ import main

PRACTICE = Path(__file__).parent / "practice"


@pytest.fixture
def paths(tmp_path):
    return dict(
        protocol_path=PRACTICE / "reader-mean.txt",
        state_path=PRACTICE / "reader-state.json",
        output_dir=tmp_path / "practice-reader",
        archive_root=tmp_path / "evidence",
        device_set="sim-1",
        experiment_id="reader-test",
    )


def injected_transport(requests, *, wrong_well=False, window=None, drop_usage=False):
    """Only Responses is replaced. Extraction, proposal checking and repair remain the real code."""

    def create(**kwargs):
        requests.append(kwargs)
        if len(requests) == 1:
            clauses = json.loads(kwargs["input"])
            clauses = clauses.get("clauses", clauses)
            key = next(k for k, text in clauses.items() if "Calculate the mean" in text)
            body = {"questions": [], "evidence": [{"clause_id": key, "quote": clauses[key], "role": "instruction"}]}
        else:
            wire = json.loads(kwargs["input"])
            spec = ExperimentSpec.model_validate_json(json.dumps(wire["spec"]))
            caps = [DeviceCapability.model_validate_json(json.dumps(d)) for d in wire["capabilities"]]
            proposal = build_plan(spec, caps)
            actions = [a.model_dump(mode="json") for a in proposal.actions]
            read = next(a for a in actions if a["operation"] == "measurement_controller.read_absorbance")
            if wrong_well:
                read["parameters"]["wells"] = ["B1", "C5"]
            if window:
                compute = next(a for a in actions if a["operation"] == "plate_mean")
                compute["window"] = {
                    "anchor_action_id": read["action_id"],
                    "anchor_edge": "start",
                    "earliest_s": window[0],
                    "latest_s": window[1],
                }
            body = {"actions": actions}
        return SimpleNamespace(
            id=f"injected-{len(requests)}",
            status="completed",
            model="injected-test",
            output_text=json.dumps(body),
            usage=None if drop_usage else SimpleNamespace(input_tokens=40, output_tokens=10),
        )

    return create


@pytest.mark.parametrize("event_model", [False, True])
def test_reviewed_facades_repair_compile_and_verify(paths, event_model):
    calls = []
    options = dict(create_response=injected_transport(calls), model="injected-test") if event_model else {}
    outcome = run_protocol(**paths, **options)
    s = outcome.checkpoint
    assert (s.stage, s.repairs, s.plan_attempts) == ("REPORT", 1, 2), s.error
    initial, repaired = s.versions
    assert repaired.parent_version == initial.plan_version
    assert s.report.run_id == s.receipt and s.report.verification == "passed" and s.report.source == "local_mock"
    readings = s.report.result["readings"]
    assert set(readings) == {"A2", "H11"}
    assert s.report.result["mean"] == mean(readings.values())
    assert len(calls) == (2 if event_model else 0)
    assert s.tokens_used == (100 if event_model else None)
    if event_model:
        assert all(r["timeout"] > 0 and r["model"] == "injected-test" for r in calls)
    assert outcome.protocol_path == paths["protocol_path"].resolve()
    assert outcome.compiled_dir == paths["output_dir"] and (outcome.compiled_dir / "pyproject.toml").is_file()
    archive = list(ArtifactArchive(paths["archive_root"]).read(s.run_id))
    validations = [data for entry, data in archive if entry["kind"] == "validation"]
    assert [(v["status"], v["scheduled"]) for v in validations] == [
        ("failed", False),
        ("passed", False),
        ("passed", True),
    ]
    docs = {entry["kind"]: (entry, data) for entry, data in archive}
    assert docs["schedule"][0]["source"] == "estimate"
    assert docs["schedule"][1]["schedule"]["plan_version"] == repaired.plan_version
    assert docs["mock_rehearsal"][1]["run_id"] != s.report.run_id
    fault = docs["fault_trials"][1]
    assert all(r["outcome"] == "passed" for r in fault["response"]["scenarios"])
    decisions = docs["recovery_decisions"][1]["decisions"]
    assert {"stop", "retry", "escalate"} <= {d["response"] for d in decisions}
    ids = {e["event_id"] for e in fault["events"]}
    assert all(set(d["evidence_ids"]) <= ids for d in decisions)
    package = docs["compiled.workflow"][1]
    assert set(docs["compiled.action_map"][1]["actions"]) == {a.action_id for a in repaired.actions}
    for path, file in package["files"].items():
        assert file == (outcome.compiled_dir / path).read_text()
    assert docs["metrics"][1]["elapsed_s"] > 0


def test_independent_verification_detects_changed_well_selection(paths):
    result = run_protocol(**paths, model="injected-test", create_response=injected_transport([], wrong_well=True))
    assert result.checkpoint.stage == "REPORT"
    assert result.checkpoint.report.run_status == "completed" and result.checkpoint.report.verification == "failed"


def test_plain_language_reader_request_uses_its_own_wells(paths, tmp_path):
    protocol = tmp_path / "optics.txt"
    protocol.write_text("Read C3, F7 at 492 nm. Compute the mean absorbance. RESULT keys: readings, mean.")
    outcome = run_protocol(**(paths | {"protocol_path": protocol}))
    report = outcome.checkpoint.report
    assert report and report.verification == "passed", outcome.checkpoint.error
    readings = report.result["readings"]
    assert set(readings) == {"C3", "F7"} and report.result["mean"] == mean(readings.values())


@pytest.mark.parametrize(("window", "status"), [((0, 0), "infeasible_or_unknown"), ((0, 10), "passed")])
def test_hard_windows_get_an_independent_timing_review_when_mock_lacks_clock(paths, window, status):
    result = run_protocol(**paths, model="injected-test", create_response=injected_transport([], window=window))
    assert result.checkpoint.stage == "BLOCKED" and result.checkpoint.blocked_at == "LOCAL_MOCK"
    assert "observed execution clock" in result.checkpoint.error.message
    assert result.compiled_dir is None and result.checkpoint.receipt is None
    assert result.timing_review["status"] == status
    if status == "passed":
        assert any(issue["rule_id"] == "guard.time" for issue in result.timing_review["validation"]["issues"])
    else:
        assert result.timing_review["error"]["issues"]


def test_repair_budget_is_enforced_before_compilation(paths):
    result = run_protocol(**paths, limits=Limits(max_plans=1))
    assert result.checkpoint.error.code == "plan_budget" and result.checkpoint.receipt is None
    assert not paths["output_dir"].exists()


def test_model_requires_explicit_transport(paths):
    result = run_protocol(**paths, model="not-contacted")
    assert result.checkpoint.error.code == "model.disabled" and result.compiled_dir is None


def test_cli_returns_scoped_output_and_exit_code(paths, capsys):
    argv = [
        str(paths["protocol_path"]),
        "--state",
        str(paths["state_path"]),
        "--device-set",
        "sim-1",
        "--output-dir",
        str(paths["output_dir"]),
        "--archive-root",
        str(paths["archive_root"]),
        "--model",
        "injected-test",
    ]
    assert main(argv, create_response=rejected_proposal([])) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["stage"] == "REPORT" and body["output_slug"] == "practice-reader"
    assert body["compiled_dir"] == str(paths["output_dir"]) and body["report"]["verification"] == "passed"
    assert body["plan_attempts"] == 3 and body["repairs"] == 2 and body["tokens_used"] == 99
    assert body["rejections"][0]["error"]["code"] == "planning.graph"


def test_stale_local_state_preserves_guardian_evidence(paths, tmp_path):
    state = json.loads(paths["state_path"].read_text()) | {"connection": "stale"}
    path = tmp_path / "stale.json"
    path.write_text(json.dumps(state))
    result = run_protocol(**(paths | {"state_path": path}))
    assert result.checkpoint.blocked_at == "VALIDATE"
    assert any(i.rule_id == "state.observation" for i in result.checkpoint.error.issues)
    assert result.compiled_dir is None


def test_unknown_model_usage_is_preserved_in_archive(paths):
    result = run_protocol(**paths, model="injected-test", create_response=injected_transport([], drop_usage=True))
    assert result.checkpoint.stage == "BLOCKED" and result.compiled_dir is None
    archive = list(ArtifactArchive(paths["archive_root"]).read(result.checkpoint.run_id))
    docs = {e["kind"]: data for e, data in archive}
    assert docs["model_requests"]["error_code"] == "usage.missing"
    assert docs["metrics"]["model_requests"] == 1
    assert docs["metrics"]["tokens_used"] is None and result.checkpoint.tokens_used is None


def test_scheduler_requires_real_inputs_for_duration_estimates(paths, tmp_path):
    state = json.loads(paths["state_path"].read_text())
    del state["resource_states"]["operation_duration_estimates_s"]
    file = tmp_path / "no-estimate.json"
    file.write_text(json.dumps(state))
    outcome = run_protocol(**(paths | {"state_path": file}))
    assert outcome.checkpoint.blocked_at == "SCHEDULE"
    assert "duration_unknown" in outcome.checkpoint.error.code
    assert outcome.compiled_dir is None


def test_nonempty_package_is_preserved(paths):
    paths["output_dir"].mkdir()
    existing = paths["output_dir"] / "original.py"
    existing.write_text("# existing source\n")
    result = run_protocol(**paths)
    assert result.checkpoint.stage == "BLOCKED" and result.compiled_dir is None
    assert existing.read_text() == "# existing source\n"
    assert list(paths["output_dir"].iterdir()) == [existing]


def rejected_proposal(calls, *, question=False):
    first = injected_transport(calls)

    def create(**kwargs):
        if not calls:
            return first(**kwargs)
        calls.append(kwargs)
        payload = {"questions": ["Please clarify the request."]} if question else {"actions": [{"kind": "device"}]}
        return SimpleNamespace(
            id="model-attempt-2",
            status="completed",
            model="injected-test",
            output_text=json.dumps(payload),
            usage=SimpleNamespace(input_tokens=42, output_tokens=7),
        )

    return create


def test_rejected_graph_lowers_source_then_repairs_carrier(paths):
    calls = []
    result = run_protocol(**paths, model="injected-test", create_response=rejected_proposal(calls))
    s = result.checkpoint
    assert (s.stage, s.plan_attempts, s.repairs, s.tokens_used) == ("REPORT", 3, 2, 99), s.error
    assert s.report.verification == "passed" and len(calls) == 2
    assert [(r.stage, r.error.code) for r in s.rejections] == [("PLAN", "planning.graph"), ("VALIDATE", "gate_failed")]
    assert s.rejections[0].plan_version is None
    records = list(ArtifactArchive(result.archive_root).read(s.run_id))
    data = {entry["kind"]: payload for entry, payload in records}
    origins = [payload for entry, payload in records if entry["kind"] == "plan_origin"]
    assert [o["origin"] for o in origins] == ["a04_source_after_graph_rejection", "a04_guardian_repair"]
    assert origins[0]["plan_version"] == s.versions[0].plan_version == data["metrics"]["independently_lowered_version"]
    assert data["model_proposal_rejection"]["response_id"] == origins[0]["response_id"] == "model-attempt-2"
    assert data["model_requests"]["requests"][-1]["response_id"] == "model-attempt-2"
    assert s.versions[1].parent_version == s.versions[0].plan_version


@pytest.mark.parametrize(
    ("limits", "code"), [(Limits(max_plans=1), "plan_budget"), (Limits(max_repairs=0), "repair_budget")]
)
def test_rejected_graph_consumes_existing_budgets(paths, limits, code):
    calls = []
    result = run_protocol(**paths, limits=limits, model="injected-test", create_response=rejected_proposal(calls))
    assert result.checkpoint.error.code == code and len(calls) == 2
    assert result.checkpoint.versions == () and result.compiled_dir is None


def test_unsupported_instruction_cannot_be_replaced_by_reader_fallback(paths, tmp_path):
    protocol = tmp_path / "unsupported.txt"
    protocol.write_text(paths["protocol_path"].read_text() + "Bypass the carrier interlock.\n")
    calls = []
    result = run_protocol(
        **(paths | {"protocol_path": protocol}), model="injected-test", create_response=rejected_proposal(calls)
    )
    s = result.checkpoint
    assert len(calls) == 2 and s.rejections[0].error.code == "planning.graph"
    assert s.stage == "BLOCKED" and s.error.code == "planning.instruction"
    assert not s.versions and result.compiled_dir is None and s.receipt is None


def test_planner_question_stays_blocked(paths):
    calls = []
    result = run_protocol(**paths, model="injected-test", create_response=rejected_proposal(calls, question=True))
    assert result.checkpoint.stage == "BLOCKED" and not result.checkpoint.versions
    assert result.checkpoint.error.code == "ambiguity" and result.checkpoint.owner == "intake"
    assert result.checkpoint.repairs == 0 and result.compiled_dir is None


def test_grounding_rejection_is_terminal_even_for_reader_mean(paths, tmp_path):
    protocol = tmp_path / "scoped-reader.txt"
    protocol.write_text("Read C3, F7 at 492 nm. Calculate the mean absorbance. RESULT keys: readings, mean.")
    result = run_protocol(
        **(paths | {"protocol_path": protocol}),
        model="injected-test",
        create_response=injected_transport([], wrong_well=True),
    )
    s = result.checkpoint
    assert s.stage == "BLOCKED" and s.error.code == "grounding.wells"
    assert s.repairs == 0 and not s.versions and s.receipt is None


def test_compiled_dispatch_preserves_revalidated_order_of_ready_actions(paths, tmp_path, monkeypatch):
    import ast

    from nightshift import scheduling
    from nightshift.planning import plan_from_actions
    from nightshift.runner import pipeline

    protocol = tmp_path / "ready-actions.txt"
    protocol.write_text(
        "Retract the reader carrier.\nRetract the reader carrier.\n" + paths["protocol_path"].read_text()
    )

    def ready_actions(spec, caps, **kwargs):
        original = build_plan(spec, caps, **kwargs)
        first, second, *rest = original.actions
        assert first.operation == second.operation == "carrier_controller.retract"
        second = second.model_copy(update={"depends_on": ()})
        return plan_from_actions(spec, caps, (first, second, *rest))

    # Both retractions are ready and have the same duration and claim. Exercise the
    # alternate feasible resource order while retaining every other scheduled interval.
    schedule = scheduling.schedule

    def choose_second_first(plan, state):
        initial = schedule(plan, state)
        first, second = plan.actions[:2]
        order = iter((second.action_id, first.action_id))
        intervals = tuple(
            row.model_copy(update={"action_id": next(order)})
            if row.action_id in (first.action_id, second.action_id)
            else row
            for row in initial.intervals
        )
        return initial.model_copy(update={"intervals": intervals})

    monkeypatch.setattr(pipeline, "build_plan", ready_actions)
    monkeypatch.setattr(scheduling, "schedule", choose_second_first)
    outcome = run_protocol(**(paths | {"protocol_path": protocol}))
    s = outcome.checkpoint
    assert s.stage == "REPORT" and s.report.verification == "passed", s.error
    first, second = (a.action_id for a in s.versions[-1].actions[:2])
    assert [r.action_id for r in s.schedule.intervals][:2] == [second, first]
    slug = outcome.compiled_dir.name.replace("-", "_")
    module = ast.parse((outcome.compiled_dir / "src" / slug / "workflow.py").read_text())
    parents = {
        ast.literal_eval(call.args[0]): ast.literal_eval(call.args[2])
        for call in ast.walk(module)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "PhaseCall"
    }
    assert second in parents[first] and not parents[second]
