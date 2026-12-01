import json
from pathlib import Path

import pytest

from nightshift.contracts import ExecutionEvent, ExperimentResult, ExperimentSpec, WorkflowPlan
from nightshift.verification import Observation, RequirementFinding, observed_fields, verify_result, wash_from_events
from shared.library.science import WELLS

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "contracts/v1/fixtures"


def fixture(cls):
    return cls.model_validate_json((FIXTURES / f"{cls.__name__}.json").read_text())


def test_canonical_stale_fixture_never_proves_retraction():
    spec, plan, event = map(fixture, [ExperimentSpec, WorkflowPlan, ExecutionEvent])
    report = verify_result(spec, plan, run_id=event.run_id, source=event.source, run_status="stopped",
                           reported={}, events=[event], checks={})
    assert report.verification == "unverified"
    assert report.evidence_by_requirement == {"r1": ()}


@pytest.fixture
def case():
    # Two requirements and two observations sufficient for this local measurement-only spec.
    scan, read = Observation("scan", "answer.observed"), Observation("acquire", "absorbance.observed")
    text = "Scan barcode. Read all wells at 492 nm and check OD above 0.005."
    spec = ExperimentSpec.model_validate_json(json.dumps({
        "experiment_id": "bench-check", "protocol_text": text, "output_keys": [
            "protocol", "plate", "wavelength_nm", "readings", "mean", "above_threshold", "passed",
        ],
        "requirements": [
            {"requirement_id": rid, "source": {"quote": text[a:b], "start": a, "end": b}}
            for rid, a, b in [("barcode", 0, 13), ("od", 14, len(text))]
        ],
    }))
    plan = WorkflowPlan.model_validate_json(json.dumps({
        "experiment_id": spec.experiment_id, "plan_version": "v1", "reason": "local measurement test",
        "actions": [
            {"kind": "operator", "action_id": "scan", "operation": "answer", "requirement_ids": ["barcode"],
             "form": {"prompt": "Scan plate barcode", "fields_schema": {}}},
            {"kind": "device", "action_id": "acquire", "operation": "read", "requirement_ids": ["od"],
             "resources": ["reader"], "depends_on": ["scan"]},
        ],
    }))
    readings = dict.fromkeys(WELLS, 0.005)
    events = [
        ExecutionEvent.model_validate_json(json.dumps({
            "event_id": f"e{i}", "run_id": "run", "plan_version": "v1", "source": "local_mock", "sequence": i,
            "timestamp": "2026-12-01T10:00:00Z", "kind": obs.kind, "action_id": obs.action_id, "payload": payload,
        }))
        for i, obs, payload in [(1, scan, {"barcode": "scan-827"}), (2, read, {"wavelength_nm": 492, "readings": readings})]
    ]
    reported = {"protocol": "L1", "plate": "scan-827", "wavelength_nm": 492, "readings": readings, "mean": 0.005,
                "above_threshold": [], "passed": True}

    def barcode_present(candidates):
        event = scan.select(candidates)
        ok = isinstance(event.payload["barcode"], str) and event.payload["barcode"].strip()
        return RequirementFinding("passed" if ok else "failed", (event.event_id,))

    return dict(spec=spec, plan=plan, run_id="run", source="local_mock", run_status="completed",
                events=events, reported=reported,
                checks={"barcode": barcode_present, "od": observed_fields(read, {"wavelength_nm": 492})},
                recompute=wash_from_events(scan, read, threshold=0.005, wavelength_nm=492))


def test_measurement_report_and_trace_round_trip(case):
    case["events"].reverse()
    r = verify_result(**case)
    assert r.verification == "passed" and r.source == "local_mock"
    assert r.evidence_by_requirement == {"barcode": ("e1",), "od": ("e2",)}
    assert r.result == case["reported"]
    assert ExperimentResult.model_validate_json(r.model_dump_json()) == r


def test_completed_run_can_fail_wash(case):
    case["events"][1].payload["readings"]["H12"] = 0.101
    case["reported"]["readings"]["H12"] = 0.101
    case["reported"].update(mean=0.006, above_threshold=["H12"], passed=False)
    r = verify_result(**case)
    assert (r.run_status, r.verification) == ("completed", "passed")
    assert r.result["passed"] is False


