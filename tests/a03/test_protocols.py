"""Public organizer documents serve as the full, unmodified fixture inputs."""

from pathlib import Path

import pytest

from nightshift.contracts import ExperimentSpec
from nightshift.intake import extract_intake, extract_spec

CHALLENGES = Path(__file__).resolve().parents[2] / "challenges"
# These expectations describe public output schemas. They contain no measurements.
OUTPUTS = {
    1: "protocol plate wavelength_nm readings mean above_threshold passed",
    2: "protocol plate weighings spin wavelength_nm readings mean",
    3: "protocol plate raw read_difference_pct used blank fit samples",
    4: "protocol plate history readings mean",
    5: "protocol plate initials read_mode wavelength_nm readings mean operator_steps spill carrier carrier_retracted stopped",
    6: "protocol plate prewarm mix settle_spin reads rates mean_rate history",
    7: "protocol plates started_at ended_at makespan_s history",
}


def protocol(level):
    path, = CHALLENGES.glob(f"level-{level}-*.md")
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("level", OUTPUTS)
def test_complete_protocol(level):
    text = protocol(level)
    spec = extract_spec("fixture", text)
    assert spec.protocol_text == text
    assert spec.output_keys == tuple(OUTPUTS[level].split())
    assert spec.ambiguities == ()
    assert all(text[r.source.start:r.source.end] == r.source.quote for r in spec.requirements)
    assert ExperimentSpec.model_validate_json(spec.model_dump_json()) == spec


def test_wash_threshold_operator_and_return():
    intake = extract_intake("fixture", protocol(1))
    assert [(b.operator, b.threshold.value, b.threshold.unit) for b in intake.comparisons] == [("gt", 0.005, "OD")]
    form, = intake.operator_inputs
    assert form.name == "barcode" and form.field_type == "text" and "goes into the reader" in form.when
    assert any("plate is with the operator" in c.source.quote for c in intake.clauses)
    amounts = {(r.quantity.value, r.quantity.unit) for r in intake.spec.requirements if r.quantity}
    assert amounts == {(492, "nm"), (500, "rpm"), (60, "s"), (0.005, "OD")}


def test_balance_threshold_and_stop_shape():
    intake = extract_intake("fixture", protocol(2))
    bounds = {(b.operator, b.threshold.value, b.threshold.unit) for b in intake.comparisons}
    assert bounds >= {("le", 2, "g"), ("gt", 2, "g")}
    assert [f.field_type for f in intake.operator_inputs] == ["text", "number", "number"]
    assert intake.result_shapes[1].keys == intake.result_shapes[0].keys
    assert "third weighing" in intake.result_shapes[1].qualifier.quote
    assert '"spin": null' in intake.result_shapes[1].source.quote
    assert any("at most 3 weighings" in c.source.quote and "condition" in c.roles for c in intake.clauses)
    assert any("acknowledge_max_cycles()" in c.source.quote and "condition" in c.roles for c in intake.clauses)
    assert all(r.quantity.value not in {92.4, 88.9} for r in intake.spec.requirements if r.quantity)


def test_plate_map_choice_and_formula():
    intake = extract_intake("fixture", protocol(3))
    assert any("S25 to S30" in c.source.quote and "plate_map" in c.roles for c in intake.clauses)
    assert any("|A − B| / mean(A, B)" in c.source.quote and "Otherwise" in c.source.quote for c in intake.clauses)
    assert any("sample standard deviation / mean" in c.source.quote for c in intake.clauses)
    choice = intake.operator_inputs[1]
    assert (choice.name, choice.field_type, choice.choices) == ("read", "choice", ("A", "B"))
    assert choice.when.startswith("only when the reads disagree")
    bounds = {(b.operator, b.threshold.value, b.threshold.unit) for b in intake.comparisons}
    assert bounds >= {("gt", 5, "%"), ("gt", 20, "%"), ("lt", 10, "ng/mL"), ("gt", 80, "ng/mL")}


def test_operator_fields_and_conditional_result_key():
    intake = extract_intake("fixture", protocol(5))
    fields = {f.name: f for f in intake.operator_inputs}
    assert list(fields) == ["barcode", "initials", "read_mode", "lid_removed", "plate_removed", "spill", "cleaned"]
    assert fields["read_mode"].choices == ("full plate", "columns 1-6")
    assert fields["cleaned"].field_type == "boolean" and "only after a spill" in fields["cleaned"].when
    normal, stopped = intake.result_shapes
    assert set(stopped.keys) - set(normal.keys) == {"stopped"}
    assert "third answer" in stopped.qualifier.quote
    assert any('After the third "no"' in c.source.quote and "condition" in c.roles for c in intake.clauses)


def test_kinetic_offsets_overlap_and_actual_times():
    intake = extract_intake("fixture", protocol(6))
    window, = intake.timings
    assert (window.relation, window.anchor) == ("target_offsets", "T0")
    assert [(q.value, q.unit) for q in window.offsets] == [(v, "min") for v in (5, 10, 15, 20)]
    assert (window.tolerance.value, window.tolerance.unit) == (30, "s")
    assert any("must overlap in time" in c.source.quote and "timing" in c.roles for c in intake.clauses)
    assert any("actual start times" in c.source.quote and "least-squares slope" in c.source.quote for c in intake.clauses)
    assert any(b.threshold.value == 36.5 and b.operator == "ge" for b in intake.comparisons)


def test_five_plate_windows_anchors_and_barcodes():
    intake = extract_intake("fixture", protocol(7))
    assert [f.name for f in intake.operator_inputs] == [f"barcode_{i}" for i in range(1, 6)]
    assert all("in one form" in f.when for f in intake.operator_inputs)
    first, second = intake.timings
    assert (first.relation, first.anchor) == ("within_after", "the end of the settle spin")
    assert (second.relation, second.anchor) == ("between_after", "the start of read 1")
    assert [q.value for q in first.offsets] == [5]
    assert [(q.value, q.unit) for q in second.offsets] == [(9, "min"), (11, "min")]
    assert any("2 plates of the level, or 1 plate and CW" in c.source.quote for c in intake.clauses)
