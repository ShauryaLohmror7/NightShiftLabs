import pytest
from pydantic import ValidationError

from nightshift.intake import extract_intake, extract_spec


def test_independent_unicode_crlf_request():
    text = ("📋 Inspect the empty carrier.\r\n\r\nAsk for `lot_code` (text) before loading. "
            "Shake the plate at 713 rpm for 17 seconds. Read all 24 wells at 452 nm. "
            "RESULT keys: lot_code, peak_od and ended_at.")
    intake = extract_intake("new", text)
    assert intake.spec.output_keys == ("lot_code", "peak_od", "ended_at")
    assert not intake.spec.ambiguities
    assert [f.name for f in intake.operator_inputs] == ["lot_code"]
    assert [(r.quantity.value, r.quantity.unit) for r in intake.spec.requirements if r.quantity] == [
        (713, "rpm"), (17, "s"), (452, "nm"),
    ]
    assert all(text[r.source.start:r.source.end] == r.source.quote for r in intake.spec.requirements)


def test_ambiguous_request_stays_blocked():
    spec = extract_spec("new", "Mix the plate briefly. Read the plate.")
    assert spec.ambiguities and spec.output_keys == ()
    assert all(r.quantity is None for r in spec.requirements)
    assert all(any(term in q for q in spec.ambiguities) for term in ("speed", "duration", "wavelength", "RESULT"))


def test_amounts_from_other_actions_do_not_satisfy_missing_values():
    spec = extract_spec("new", "Mix for 7 s. Spin at 301 rpm for 11 s. RESULT keys: elapsed.")
    assert any("speed" in q for q in spec.ambiguities)


def test_unsupported_unit_stays_visible():
    spec = extract_spec("new", "Collect 11 µL. Wait for 0.3 s. RESULT: elapsed.")
    assert any("11 µL" in q for q in spec.ambiguities)
    assert [(r.quantity.value, r.quantity.unit) for r in spec.requirements if r.quantity] == [(0.3, "s")]


def test_nested_keys_and_example_quantities_do_not_leak():
    spec = extract_spec("new", 'Inspect the carrier. RESULT: {"summary":{"example":"15 rpm"},"and":null}')
    assert spec.output_keys == ("summary", "and")
    assert all(r.quantity is None for r in spec.requirements)


def test_unrelated_json_is_not_a_result():
    spec = extract_spec("new", '## Input example\n```json\n{"surprise":"99 rpm"}\n```\n## Procedure\nInspect the carrier.')
    assert spec.output_keys == ()
    assert not any(r.quantity for r in spec.requirements)


def test_bad_result_duplicate_key_is_explicit():
    spec = extract_spec("new", 'Inspect the carrier. RESULT: {"found": true, "found": 2}')
    assert spec.ambiguities and spec.output_keys == ()


def test_plain_fenced_result_shape():
    spec = extract_spec("new", 'Inspect the carrier.\nResult:\n```json\n{"arrivals": [], "ok": true}\n```')
    assert spec.output_keys == ("arrivals", "ok") and not spec.ambiguities


@pytest.mark.parametrize("text", ["", "  \t\r\n"])
def test_empty_wire_text_is_invalid(text):
    with pytest.raises(ValidationError):
        extract_spec("new", text)


def test_title_only_has_clarification():
    spec = extract_spec("new", "# Request")
    assert spec.requirements[0].source.quote == "# Request" and spec.ambiguities


def test_inline_json_does_not_hide_preceding_parameters():
    text = 'Mix for 7 s at 341 rpm. RESULT: {"specimen":"example. value","od":0}'
    spec = extract_spec("new", text)
    assert [(r.quantity.value, r.quantity.unit) for r in spec.requirements if r.quantity] == [(7, "s"), (341, "rpm")]
    assert spec.output_keys == ("specimen", "od") and not spec.ambiguities


def test_conjoined_underdefined_action():
    spec = extract_spec("new", "Mix at 400 rpm for 20 s then spin the plate. RESULT: done.")
    assert any("speed" in q and "spin" in q for q in spec.ambiguities)
    assert any("duration" in q and "spin" in q for q in spec.ambiguities)


def test_missing_incubation_conditions_are_questions():
    spec = extract_spec("new", "Incubate the plate. Return `reading`.")
    assert any("temperature" in q for q in spec.ambiguities)
    assert any("duration" in q for q in spec.ambiguities)


def test_protocol_amendment_flows_through_without_fixture_lookup():
    text = "Mix at 350 rpm for 22 s. Check optical density above 0.041. Output: confirmed."
    spec = extract_spec("different identifier", text)
    assert spec.output_keys == ("confirmed",)
    assert [(r.quantity.value, r.quantity.unit) for r in spec.requirements if r.quantity] == [
        (350, "rpm"), (22, "s"), (0.041, "OD"),
    ]


def test_hyphen_range_and_negative_temperature():
    text = "Mix at 300-520 rpm for 12 seconds. Hold at −3 °C. RESULT: outcome."
    spec = extract_spec("practice", text)
    assert [(r.quantity.value, r.quantity.unit) for r in spec.requirements if r.quantity] == [
        (300, "rpm"), (520, "rpm"), (12, "s"), (-3, "degC"),
    ]


def test_named_operator_input_without_declared_type_escalates():
    spec = extract_spec("practice", "Ask the operator for `ticket`. Inspect the rack. RESULT should contain ticket.")
    assert spec.output_keys == ("ticket",)
    assert any("input type" in q and "ticket" in q for q in spec.ambiguities)


def test_molar_concentration_cannot_become_wavelength():
    spec = extract_spec("practice", "Inspect the 15 nM standard. RESULT: signal.")
    assert any("15 nM" in q for q in spec.ambiguities)
    assert not any(r.quantity for r in spec.requirements)
