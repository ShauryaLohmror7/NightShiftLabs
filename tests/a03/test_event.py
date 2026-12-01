import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nightshift.intake import event_extractor


def bind(payload, status="completed"):
    response = SimpleNamespace(status=status, output_text=json.dumps(payload))
    create = Mock(return_value=response)
    record = Mock()
    return event_extractor(create_response=create, model="fixture-model", record_usage=record), response, create, record


def test_event_model_consumes_sources_and_preserves_wire_spec():
    response_data = {"evidence": [{"clause_id": "r1", "role": "condition",
                                   "quote": "If the carrier is empty, close it."}], "questions": []}
    extractor, response, create, record = bind(response_data)
    text = "If the carrier is empty, close it. Inspect the carrier. RESULT: closed."
    spec = extractor("trial", text)
    record.assert_called_once_with(response)
    args = create.call_args.kwargs
    assert args["model"] == "fixture-model" and args["store"] is False
    assert args["text"]["format"]["strict"] and args["max_output_tokens"] > 0
    assert json.loads(args["input"])["r1"] == response_data["evidence"][0]["quote"]
    assert spec.protocol_text == text and spec.output_keys == ("closed",) and not spec.ambiguities
    assert any("condition" in r.requirement_id and r.source.quote == response_data["evidence"][0]["quote"]
               for r in spec.requirements)


@pytest.mark.parametrize("role,quote", [("timing", "30 s"), ("instruction", "invented speed")])
def test_untraceable_model_submissions_block(role, quote):
    extractor, response, _, record = bind({"evidence": [{"clause_id": "r1", "role": role, "quote": quote}],
                                         "questions": []})
    spec = extractor("trial", "Inspect the carrier. RESULT: state.")
    record.assert_called_once_with(response)
    assert spec.ambiguities and all(r.quantity is None for r in spec.requirements)
    assert quote not in [r.source.quote for r in spec.requirements]


@pytest.mark.parametrize("status,payload", [("completed", {"invented": 5}), ("incomplete", {})])
def test_malformed_and_incomplete_model_responses_block_and_are_recorded(status, payload):
    extractor, response, _, record = bind(payload, status)
    spec = extractor("trial", "Inspect the carrier. RESULT: state.")
    record.assert_called_once_with(response)
    assert spec.ambiguities


def test_model_cannot_remove_local_questions_or_substitute_new_values():
    extractor, _, _, _ = bind({"evidence": [], "questions": ["Where should the plate finish?"]})
    spec = extractor("trial", "Mix at the usual speed. RESULT: done.")
    assert "Where should the plate finish?" in spec.ambiguities
    assert any("duration" in q for q in spec.ambiguities)
    assert all(r.quantity is None for r in spec.requirements)


def test_model_substring_preserves_governing_negation():
    extractor, _, _, _ = bind({"evidence": [{"clause_id": "r1", "role": "instruction", "quote": "spin"}],
                               "questions": []})
    spec = extractor("trial", "Do not spin the plate. RESULT: reason.")
    assert spec.requirements[-1].source.quote == "Do not spin the plate."
