import copy
import json
from pathlib import Path

import pytest

from nightshift.contracts import ExperimentSpec, LabState, ValidationResult, WorkflowPlan
from nightshift.guardian import guard_action, validate

FIXTURES = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def setup_carrier():
    spec, plan, cap, state = map(fixture, ("ExperimentSpec", "WorkflowPlan", "DeviceCapability", "LabState"))
    state.update(connection="connected", plate_locations={"P": "IN_1"}, resource_states={"reader.carrier": "extended"})
    close = plan["actions"][0]
    plan["actions"].append(
        action("report", depends_on=[close["action_id"]], expected_effects={"output_keys": list(spec["output_keys"])})
    )
    return spec, plan, [cap], state


def action(key, **overrides):
    return dict({"action_id": key, "kind": "compute", "operation": key, "requirement_ids": []}, **overrides)


def rules(result):
    return {i.rule_id for i in result.issues if i.severity != "warning"}


def test_published_wire_fixtures_block_without_mutation():
    args = [fixture("ExperimentSpec"), fixture("WorkflowPlan"), [fixture("DeviceCapability")], fixture("LabState")]
    before = copy.deepcopy(args)
    result = validate(*args, schedule=fixture("Schedule"))
    assert result.status == "blocked"
    assert {"result.missing", "state.observation"} <= rules(result)
    assert ValidationResult.model_validate_json(result.model_dump_json()) == result
    assert args == before


def test_repaired_fixture_passes_with_actionable_runtime_guard():
    args = setup_carrier()
    result = validate(*args)
    assert result.status == "passed"
    assert [(i.rule_id, i.action_id) for i in result.issues] == [("guard.recheck", "close-carrier")]
    args[-1]["resource_states"]["reader.carrier"] = None
    blocked = validate(*args)
    issue = next(i for i in blocked.issues if i.rule_id == "state.interlock")
    assert blocked.status == "blocked"
    assert issue.action_id == "close-carrier" and issue.source_ref == "fixture-event-1"
    assert issue.expected and issue.actual == {"reader.carrier": None} and issue.remediation


def test_missing_result_key_and_requirement():
    spec, plan, caps, state = setup_carrier()
    spec["output_keys"].append("new_key")
    plan["actions"][0]["requirement_ids"] = ["r_other"]
    result = validate(spec, plan, caps, state)
    assert result.status == "failed"
    assert rules(result) == {"result.missing", "requirement.missing", "requirement.reference"}
    assert next(i.source_ref for i in result.issues if i.rule_id == "requirement.missing").endswith("[0:33]")


@pytest.mark.parametrize("bad_ref", ["not-an-action", "close-carrier"])
def test_canonical_graph_errors_are_structured(bad_ref):
    args = setup_carrier()
    args[1]["actions"][0]["depends_on"] = [bad_ref]
    result = validate(*args)
    assert rules(result) == {"schema.invalid"}
    assert result.issues[0].source_ref.startswith("WorkflowPlan")


@pytest.mark.parametrize(
    ("which", "expected"),
    [
        ("wrong_command", "capability.match"),
        ("other_set", "capability.scope"),
        ("extra_param", "parameter.constraint"),
        ("native", "parameter.sdk"),
        ("bad_schema", "schema.unusable"),
    ],
)
def test_command_validation(which, expected):
    spec, plan, caps, state = setup_carrier()
    cap, a = caps[0], plan["actions"][0]
    if which == "wrong_command":
        a["resources"] = ["arm"]
    elif which == "other_set":
        caps.append(dict(cap, device_set="sim-2"))
    elif which == "extra_param":
        a["parameters"] = {"x": 1}
    elif which == "native":
        cap["parameters_schema"]["properties"]["speed"] = {"type": "number", "x-sila-data-type": {"name": "Real"}}
        a["parameters"] = {"speed": 3}  # JSON number accepted; SDK Real needs a Python float.
    else:
        cap["parameters_schema"]["properties"]["x"] = {"type": 123}
    assert expected in rules(validate(spec, plan, caps, state))


def test_sdk_parameter_schema_remote_reference_stays_offline():
    spec, plan, caps, state = setup_carrier()
    caps[0]["parameters_schema"]["$ref"] = "urn:missing:external"
    result = validate(spec, plan, caps, state)
    assert result.status == "blocked" and "schema.unusable" in rules(result)


