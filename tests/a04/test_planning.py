import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from nightshift.contracts import (
    DeviceCapability,
    ExperimentSpec,
    Quantity,
    Requirement,
    Span,
    ValidationIssue,
    WorkflowPlan,
)
from nightshift.planning import PlanningError, build_plan, plan_from_actions

WIRE = Path(__file__).resolve().parents[2] / "contracts/v1"


def fixture(cls):
    return cls.model_validate_json((WIRE / "fixtures" / f"{cls.__name__}.json").read_bytes())


def spec_for(*lines, quantities=(), keys=()):
    text = "\n".join(lines)
    reqs = []
    pos = 0
    for i, line in enumerate(lines, start=1):
        reqs.append(Requirement(requirement_id=f"r{i}", source=Span(start=pos, end=pos + len(line), quote=line)))
        pos += len(line) + 1
    for i, (quote, value, unit) in enumerate(quantities):
        pos = text.index(quote)
        reqs.append(
            Requirement(
                requirement_id=f"q{i}",
                source=Span(start=pos, end=pos + len(quote), quote=quote),
                quantity=Quantity(value=value, unit=unit),
            )
        )
    return ExperimentSpec(experiment_id="practice", protocol_text=text, requirements=tuple(reqs), output_keys=keys)


def cap(device, op, **props):
    return DeviceCapability(
        device_set="sim-2",
        device_type=device,
        operation=op,
        source_ref="local-fixture",
        parameters_schema={
            "type": "object",
            "properties": props,
            "required": list(props),
            "additionalProperties": False,
        },
        declared_errors=(),
    )


RETRACT = cap("reader", "carrier_controller.retract")
EXTEND = cap("reader", "carrier_controller.extend")
READ = cap(
    "reader",
    "measurement_controller.read_absorbance",
    wells={"type": "array", "uniqueItems": True},
    wavelength={"type": "integer", "const": 492, "unit": "nm"},
)
SHAKE = cap(
    "bioshake",
    "shaker_controller.start_for_time",
    duration={"type": "integer", "unit": "s", "minimum": 1},
    speed={"type": "integer", "unit": "rpm", "minimum": 100, "maximum": 2500},
    acceleration={"type": "integer", "unit": "s", "minimum": 1, "maximum": 10},
)
CLAMPS = (cap("bioshake", "clamp_controller.secure"), cap("bioshake", "clamp_controller.release"))


def issue(rule, action_id, expected=None, actual=None, severity="error"):
    return ValidationIssue(
        rule_id=rule,
        action_id=action_id,
        severity=severity,
        source_ref="observation-7",
        expected=expected,
        actual=actual,
        remediation="Recheck the source and observed state.",
    )


def test_published_fixture_and_generated_plan_roundtrip():
    spec = fixture(ExperimentSpec)
    device = fixture(DeviceCapability)
    example = fixture(WorkflowPlan)
    plan = build_plan(spec, [device])
    (action,) = plan.actions
    assert (action.operation, action.requirement_ids, action.resources) == (
        example.actions[0].operation,
        example.actions[0].requirement_ids,
        example.actions[0].resources,
    )
    assert action.expected_effects["carrier"] == "retracted"
    assert action.expected_effects["output_keys"] == list(spec.output_keys)
    schema = json.loads((WIRE / "schema.json").read_bytes()) | {"$ref": "#/$defs/WorkflowPlan"}
    for document in (example, plan):
        Draft202012Validator(schema).validate(document.model_dump(mode="json"))
        assert WorkflowPlan.model_validate_json(document.model_dump_json()) == document
    assert build_plan(spec, iter([device])) == plan
    imported = plan_from_actions(spec, [device], example.actions)
    assert imported.actions[0].expected_effects["output_keys"] == list(spec.output_keys)


