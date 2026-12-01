import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from nightshift.contracts import DOCUMENTS, schema_catalog

ROOT = Path(__file__).resolve().parents[2]
WIRE = ROOT / "contracts/v1"


def fixture(name):
    return json.loads((WIRE / "fixtures" / f"{name}.json").read_text())


def test_export_matches_models():
    catalog = json.loads((WIRE / "schema.json").read_text())
    assert catalog == schema_catalog()
    Draft202012Validator.check_schema(catalog)
    assert {p.stem for p in (WIRE / "fixtures").glob("*.json")} == {m.__name__ for m in DOCUMENTS}


@pytest.mark.parametrize("model", DOCUMENTS)
def test_fixture_round_trip(model):
    raw = json.dumps(fixture(model.__name__))
    parsed = model.model_validate_json(raw)
    assert model.model_validate_json(parsed.model_dump_json()) == parsed
    schema = schema_catalog() | {"$ref": f"#/$defs/{model.__name__}"}
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(json.loads(raw))


@pytest.mark.parametrize(("name", "pointer", "value"), [
    ("ExperimentSpec", ("requirements", 0, "source", "end"), 999),
    ("ExperimentSpec", ("requirements", 0, "quantity"), {"unit": "unknown", "value": 20}),
    ("WorkflowPlan", ("actions", 0, "depends_on"), ["close-carrier"]),
    ("WorkflowPlan", ("actions", 0, "depends_on"), ["missing"]),
    ("WorkflowPlan", ("actions", 0, "max_iterations"), 0),
    ("WorkflowPlan", ("actions", 0, "kind"), "arbitrary_code"),
    ("WorkflowPlan", ("actions", 0, "kind"), "operator"),
    ("DeviceCapability", ("device_set",), "sim-11"),
    ("ExecutionEvent", ("timestamp",), "2026-12-01T10:00:00"),
    ("ExecutionEvent", ("sequence",), 0),
    ("ExecutionEvent", ("source",), "fixture_is_live"),
    ("ValidationResult", ("status",), "passed"),
    ("ExperimentResult", ("verification",), "passed"),
    ("Schedule", ("intervals", 0, "start_s"), 2),
    ("FaultScenario", ("source",), "platform"),
])
def test_invalid_wire_data(name, pointer, value):
    data = fixture(name)
    target = data
    for key in pointer[:-1]:
        target = target[key]
    target[pointer[-1]] = value
    model = next(m for m in DOCUMENTS if m.__name__ == name)
    with pytest.raises(ValidationError):
        model.model_validate_json(json.dumps(data))