def test_typed_branch_and_exhaustive_result_coverage():
    spec, plan, caps, state = setup_carrier()
    form = {
        "prompt": "Continue?",
        "fields_schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
    }
    ask = action("ask", kind="operator", form=form)
    report = plan["actions"].pop()
    report["when"] = {"action_id": "ask", "field": "ok", "equals": True}
    plan["actions"].extend([report, ask])
    assert "result.missing" in rules(validate(spec, plan, caps, state))
    other = copy.deepcopy(report)
    other.update(action_id="stop-report", when=dict(report["when"], equals=False))
    plan["actions"].append(other)
    assert validate(spec, plan, caps, state).status == "passed"
    other["when"]["equals"] = "false"
    assert "branch.value" in rules(validate(spec, plan, caps, state))
    other["when"]["field"] = "absent"
    assert "branch.field" in rules(validate(spec, plan, caps, state))
    other["when"] = dict(report["when"], equals=False)
    other["depends_on"] = ["report"]
    assert "branch.dependency" in rules(validate(spec, plan, caps, state))


def schedule_rows(plan, *times):
    return {
        "plan_version": plan["plan_version"],
        "basis": "estimated",
        "baseline": [],
        "intervals": [
            {"action_id": a["action_id"], "resources": a.get("resources", []), "start_s": s, "end_s": e}
            for a, (s, e) in zip(plan["actions"], times, strict=True)
        ],
    }


def test_schedule_conflict_and_resource_claim_tampering():
    spec, plan, caps, state = setup_carrier()
    plan["actions"][1].update(resources=["reader"], depends_on=[])
    sched = schedule_rows(plan, (0, 3), (2, 4))
    result = validate(spec, plan, caps, state, schedule=sched)
    assert rules(result) == {"schedule.conflict"}
    issue = next(i for i in result.issues if i.rule_id == "schedule.conflict")
    assert issue.action_id == "report" and issue.actual[0]["action_id"] == "close-carrier"
    sched["intervals"][1]["resources"] = []
    assert rules(validate(spec, plan, caps, state, schedule=sched)) == {"schedule.claims", "schedule.conflict"}
    sched = schedule_rows(plan, (0, 2), (2, 4))
    assert validate(spec, plan, caps, state, schedule=sched).status == "passed"


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (2.1, 3.1, set()),
        (2.2, 3.2, set()),
        (2.21, 3.21, {"schedule.window"}),
        (2.1, 3.09, {"schedule.duration"}),
        (1, 2, {"schedule.dependency", "schedule.window"}),
    ],
)
def test_time_window_and_minimum_duration(start, end, expected):
    spec, plan, caps, state = setup_carrier()
    plan["actions"][1].update(
        kind="wait",
        parameters={"duration_s": 1},
        window={"anchor_action_id": "close-carrier", "anchor_edge": "end", "earliest_s": 0.1, "latest_s": 0.2},
    )
    result = validate(spec, plan, caps, state, schedule=schedule_rows(plan, (0, 2), (start, end)))
    assert rules(result) == expected


def spec_for(text, quantity=None):
    req = {"requirement_id": "r", "source": {"quote": text, "start": 0, "end": len(text)}}
    if quantity:
        req["quantity"] = quantity
    return {"experiment_id": "fixture-carrier", "protocol_text": text, "requirements": [req], "output_keys": []}


def test_quantity_conversion_and_mismatch():
    _, plan, _, state = setup_carrier()
    spec = spec_for("Wait one minute.", {"value": 1, "unit": "min"})
    plan["actions"] = [action("wait", kind="wait", requirement_ids=["r"], parameters={"duration_s": 60})]
    assert validate(spec, plan, [], state).status == "passed"
    plan["actions"][0]["parameters"]["duration_s"] = 59.999
    result = validate(spec, plan, [], state)
    assert result.status == "failed" and rules(result) == {"requirement.quantity"}


def setup_spin():
    _, plan, _, state = setup_carrier()
    spec = spec_for("The two plates must not differ by more than 2 g.", {"value": 2, "unit": "g"})
    plan["actions"] = [
        action("balance", operation="balance.check", parameters={"max_difference_g": 2}, requirement_ids=["r"]),
        action(
            "spin",
            kind="device",
            operation="centrifuge_controller.start",
            depends_on=["balance"],
            resources=["hettich"],
        ),
    ]
    cap = dict(
        fixture("DeviceCapability"),
        device_type="hettich",
        operation="centrifuge_controller.start",
        source_ref="DEVICES.md#hettich-sbs-300-centrifuge",
    )
    state.update(
        plate_locations={"P": "HETTICH_POSITION_1", "CW": "HETTICH_POSITION_2"},
        resource_states={"hettich.door": "closed", "hettich.standstill": True},
    )
    return spec, plan, [cap], state


