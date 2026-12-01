"""Model composition regressions using the exact acceptance protocol and local response fixtures."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nightshift.model_api import compose_protocol
from nightshift.model_api._grounding import Grounding

EXAMPLE = Path(__file__).resolve().parents[2] / "nightshift/model_api/examples/single-well-reader.txt"
KEY_QUESTION = "Which exact top-level keys should the RESULT object contain?"


def reply(data, stage):
    return SimpleNamespace(
        id=f"test-{stage}",
        status="completed",
        model="fixture",
        output_text=json.dumps(data),
        usage=SimpleNamespace(input_tokens=20, output_tokens=7),
    )


def compose(text, create_response):
    return compose_protocol("practice", text, model="fixture", device_set="sim-2", create_response=create_response)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("DEVICE_SET", "sim-2")


def d6_proposal():
    return {
        "actions": [
            {
                "action_id": "read",
                "kind": "device",
                "operation": "measurement_controller.read_absorbance",
                "resources": ["reader"],
                "requirement_ids": ["r1", "r2", "r2.q1", "r2.instruction.1", "r3", "r3.q1", "r3.q2", "r4", "r5", "r6"],
                "parameters": {
                    "wells": ["D6"],
                    "wavelength": 492,
                    "reference_wavelength": 0,
                    "bandwidth": 10,
                    "flashes": 10,
                    "settle_time": 0,
                    "plate_layout": "96",
                },
                "expected_effects": {
                    "quantity_bindings": {"r2.q1": "wavelength", "r3.q1": "bandwidth", "r3.q2": "settle_time"},
                    "output_keys": ["readings", "wavelength_nm"],
                },
            }
        ]
    }


def d6_review(questions):
    return {
        "evidence": [{"clause_id": "r2", "role": "instruction", "quote": "only well D6 at 492 nm once"}],
        "questions": questions,
    }


def test_exact_example_two_stage_prompts_and_duplicate_question_receipt():
    protocol = EXAMPLE.read_text()
    assert protocol == (
        "A lidless 96-well plate is already loaded in the event reader with the carrier retracted.\n"
        "Read the absorbance of only well D6 at 492 nm once.\n"
        "Use reference_wavelength=0 (no reference), bandwidth=10 nm, flashes=10, "
        'settle_time=0 ms and plate_layout="96".\n'
        "Leave the plate in the reader. Report the measured optical density under D6 in the readings map and the "
        "measurement wavelength in wavelength_nm.\nRESULT keys: readings, wavelength_nm.\n"
    )
    create = Mock(side_effect=[reply(d6_review([KEY_QUESTION]), "intake"), reply(d6_proposal(), "planning")])
    result = compose(protocol, create)
    assert result.status == "candidate", result.error
    assert result.spec.output_keys == ("readings", "wavelength_nm") and result.spec.protocol_text == protocol
    assert result.plan.actions[0].parameters["wells"] == ["D6"]
    first, second = [call.kwargs for call in create.call_args_list]
    intake, planning = [json.loads(c["input"]) for c in (first, second)]
    facts = intake["source_facts"]
    assert intake["clauses"]["r2"] == "Read the absorbance of only well D6 at 492 nm once."
    assert facts == planning["source_facts"] and planning["spec"] == result.spec.model_dump(mode="json")
    assert facts["reads"] == [{"requirement_id": "r2", "wells": ["D6"], "wavelength_nm": 492, "once": True}]
    assert facts["result_declarations"] == [
        {"keys": ["readings", "wavelength_nm"], "requirement_id": "r6", "start": 399, "end": 436, "qualifier": None}
    ]
    (correction,) = result.grounding_corrections
    assert correction.question == KEY_QUESTION and correction.keys == result.spec.output_keys
    assert protocol[correction.source.start : correction.source.end] == "RESULT keys: readings, wavelength_nm."
    assert [r.response_id for r in result.requests] == ["test-intake", "test-planning"]
    for request, receipt in zip((first, second), result.requests, strict=True):
        material = {k: request[k] for k in ("instructions", "input", "text", "model")}
        assert (
            receipt.prompt_sha256
            == hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        )
        assert (receipt.input_tokens, receipt.output_tokens) == (20, 7)


def test_keys_from_excluded_example_available_to_intake_without_example_values():
    protocol = 'Inspect the empty carrier.\n## Result\n```json\n{"ready": "example-only-value"}\n```'
    create = Mock(return_value=reply({"questions": ["Which position is the carrier in?"], "evidence": []}, "intake"))
    result = compose(protocol, create)
    assert result.spec.ambiguities == ("Which position is the carrier in?",)
    payload = json.loads(create.call_args.kwargs["input"])
    assert "example-only-value" not in create.call_args.kwargs["input"]
    assert payload["source_facts"]["result_declarations"][0]["keys"] == ["ready"]


def test_explicit_alternate_key_declaration_corrects_a03_missing_key_only():
    protocol = (
        "Retract the empty reader carrier. Output a RESULT JSON object with exactly these top-level keys: "
        "`carrier_retracted`."
    )
    create = Mock(return_value=reply({"questions": ["Which carrier is loaded?"], "evidence": []}, "intake"))
    result = compose(protocol, create)
    assert result.spec.output_keys == ("carrier_retracted",)
    assert result.spec.ambiguities == ("Which carrier is loaded?",)
    assert result.grounding_corrections[0].question == KEY_QUESTION
    assert len(result.requests) == 1 and result.status == "blocked"


@pytest.mark.parametrize(
    ("protocol", "question"),
    [
        ("Read D6. RESULT keys: readings.", "wavelength"),
        ("Read absorbance at 492 nm. RESULT keys: readings.", "wells"),
        ("Read D6 at 492 nm.", "keys"),
    ],
)
def test_silent_extractor_cannot_fill_absent_choices_from_the_device_catalog(protocol, question):
    result = compose(protocol, Mock(return_value=reply({"evidence": [], "questions": []}, "intake")))
    assert result.status == "blocked" and len(result.requests) == 1
    assert any(question in q.lower() for q in result.spec.ambiguities)


@pytest.mark.parametrize(
    "question",
    [
        "What fields?",
        "Which RESULT keys and units should the object contain?",
        "Does `signal` mean raw or blank-corrected absorbance?",
    ],
)
def test_open_scientific_or_operator_question_is_preserved(question):
    result = compose(EXAMPLE.read_text(), Mock(return_value=reply(d6_review([question]), "intake")))
    assert result.status == "blocked" and result.spec.ambiguities == (question,)
    assert result.grounding_corrections == ()


def test_explicitly_questioned_result_keys_are_never_auto_answered():
    protocol = "Inspect the carrier. RESULT keys: state. Should the output keys change?"
    result = compose(protocol, Mock(return_value=reply({"questions": [KEY_QUESTION], "evidence": []}, "intake")))
    assert KEY_QUESTION in result.spec.ambiguities and result.grounding_corrections == ()


def test_compact_planner_grounding_uses_the_node_response_shape():
    context = Grounding.from_protocol("reader", EXAMPLE.read_text())
    body = context.prepare(
        "planning",
        {
            "instructions": "Choose source-bound nodes.",
            "input": "{}",
            "text": {"format": {"name": "workflow_graph"}},
        },
    )
    assert body["instructions"].startswith("Choose source-bound nodes.")
    assert "details_json to null" in body["instructions"]
    assert "source_facts" in json.loads(body["input"])


def test_bound_instructions_are_attached_to_both_stages_without_rewriting():
    text = "Wait at most 5 s; start within 12 s after the first read. RESULT keys: elapsed."
    context = Grounding.from_protocol("bounded", text)
    for stage in ("intake", "planning"):
        body = context.prepare(stage, {"instructions": "facade instructions", "input": "{}"})
        facts = json.loads(body["input"])["source_facts"]
        (bound,) = facts["comparisons"]
        (window,) = facts["time_windows"]
        assert (bound["operator"], bound["threshold"]) == ("le", {"value": 5, "unit": "s"})
        assert (window["anchor"], window["offsets"]) == ("the first read", [{"value": 12, "unit": "s"}])
        assert all(
            text[obj["source"]["start"] : obj["source"]["end"]] == obj["source"]["quote"] for obj in (bound, window)
        )


@pytest.mark.parametrize(
    ("change", "code"), [("wells", "grounding.wells"), ("repeat", "grounding.read"), ("extra_key", "grounding.outputs")]
)
def test_candidate_must_respect_exact_source_bounds_and_keys(change, code):
    proposal = d6_proposal()
    action = proposal["actions"][0]
    if change == "wells":
        action["parameters"]["wells"].append("D7")
    elif change == "repeat":
        proposal["actions"].append(dict(action, action_id="second_read"))
    else:
        action["expected_effects"]["output_keys"].append("guessed")
    result = compose(
        EXAMPLE.read_text(), Mock(side_effect=[reply(d6_review([]), "intake"), reply(proposal, "planning")])
    )
    assert result.status == "blocked" and result.error.code == code and len(result.requests) == 2


def test_separate_grounded_declaration_does_not_create_spurious_setting_question():
    protocol = "Read well D6. Use a measurement wavelength of 492 nm. RESULT keys: readings."
    context = Grounding.from_protocol("single", protocol)
    (read,) = context.facts["reads"]
    assert (read["wavelength_nm"], read["wavelength_nm_source_id"]) == (492, "r2")
    spec, corrections = context.reconcile(context.intake.spec)
    assert spec.ambiguities == () and corrections[0].wavelength_nm == 492
    assert corrections[0].source.quote == "Use a measurement wavelength of 492 nm."


def test_second_read_cannot_inherit_an_unrelated_read_wavelength():
    protocol = "Read A1 at 492 nm. Read D6. RESULT keys: readings."
    result = compose(protocol, Mock(return_value=reply({"questions": [], "evidence": []}, "intake")))
    assert result.spec.ambiguities == ("Which measurement wavelength applies to r2?",)
    assert len(result.requests) == 1


def test_catalog_only_supplies_fixed_implementation_fields():
    create = Mock(return_value=reply(d6_review(["Which plate?"]), "intake"))
    compose(EXAMPLE.read_text(), create)
    fixed = json.loads(create.call_args.kwargs["input"])["source_facts"]["fixed_reader_settings"]
    assert fixed["source_ref"].startswith("DEVICES.md#")
    assert {k: v["const"] for k, v in fixed["parameters"].items()} == {
        "reference_wavelength": 0,
        "bandwidth": 10,
        "flashes": 10,
        "settle_time": 0,
        "plate_layout": "96",
    }


def test_unlinked_extra_read_cannot_evade_once_limit():
    proposal = d6_proposal()
    original = proposal["actions"][0]
    proposal["actions"].append(dict(original, action_id="unlinked", requirement_ids=["r6"], expected_effects={}))
    result = compose(
        EXAMPLE.read_text(), Mock(side_effect=[reply(d6_review([]), "intake"), reply(proposal, "planning")])
    )
    assert result.error.code == "grounding.read" and len(result.requests) == 2