def test_new_source_composes_ordered_actions_and_wait_units():
    spec = spec_for(
        "Collect batch (text).",
        "Mix the plate on the shaker for 20 s at 680 rpm.",
        "Wait for 0.25 minutes.",
        "Read A2, H11 at 492 nm.",
        "Compute the mean absorbance.",
        "RESULT keys: batch, readings, mean.",
        quantities=(("20 s", 20, "s"), ("680 rpm", 680, "rpm"), ("0.25 minutes", 0.25, "min"), ("492 nm", 492, "nm")),
        keys=("batch", "readings", "mean"),
    )
    plan = build_plan(spec, [SHAKE, *CLAMPS, READ, RETRACT])
    form, secure, mix, release, wait, close, read, mean = plan.actions
    assert form.form.fields_schema["required"] == ["batch"]
    assert form.operation == "operator.input"
    assert secure.operation == "clamp_controller.secure"
    assert release.operation == "clamp_controller.release"
    assert mix.parameters == {"speed": 680, "duration": 20, "acceleration": 5}
    assert mix.expected_effects["quantity_bindings"] == {"q0": "duration", "q1": "speed"}
    assert wait.parameters["duration_s"] == 15
    assert close.expected_effects["carrier"] == "retracted"
    assert read.parameters == {"wells": ["A2", "H11"], "wavelength": 492}
    assert mean.parameters == {"read_action_id": read.action_id}
    assert all(b.depends_on == (a.action_id,) for a, b in zip(plan.actions[:-1], plan.actions[1:], strict=True))
    assert {r for action in plan.actions for r in action.requirement_ids} == {
        r.requirement_id for r in spec.requirements
    }


def test_typed_branch_and_bounded_question():
    spec = spec_for(
        "Ask the operator for ready (yes/no) until ready is true, at most 3 times in total.",
        "If ready is true, extend the empty reader carrier.",
        "If ready is false, wait for 2 s.",
        keys=("ready",),
    )
    question, yes, no = build_plan(spec, [EXTEND]).actions
    assert question.repeat_until.action_id == question.action_id
    assert question.repeat_until.field == "ready" and question.repeat_until.equals is True
    assert question.max_iterations == 3
    assert yes.depends_on == no.depends_on == (question.action_id,)
    assert yes.when.equals is True and no.when.equals is False


def test_catalog_command_resolves_only_the_named_resource_and_keeps_string_values():
    protocol = 'Run module_b.control.select with {"mode": "two  spaces, Δ"}.'
    spec = spec_for(protocol)
    props = {"mode": {"const": "two  spaces, Δ"}}
    catalogs = [cap("module_a", "control.select", **props), cap("module_b", "control.select", **props)]
    (a,) = build_plan(spec, catalogs).actions
    assert a.resources == ("module_b",) and a.parameters == {"mode": "two  spaces, Δ"}
    with pytest.raises(PlanningError, match="capability"):
        build_plan(spec, catalogs[:1])


def test_structured_proposal_preserves_parallel_roots_and_anchored_window():
    spec = spec_for("Perform both independent checks, then record the operator's answer.")
    actions = [
        {
            "action_id": "left",
            "kind": "device",
            "operation": RETRACT.operation,
            "requirement_ids": ["r1"],
            "resources": ["reader"],
        },
        {
            "action_id": "right",
            "kind": "wait",
            "operation": "wait",
            "parameters": {"duration_s": 1},
            "requirement_ids": ["r1"],
        },
        {
            "action_id": "join",
            "kind": "operator",
            "operation": "operator.input",
            "requirement_ids": ["r1"],
            "depends_on": ["left", "right"],
            "window": {"anchor_action_id": "left", "anchor_edge": "end", "earliest_s": 5, "latest_s": 12},
            "form": {
                "prompt": "Record the sample label.",
                "fields_schema": {"type": "object", "properties": {"label": {"type": "string"}}, "required": ["label"]},
            },
        },
    ]
    plan = plan_from_actions(spec, [RETRACT], actions)
    assert [a.depends_on for a in plan.actions] == [(), (), ("left", "right")]
    assert plan.actions[-1].window.latest_s == 12
    actions[-1]["form"]["fields_schema"]["required"].clear()
    assert plan.actions[-1].form.fields_schema["required"] == ["label"]


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "shell"},
        {"depends_on": ["missing"]},
        {"depends_on": ["node"]},
        {"when": {"action_id": "node", "field": "x", "equals": True}},
        {"window": {"anchor_action_id": "node", "anchor_edge": "end", "earliest_s": 0, "latest_s": 2}},
        {"max_iterations": 0},
        {"max_iterations": None},
        {"max_iterations": 4},
        {"kind": "operator"},
        {"requirement_ids": ["foreign"]},
        {"requirement_ids": []},
        {"parameters": {"duration_s": -1}},
        {"parameters": {"duration_s": True}},
    ],
)
def test_malformed_cyclic_or_unbounded_graphs_raise_wire_issue(changes):
    node = {
        "action_id": "node",
        "kind": "wait",
        "operation": "wait",
        "parameters": {"duration_s": 2},
        "requirement_ids": ["r1"],
    }
    with pytest.raises(PlanningError) as failed:
        plan_from_actions(spec_for("Wait."), [], [node | changes])
    assert failed.value.envelope.issues[0].source_ref


