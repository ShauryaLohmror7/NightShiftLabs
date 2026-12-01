"""Run after A03, A05, A06 and A09 are present. All observations and inputs are local fixtures."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nightshift.capabilities import catalog
from nightshift.compiler import CompiledWorkflow, compile_plan
from nightshift.contracts import ErrorEnvelope, LabState
from nightshift.guardian import validate
from nightshift.intake import extract_spec
from nightshift.planning import build_plan


def main():
    capabilities = catalog("sim-2")
    state = LabState.model_validate_json(
        json.dumps(
            {
                "timestamp": "2026-12-01T10:00:00Z",
                "source": "local_mock",
                "connection": "connected",
                "plate_locations": {"practice": "READER"},
                "resource_states": {"reader.carrier": "extended"},
                "evidence_ids": ["mock-carrier-observation"],
            }
        )
    )
    params = {
        "wells": ["A2", "H11"],
        "wavelength": 492,
        "reference_wavelength": 0,
        "bandwidth": 10,
        "flashes": 10,
        "settle_time": 0,
        "plate_layout": "96",
    }
    text = (
        "Collect lot (text). Wait for 0.25 minutes. "
        f"Run reader.measurement_controller.read_absorbance with {json.dumps(params)}. "
        "RESULT keys: lot, readings."
    )
    spec = extract_spec("practice", text)
    before = build_plan(spec, capabilities)
    failed = validate(spec, before, capabilities, state)
    assert failed.status == "failed", failed
    assert {i.rule_id for i in failed.issues if i.severity != "warning"} == {"state.interlock"}, failed

    after = build_plan(spec, capabilities, previous=before, issues=failed.issues)
    checked = validate(spec, after, capabilities, state)
    assert checked.status == "passed", checked
    assert len(after.changed_action_ids) == 2 and after.parent_version == before.plan_version
    assert after.evidence_ids == ("mock-carrier-observation",)
    with TemporaryDirectory() as tmp:
        compiled = compile_plan(spec, after, checked, Path(tmp) / "carrier-practice")
        # A06 refuses physical compilation until Guardian's dispatch-time recheck has an adapter.
        assert isinstance(compiled, ErrorEnvelope) and compiled.code == "unbound_runtime_guard", compiled
        assert compiled.issues and all(i.rule_id == "guard.recheck" for i in compiled.issues)
        assert not (Path(tmp) / "carrier-practice").exists()

        form_spec = extract_spec("form-practice", "Collect lot (text). Wait for 0.25 minutes. RESULT keys: lot.")
        form_plan = build_plan(form_spec, capabilities)
        form_verdict = validate(form_spec, form_plan, capabilities, state)
        assert form_verdict.status == "passed", form_verdict
        compiled = compile_plan(form_spec, form_plan, form_verdict, Path(tmp) / "form-practice")
        assert isinstance(compiled, CompiledWorkflow), compiled
        assert set(compiled.action_map) == {a.action_id for a in form_plan.actions}


if __name__ == "__main__":
    main()