@pytest.mark.parametrize("change", [{"plate": "wrong"}, {"mean": 0}, {"passed": 1}, {"unrequested": 0}])
def test_bad_result_fields_fail(case, change):
    case["reported"].update(change)
    assert verify_result(**case).verification == "failed"


def test_reject_missing_result_key_and_wrong_observed_wavelength(case):
    del case["reported"]["mean"]
    assert verify_result(**case).verification == "failed"
    case["reported"].update(mean=0.005, wavelength_nm=490)
    case["events"][1].payload["wavelength_nm"] = 490
    assert verify_result(**case).verification == "failed"


def test_missing_evidence_and_unresolved_questions(case):
    event = case["events"].pop()
    assert verify_result(**case).verification == "unverified"
    case["events"].append(event.model_copy(update={"kind": "command.requested"}))
    assert verify_result(**case).verification == "unverified"
    case["events"][-1] = event
    check = case["checks"].pop("od")
    assert verify_result(**case).verification == "unverified"
    case["checks"]["od"] = check
    case["spec"] = case["spec"].model_copy(update={"ambiguities": ("Unresolved acquisition requirement",)})
    assert verify_result(**case).verification == "unverified"


def test_missing_or_ambiguous_measurements_do_not_verify(case):
    read = case["events"][1]
    case["events"].append(read.model_copy(update={"event_id": "repeat", "sequence": 3}))
    assert verify_result(**case).verification == "unverified"
    case["events"].pop()
    del read.payload["readings"]["F2"]
    assert verify_result(**case).verification == "failed"


@pytest.mark.parametrize("change", [{"source": "platform"}, {"plan_version": "v2"}, {"run_id": "elsewhere"},
                                    {"event_id": "e1"}, {"sequence": 1}, {"action_id": "invented"}])
def test_event_identity_and_provenance(case, change):
    case["events"][-1] = case["events"][-1].model_copy(update=change)
    with pytest.raises(ValueError):
        verify_result(**case)


def test_other_actions_cannot_supply_requirement_evidence(case):
    case["checks"]["od"] = lambda _: RequirementFinding("passed", ("e1",))
    with pytest.raises(ValueError, match="Unlinked"):
        verify_result(**case)


def test_public_protocol_result_shapes_include_stop_cases():
    # Intake preserves the union of normal/stop keys. A report in either documented shape
    # is syntactically valid; examples with no run evidence must still remain unverified.
    import re

    for protocol in sorted((ROOT / "challenges").glob("level-*.md")):
        text = protocol.read_text()
        examples = [json.loads(raw) for raw in re.findall(r"```json\s*\n(.*?)\n```", text, re.S)]
        if not examples:
            continue  # the unseen protocol has no declared result yet
        shapes = [tuple(example) for example in examples]
        spec = fixture(ExperimentSpec).model_copy(update={"output_keys": tuple(dict.fromkeys(k for s in shapes for k in s))})
        kwargs = dict(spec=spec, plan=fixture(WorkflowPlan), run_id="syntax-only", source="local_mock",
                      run_status="completed", checks={}, events=[], output_variants=shapes)
        for example in examples:
            assert verify_result(**kwargs, reported=example).verification == "unverified"
            assert verify_result(**kwargs, reported=dict(example, extraneous=True)).verification == "failed"
            assert verify_result(**kwargs, reported={k: v for k, v in example.items() if k != "protocol"}).verification == "failed"
    with pytest.raises(ValueError, match="cover exactly"):
        verify_result(**dict(kwargs, output_variants=[("invented",)]), reported={})


def test_wash_requires_matching_plate_and_barcode_before_acquisition(case):
    scan, read = case["events"]
    case["events"] = [scan.model_copy(update={"plate_id": "P1"}), read.model_copy(update={"plate_id": "P2"})]
    assert verify_result(**case).verification == "failed"
    case["events"] = [scan.model_copy(update={"sequence": 3}), read]
    assert verify_result(**case).verification == "failed"