def test_cycle_through_window_and_branch_is_rejected():
    node = {"kind": "wait", "operation": "wait", "parameters": {"duration_s": 2}, "requirement_ids": ["r1"]}
    a = node | {
        "action_id": "a",
        "window": {"anchor_action_id": "b", "anchor_edge": "end", "earliest_s": 0, "latest_s": 2},
    }
    b = node | {"action_id": "b", "when": {"action_id": "a", "field": "x", "equals": True}}
    with pytest.raises(PlanningError) as failed:
        plan_from_actions(spec_for("Two waits."), [], [a, b])
    assert "cyclic" in failed.value.envelope.issues[0].actual


@pytest.mark.parametrize(
    "clause",
    [
        "Do not retract the carrier.",
        "Retract the carrier unless it is occupied.",
        "Ask the operator for ready (boolean) until ready is true.",
        "Wait for 5 minutes or until the light changes.",
        "Read all 96 wells at 405 nm.",
        "Read A1, A1 at 492 nm.",
        "If cold is true, retract the carrier.",
        "Change the lamp.",
    ],
)
def test_unknown_semantics_and_bad_parameters_fail_closed(clause):
    with pytest.raises(PlanningError):
        build_plan(spec_for(clause), [READ, RETRACT])


def test_missing_outputs_quantities_and_ambiguity():
    spec = spec_for("Wait for 1 s.", keys=("invented",))
    with pytest.raises(PlanningError) as failed:
        build_plan(spec, [])
    assert failed.value.envelope.issues[0].actual["output_keys"] == ["invented"]
    spec = spec_for("Wait for 1 s.", quantities=(("1 s", 2, "s"),))
    with pytest.raises(PlanningError, match="outstanding"):
        build_plan(spec, [])
    with pytest.raises(PlanningError, match="intake"):
        build_plan(spec.model_copy(update={"ambiguities": ("Who chooses the duration?",)}), [])


def test_duplicate_or_mixed_scope_catalog_rejected():
    for catalog in ([RETRACT, RETRACT], [RETRACT, EXTEND.model_copy(update={"device_set": "sim-3"})]):
        with pytest.raises(PlanningError, match="catalog"):
            build_plan(spec_for("Retract the carrier."), catalog)


def test_invalid_condition_value_and_field():
    for condition in ("ready is purple", "other is true"):
        spec = spec_for("Collect ready (boolean).", f"If {condition}, retract the carrier.")
        with pytest.raises(PlanningError):
            build_plan(spec, [RETRACT])


def test_source_bound_repair_preserves_constraints_and_unaffected_actions():
    spec = spec_for(
        "Collect batch (text).", "Wait for 2 minutes.", quantities=(("2 minutes", 2, "min"),), keys=("batch",)
    )
    initial = build_plan(spec, [])
    form, wait = initial.actions
    # An imported candidate from storage has a valid wire shape but a bad time conversion.
    parent = initial.model_copy(
        update={
            "plan_version": "external-v7",
            "actions": (form, wait.model_copy(update={"parameters": {"duration_s": 2}})),
        }
    )
    before = parent.model_dump_json(), spec.model_dump_json()
    feedback = issue("requirement.quantity", wait.action_id, expected=999, actual=2)
    child = build_plan(spec, [], previous=parent, issues=(feedback,))
    assert before == (parent.model_dump_json(), spec.model_dump_json())
    assert child.actions == initial.actions
    assert child.parent_version == "external-v7" and child.plan_version != initial.plan_version
    assert child.changed_action_ids == (wait.action_id,)
    assert child.evidence_ids == ("observation-7",) and feedback.rule_id in child.reason
    assert child.actions[1].parameters["duration_s"] == 120
    with pytest.raises(PlanningError):
        build_plan(spec, [], previous=child, issues=(feedback,))