@pytest.mark.parametrize(
    ("mass", "verdict"),
    [
        (90.1, "passed"),
        (90.1001, "failed"),
        (86.1, "passed"),
        (86.0999, "failed"),
        (None, "blocked"),
        (True, "blocked"),
    ],
)
def test_loaded_mass_inclusive_bound_and_runtime_guard(mass, verdict):
    spec, plan, caps, state = setup_spin()
    state["resource_states"]["plate_masses_g"] = {"P": mass, "CW": 88.1}
    result = validate(spec, plan, caps, state)
    assert result.status == verdict
    actual = guard_action(
        ExperimentSpec.model_validate_json(json.dumps(spec)),
        WorkflowPlan.model_validate_json(json.dumps(plan)),
        "spin",
        LabState.model_validate_json(json.dumps(state)),
    )
    assert {i.rule_id for i in actual} == rules(result)
    if verdict == "failed":
        assert actual[0].action_id == "spin"
        assert "#protocol_text" in actual[0].source_ref and actual[0].actual["evidence"] == "fixture-event-1"


def test_balance_requires_two_known_opposite_positions():
    args = setup_spin()
    args[-1]["plate_locations"]["CW"] = None
    assert "location.required" in rules(validate(*args))
    args[-1]["plate_locations"]["CW"] = "HETTICH_POSITION_1"
    assert "location.duplicate" in rules(validate(*args))


def test_moved_plate_uses_completed_dependencies_and_interlocks():
    _, plan, caps, state = setup_carrier()
    spec = spec_for("Move the plate to the carrier.")
    move = action(
        "load",
        kind="operator",
        form={"prompt": "Load P.", "fields_schema": {"type": "object"}},
        expected_effects={"plate_move": {"plate": "P", "from": "IN_1", "to": "READER"}},
        requirement_ids=["r"],
        depends_on=["open"],
    )
    plan["actions"] = [move, action("open", kind="device", operation="carrier_controller.extend", resources=["reader"])]
    caps = [dict(caps[0], operation="carrier_controller.extend")]
    state["resource_states"]["reader.carrier"] = "retracted"
    original = copy.deepcopy(state)
    assert validate(spec, plan, caps, state).status == "passed"
    assert state == original
    move["depends_on"] = []
    assert "state.interlock" in rules(validate(spec, plan, caps, state))
    move["depends_on"] = ["open"]
    state["plate_locations"]["Q"] = "READER"
    assert "location.destination" in rules(validate(spec, plan, caps, state))


def test_measured_balance_cannot_be_bypassed_by_prebalanced_attestation():
    args = setup_spin()
    args[1]["actions"][1]["depends_on"] = []
    args[3]["resource_states"]["balanced_pairs"] = [["P", "CW"]]
    result = validate(*args)
    assert result.status == "blocked" and "balance.dependency" in rules(result)


@pytest.mark.parametrize(
    ("now", "anchors", "severity"),
    [
        (4, {"close-carrier": {"end": 2}}, None),
        (5, {"close-carrier": {"end": 2}}, None),
        (5.0001, {"close-carrier": {"end": 2}}, "error"),
        (4, {}, "unknown"),
    ],
)
def test_runtime_window_requires_observed_anchor(now, anchors, severity):
    spec, plan, _, state = setup_carrier()
    plan["actions"][1]["window"] = {
        "anchor_action_id": "close-carrier",
        "anchor_edge": "end",
        "earliest_s": 2,
        "latest_s": 3,
    }
    issues = guard_action(
        ExperimentSpec.model_validate_json(json.dumps(spec)),
        WorkflowPlan.model_validate_json(json.dumps(plan)),
        "report",
        LabState.model_validate_json(json.dumps(state)),
        now_s=now,
        observed_times=anchors,
    )
    assert [i.severity for i in issues] == ([severity] if severity else [])


@pytest.mark.parametrize("required", [5, None])
def test_unusable_form_diagnostics_do_not_crash(required):
    args = setup_carrier()
    plan = args[1]
    form = {
        "prompt": "Continue?",
        "fields_schema": {"type": "object", "required": required, "properties": {"ok": {"type": "boolean"}}},
    }
    plan["actions"].append(action("ask", kind="operator", form=form))
    plan["actions"][1]["when"] = {"action_id": "ask", "field": "ok", "equals": True}
    result = validate(*args)
    assert result.status == "blocked" and "schema.unusable" in rules(result)