def test_observed_interlock_repair_changes_only_the_reader_path():
    spec = spec_for(
        'Run reader.measurement_controller.read_absorbance with {"wells":["A3"],"wavelength":492}.',
        "Collect batch (text).",
        keys=("batch",),
    )
    parent = build_plan(spec, [READ, RETRACT])
    read, form = parent.actions
    feedback = issue(
        "state.interlock", read.action_id, {"reader.carrier": ["retracted"]}, {"reader.carrier": "extended"}
    )
    child = build_plan(spec, [READ, RETRACT], previous=parent, issues=[feedback])
    guard, revised_read, revised_form = child.actions
    assert guard.operation == RETRACT.operation and guard.resources == ("reader",)
    assert revised_read.depends_on == (guard.action_id,)
    assert revised_read.parameters == read.parameters and revised_form == form
    assert child.changed_action_ids == (guard.action_id, read.action_id)
    assert read.depends_on == () and child.parent_version == parent.plan_version
    with pytest.raises(PlanningError):
        build_plan(spec, [READ], previous=parent, issues=[feedback])
    with pytest.raises(PlanningError):
        build_plan(
            spec,
            [READ, RETRACT],
            previous=parent,
            issues=[feedback.model_copy(update={"severity": "unknown", "actual": {"reader.carrier": None}})],
        )
    with pytest.raises(PlanningError):
        build_plan(spec, [READ, RETRACT], previous=child, issues=[feedback])


def test_revision_blocks_changed_spec_and_keeps_unknown_state_unresolved():
    spec = fixture(ExperimentSpec)
    parent = build_plan(spec, [fixture(DeviceCapability)])
    with pytest.raises(PlanningError, match="immutable"):
        build_plan(spec.model_copy(update={"output_keys": ()}), [], previous=parent)
    problem = fixture(ValidationIssue)
    with pytest.raises(PlanningError) as failed:
        build_plan(spec, [fixture(DeviceCapability)], previous=fixture(WorkflowPlan), issues=[problem])
    assert failed.value.envelope.issues[0].source_ref == problem.source_ref


def test_accounted_free_text_proposal_is_validated_by_same_facade():
    from types import SimpleNamespace
    from nightshift.planning import event_planner

    spec = spec_for("Please close the empty carrier once I confirm the lot number.", keys=("lot",))
    actions = [
        {
            "action_id": "lot",
            "kind": "operator",
            "operation": "operator.input",
            "requirement_ids": ["r1"],
            "resources": ["operator"],
            "form": {
                "prompt": "Enter the lot number of the plate.",
                "fields_schema": {"type": "object", "properties": {"lot": {"type": "string"}}, "required": ["lot"]},
            },
            "expected_effects": {"output_keys": ["lot"]},
        },
        {
            "action_id": "close",
            "kind": "device",
            "operation": RETRACT.operation,
            "resources": ["reader"],
            "requirement_ids": ["r1"],
            "depends_on": ["lot"],
        },
    ]
    reply = SimpleNamespace(status="completed", output_text=json.dumps({"actions": actions}))
    requests, receipts = [], []

    def respond(**kwargs):
        requests.append(json.loads(kwargs["input"]))
        return reply

    plan = event_planner(create_response=respond, model="local-fixture", record_usage=receipts.append)
    result = plan(spec, [RETRACT])
    assert [a.action_id for a in result.actions] == ["lot", "close"]
    assert requests[0]["spec"] == spec.model_dump(mode="json")
    assert requests[0]["capabilities"] == [RETRACT.model_dump(mode="json")]
    assert receipts == [reply]
    for response in ('{"actions": []}', '{"questions":["Confirm the lot field name?"]}', "broken"):
        reply.output_text = response
        with pytest.raises(PlanningError):
            plan(spec, [RETRACT])
    assert len(receipts) == len(requests) == 4


def test_free_text_planner_does_not_send_unresolved_intake_to_model():
    from nightshift.planning import event_planner

    spec = fixture(ExperimentSpec).model_copy(update={"ambiguities": ("Which device?",)})
    planner = event_planner(create_response=pytest.fail, model="local-fixture", record_usage=pytest.fail)
    with pytest.raises(PlanningError, match="intake"):
        planner(spec, [RETRACT])


def test_manual_move_claims_stations_and_projects_only_confirmed_transfer():
    spec = spec_for("Ask the operator to move plate Q7 from BIOSHAKE to READER.")
    release, extend, move = build_plan(spec, [*CLAMPS, EXTEND]).actions
    assert (release.operation, extend.operation) == ("clamp_controller.release", "carrier_controller.extend")
    assert move.operation == "operator.confirm" and move.depends_on == (extend.action_id,)
    assert set(move.resources) == {"operator", "bioshake", "reader"}
    assert move.expected_effects["plate_move"] == {"plate": "Q7", "from": "BIOSHAKE", "to": "READER"}
    assert "Q7 from BIOSHAKE to READER" in move.form.prompt


def test_generated_version_verifies_parent_content_and_normalizes_wire_defaults():
    spec = spec_for("Wait for 2 s.")
    raw = {
        "action_id": "w",
        "kind": "wait",
        "operation": "wait",
        "parameters": {"duration_s": 2},
        "requirement_ids": ["r1"],
    }
    first = plan_from_actions(spec, [], [raw])
    assert plan_from_actions(spec, [], first.actions) == first
    first.actions[0].parameters["duration_s"] = 20
    with pytest.raises(PlanningError, match="immutable"):
        build_plan(spec, [], previous=first, issues=[issue("timing.duration", "w")])


def test_draft_with_nonfinite_json_and_malformed_output_schema_is_rejected():
    spec = spec_for("Wait.")
    draft = {
        "action_id": "w",
        "kind": "wait",
        "operation": "wait",
        "parameters": {"duration_s": 0},
        "requirement_ids": ["r1"],
    }
    for change in (
        {"parameters": {"duration_s": float("inf")}},
        {"expected_effects": {"outputs_schema": {"type": "object", "required": True}}},
    ):
        with pytest.raises(PlanningError):
            plan_from_actions(spec, [], [draft | change])


def test_repair_keeps_original_window_guard_loop_and_operator_form():
    from nightshift.contracts import Window

    spec = spec_for(
        "Collect ready (boolean) until ready is true, at most 3 times.",
        "If ready is true, wait for 2 minutes.",
        quantities=(("2 minutes", 2, "min"),),
        keys=("ready",),
    )
    initial = build_plan(spec, [])
    question, wait = initial.actions
    window = Window(anchor_action_id=question.action_id, anchor_edge="end", earliest_s=3, latest_s=9)
    bad_wait = wait.model_copy(update={"parameters": {"duration_s": 2}, "window": window})
    parent = initial.model_copy(update={"plan_version": "v1", "actions": (question, bad_wait)})
    fixed = build_plan(spec, [], previous=parent, issues=(issue("requirement.quantity", wait.action_id),))
    assert fixed.actions[0] == question
    assert fixed.actions[1] == wait.model_copy(update={"window": window})


def test_real_window_constraints_bind_to_the_wire_window_without_device_arguments():
    spec = spec_for(
        "Collect lot (text).",
        "Retract the empty reader carrier between 30 s and 1.5 min after the form.",
        quantities=(("30 s", 30, "s"), ("1.5 min", 1.5, "min")),
        keys=("lot",),
    )
    form = build_plan(spec_for("Collect lot (text).", keys=("lot",)), []).actions[0]
    window = {"anchor_action_id": form.action_id, "anchor_edge": "end", "earliest_s": 30, "latest_s": 90}
    node = {
        "action_id": "close",
        "kind": "device",
        "operation": RETRACT.operation,
        "resources": ["reader"],
        "requirement_ids": ["r2", "q0", "q1"],
        "window": window,
    }
    graph = plan_from_actions(spec, [RETRACT], [form, node])
    assert graph.actions[1].window.latest_s == 90
    with pytest.raises(PlanningError, match="outstanding"):
        plan_from_actions(spec, [RETRACT], [form, node | {"window": window | {"latest_s": 120}}])


def test_shake_duration_equal_to_acceleration_binds_to_scientific_duration():
    spec = spec_for(
        "Mix the plate on the shaker for 5 s at 680 rpm.", quantities=(("5 s", 5, "s"), ("680 rpm", 680, "rpm"))
    )
    _, run, _ = build_plan(spec, [SHAKE, *CLAMPS]).actions
    assert run.expected_effects["quantity_bindings"] == {"q0": "duration", "q1": "speed"}


def test_result_reference_cannot_hide_a_missing_or_cyclic_graph_edge():
    spec = spec_for("Return the recorded lot.", keys=("lot",))
    producer = build_plan(spec_for("Collect lot (text).", keys=("lot",)), []).actions[0]
    consumer = {
        "action_id": "result",
        "kind": "compute",
        "operation": "result.project",
        "requirement_ids": ["r1"],
        "parameters": {"fields": {"lot": {"action_id": producer.action_id, "field": "lot"}}},
    }
    with pytest.raises(PlanningError, match="producer"):
        plan_from_actions(spec, [], [producer, consumer])
    consumer["depends_on"] = [producer.action_id]
    with pytest.raises(PlanningError, match="malformed"):
        plan_from_actions(spec, [], [producer.model_copy(update={"depends_on": ("result",)}), consumer])
    assert plan_from_actions(spec, [], [producer, consumer]).actions[-1].depends_on == (producer.action_id,)