def test_runtime_guard_does_not_inherit_planned_move():
    spec, plan, _, state = setup_carrier()
    plan["actions"] = [
        action(
            "move",
            kind="operator",
            form={"prompt": "Unload.", "fields_schema": {"type": "object"}},
            expected_effects={"plate_move": {"plate": "P", "from": "READER", "to": "OUT_1"}},
        )
    ]
    issues = guard_action(
        ExperimentSpec.model_validate_json(json.dumps(spec)),
        WorkflowPlan.model_validate_json(json.dumps(plan)),
        "move",
        LabState.model_validate_json(json.dumps(state)),
    )
    assert issues[0].rule_id == "location.source" and issues[0].actual == "IN_1"


def test_full_plate_requirement_is_checked_against_command_wells():
    spec = spec_for("Read the absorbance of all 96 wells at 492 nm.")
    _, plan, _, state = setup_carrier()
    op = "measurement_controller.read_absorbance"
    cap = dict(fixture("DeviceCapability"), operation=op)
    params = {
        "wavelength": 492,
        "reference_wavelength": 0,
        "bandwidth": 10,
        "flashes": 10,
        "settle_time": 0,
        "plate_layout": "96",
        "wells": ["A1"],
    }
    cap["parameters_schema"]["properties"] = {name: {} for name in params}
    plan["actions"] = [
        action("measure", kind="device", operation=op, parameters=params, resources=["reader"], requirement_ids=["r"])
    ]
    state.update(plate_locations={"P": "READER"}, resource_states={"reader.carrier": "retracted"})
    result = validate(spec, plan, [cap], state)
    assert rules(result) == {"requirement.wells"}
    assert next(i for i in result.issues if i.rule_id == "requirement.wells").action_id == "measure"
    params["wells"] = [f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13)]
    assert validate(spec, plan, [cap], state).status == "passed"


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ("drop", "schedule.missing"),
        ("double", "schedule.action"),
        ("unknown", "schedule.action"),
        ("version", "schedule.version"),
    ],
)
def test_candidate_must_cover_the_current_version(change, rule):
    args = setup_carrier()
    sched = schedule_rows(args[1], (0, 1), (1, 2))
    if change == "drop":
        sched["intervals"].pop()
    elif change == "double":
        sched["intervals"].append(sched["intervals"][0])
    elif change == "unknown":
        sched["intervals"][0]["action_id"] = "alien"
    else:
        sched["plan_version"] = "older"
    assert rule in rules(validate(*args, schedule=sched))


def test_scheduled_predecessor_cannot_invalidate_reader_interlock_silently():
    spec, plan, caps, state = setup_carrier()
    spec = spec_for("Read the test plate.")
    state.update(resource_states={"reader.carrier": "retracted"}, plate_locations={"P": "READER"})
    params = {
        "wavelength": 492,
        "reference_wavelength": 0,
        "bandwidth": 10,
        "flashes": 10,
        "settle_time": 0,
        "plate_layout": "96",
        "wells": ["A1"],
    }
    read = "measurement_controller.read_absorbance"
    caps = [
        dict(caps[0], operation="carrier_controller.extend"),
        dict(caps[0], operation=read, parameters_schema={"type": "object", "properties": {k: {} for k in params}}),
    ]
    plan["actions"] = [
        action("open", kind="device", operation="carrier_controller.extend", resources=["reader"]),
        action(
            "collect", kind="device", operation=read, parameters=params, resources=["reader"], requirement_ids=["r"]
        ),
    ]
    result = validate(spec, plan, caps, state, schedule=schedule_rows(plan, (0, 1), (1, 2)))
    assert result.status == "failed"
    finding = next(i for i in result.issues if i.rule_id == "state.interlock")
    assert finding.action_id == "collect" and "#before/collect" in finding.source_ref
    assert validate(spec, plan, caps, state, schedule=schedule_rows(plan, (1, 2), (0, 1))).status == "passed"


def test_spin_interval_cannot_shorten_observed_configuration():
    spec, plan, caps, state = setup_spin()
    state["resource_states"].update(plate_masses_g={"P": 92, "CW": 90}, **{"hettich.config": {"runtime": 120}})
    sched = schedule_rows(plan, (0, 0), (0, 119.99))
    assert "schedule.duration" in rules(validate(spec, plan, caps, state, schedule=sched))
    del state["resource_states"]["hettich.config"]
    assert "schedule.spin_duration" in rules(validate(spec, plan, caps, state, schedule=sched))
