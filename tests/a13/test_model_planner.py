"""Provider-schema and lowering regressions using the two reported requests and injected Responses."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator

from nightshift.capabilities import catalog
from nightshift.contracts import Requirement, Span
from nightshift.intake import extract_spec
from nightshift.model_api import compose_protocol
from nightshift.planning import PlanningError, event_planner

ROOT = Path(__file__).resolve().parents[2]
SINGLE = (ROOT / "nightshift/model_api/examples/single-well-reader.txt").read_text()
MEAN = (ROOT / "tests/a02/practice/reader-mean.txt").read_text()
READ = "reader.measurement_controller.read_absorbance"


def node(key, command, sources, *, after=(), emit=(), details=None):
    return {
        "id": key,
        "command": command,
        "sources": sources,
        "after": list(after),
        "emit": list(emit),
        "details_json": None if details is None else json.dumps(details),
    }


def response(data):
    return SimpleNamespace(
        status="completed",
        output_text=json.dumps(data),
        id="local",
        model="fixture",
        usage=SimpleNamespace(input_tokens=20, output_tokens=10),
    )


def request(text, nodes, questions=()):
    receipts = []

    def provider(**kwargs):
        fmt = kwargs["text"]["format"]
        assert fmt["strict"] is True and fmt["type"] == "json_schema"
        proposal = {"nodes": nodes, "questions": list(questions)}
        Draft202012Validator(fmt["schema"]).validate(proposal)
        return response(proposal)

    return event_planner(model="fixture", create_response=provider, record_usage=receipts.append)(
        extract_spec("fixture", text), catalog("sim-2")
    )


def run_composition(text, selected, evidence):
    calls = []

    def provider(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return response({"evidence": evidence, "questions": []})
        payload = json.loads(kwargs["input"])
        commands = kwargs["text"]["format"]["schema"]["properties"]["nodes"]["items"]["properties"]["command"]["enum"]
        scoped = [(c["device_type"], c["operation"]) for c in payload["capabilities"]]
        assert READ in commands and all(c["device_set"] == "sim-2" for c in payload["capabilities"])
        assert all(f"{dev}.{op}" in commands for dev, op in scoped)
        assert not {"read_absorbance", "reader.read", "shell.exec"}.intersection(commands)
        proposal = {"nodes": selected, "questions": []}
        Draft202012Validator(kwargs["text"]["format"]["schema"]).validate(proposal)
        return response(proposal)

    receipt = compose_protocol("practice", text, device_set="sim-2", model="fixture", create_response=provider)
    assert len(calls) == len(receipt.requests) == 2
    assert receipt.status == "candidate", receipt.error
    return receipt.plan, json.loads(calls[-1]["input"])


def test_single_well_source_call_lowers_through_actual_intake_and_scoped_catalog(monkeypatch):
    monkeypatch.setenv("DEVICE_SET", "sim-2")
    plan, wire = run_composition(
        SINGLE,
        [node("optic", READ, ["r1", "r2", "r3", "r4", "r5", "r6"], emit=["readings", "wavelength_nm"])],
        [{"clause_id": "r2", "role": "instruction", "quote": "well D6 at 492 nm once"}],
    )
    (read,) = plan.actions
    assert read.kind == "device" and read.resources == ("reader",) and read.depends_on == ()
    assert read.operation == "measurement_controller.read_absorbance"
    assert read.parameters == {
        "wells": ["D6"],
        "wavelength": 492,
        "reference_wavelength": 0,
        "flashes": 10,
        "settle_time": 0,
        "bandwidth": 10,
        "plate_layout": "96",
    }
    assert read.parameters == wire["source_calls"]["r2"]["parameters"]
    assert set(read.requirement_ids) == {s["requirement_id"] for s in wire["spec"]["requirements"]}
    assert read.expected_effects["quantity_bindings"] == {
        "r2.q1": "wavelength",
        "r3.q1": "bandwidth",
        "r3.q2": "settle_time",
    }
    assert read.expected_effects["output_keys"] == ["readings", "wavelength_nm"]


def mean_nodes():
    return [
        node("sample", READ, ["r1", "r3"], emit=["readings"]),
        node("average", "plate_mean", ["r2", "r3"], after=["sample"], emit=["mean"]),
    ]


def test_reader_mean_lowers_to_direct_observed_input_and_works_for_new_wells(monkeypatch):
    monkeypatch.setenv("DEVICE_SET", "sim-2")
    for text, expected in ((MEAN, ["A2", "H11"]), (MEAN.replace('"A2","H11"', '"B3","G9"'), ["B3", "G9"])):
        plan, _ = run_composition(text, mean_nodes(), [{"clause_id": "r2", "role": "instruction", "quote": "mean"}])
        read, mean = plan.actions
        assert read.depends_on == () and read.parameters["wells"] == expected
        assert mean.parameters == {"read_action_id": read.action_id}
        assert mean.depends_on == (read.action_id,) and mean.expected_effects["output_keys"] == ["mean"]


@pytest.mark.parametrize(
    ("which", "code"),
    [
        ("forward", "planning.graph"),
        ("self", "planning.graph"),
        ("duplicate_id", "planning.graph"),
        ("blank_id", "planning.graph"),
        ("missing_edge", "planning.reference"),
        ("spoofed_mean", "planning.outputs"),
        ("changed_well", "planning.quantity"),
        ("missing_source", "planning.reference"),
        ("substitute", "planning.instruction"),
        ("mixed", "planning.proposal"),
        ("no_plan", "planning.proposal"),
        ("unknown_details", "planning.proposal"),
    ],
)
def test_bad_proposals_remain_reviewable(which, code):
    nodes = mean_nodes()
    read, mean = nodes
    questions = []
    if which == "forward":
        read["after"] = ["average"]
    elif which == "self":
        read["after"] = ["sample"]
    elif which == "blank_id":
        mean["id"] = " "
    elif which == "duplicate_id":
        mean["id"] = read["id"]
    elif which == "missing_edge":
        mean["after"] = []
    elif which == "spoofed_mean":
        read["emit"].append("mean")
    elif which == "changed_well":
        read["details_json"] = json.dumps({"parameters": {"wells": ["C2"]}})
    elif which == "missing_source":
        mean["sources"] = []
    elif which == "substitute":
        mean["command"] = "reader.carrier_controller.extend"
        mean["emit"] = []
    elif which == "mixed":
        questions.append("Which well?")
    elif which == "no_plan":
        nodes = []
    else:
        mean["details_json"] = '{"python":"arbitrary"}'
    with pytest.raises(PlanningError) as err:
        request(MEAN, nodes, questions)
    assert err.value.envelope.code == code


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("command", "other_set.reader.read_absorbance"),
        ("sources", ["foreign"]),
        ("emit", ["guessed"]),
    ],
)
def test_locally_enforces_schema_even_if_injected_transport_ignores_it(field, value):
    nodes = mean_nodes()
    nodes[0][field] = value
    record = Mock()
    plan = event_planner(
        model="test",
        create_response=Mock(return_value=response({"nodes": nodes, "questions": []})),
        record_usage=record,
    )
    with pytest.raises(PlanningError) as err:
        plan(extract_spec("fixture", MEAN), catalog("sim-1"))
    assert err.value.envelope.code == "planning.schema"
    record.assert_called_once()


def test_explicit_questions_survive_with_receipt():
    with pytest.raises(PlanningError) as err:
        request(MEAN, [], ["Which measurement feeds the reduction?"])
    assert err.value.envelope.issues[0].actual == ["Which measurement feeds the reduction?"]


def test_current_grounded_graph_runs_through_repair_and_local_verification(tmp_path, monkeypatch):
    from nightshift.runner import run_protocol

    monkeypatch.setenv("DEVICE_SET", "sim-1")
    calls = []

    def fixture(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            assert "clauses" in json.loads(kwargs["input"])
            return response({"questions": [], "evidence": []})
        return response({"nodes": sparse_mean_nodes(), "questions": []})

    outcome = run_protocol(
        protocol_path=ROOT / "tests/a02/practice/reader-mean.txt",
        state_path=ROOT / "tests/a02/practice/reader-state.json",
        output_dir=tmp_path / "practice",
        archive_root=tmp_path / "archive",
        device_set="sim-1",
        experiment_id="model-graph",
        create_response=fixture,
        model="fixture",
    )
    s = outcome.checkpoint
    assert (s.stage, s.repairs, len(calls)) == ("REPORT", 1, 2), s.error
    assert s.report.verification == "passed" and s.report.source == "local_mock"
    readings = s.report.result["readings"]
    assert set(readings) == {"A2", "H11"}
    assert s.report.result["mean"] == pytest.approx(sum(readings.values()) / len(readings))


def test_unavailable_explicit_operation_cannot_be_substituted():
    protocol = MEAN.replace(
        "reader.measurement_controller.read_absorbance", "reader.unknown_controller.read_absorbance"
    )
    with pytest.raises(PlanningError) as err:
        request(protocol, mean_nodes())
    assert err.value.envelope.code == "planning.capability"


def test_repeated_instruction_needs_its_own_node():
    graph = mean_nodes()
    graph.insert(1, graph[0] | {"id": "copy", "emit": []})
    with pytest.raises(PlanningError) as err:
        request(MEAN, graph)
    assert err.value.envelope.code == "planning.coverage"


def test_grounded_command_and_result_declaration_do_not_authorize_an_extra_device_operation():
    graph = mean_nodes()
    graph.insert(0, node("reset", "stx.initialization_controller.reset", ["r1", "r3"]))
    with pytest.raises(PlanningError) as err:
        request(MEAN, graph)
    assert err.value.envelope.code == "planning.instruction"


def test_explicit_setting_conflict_cannot_be_filled_from_a_catalog_constant():
    graph = [node("read", READ, ["r1", "r2", "r3", "r4", "r5", "r6"], emit=["readings", "wavelength_nm"])]
    with pytest.raises(PlanningError) as err:
        request(SINGLE.replace("flashes=10", "flashes=5"), graph)
    assert err.value.envelope.code == "planning.quantity"


def test_legacy_transport_cannot_propose_unreviewed_compute_code():
    spec = extract_spec("fixture", MEAN)
    raw = {
        "action_id": "code",
        "kind": "compute",
        "operation": "python.exec",
        "parameters": {"source": "opaque"},
        "requirement_ids": [r.requirement_id for r in spec.requirements],
        "expected_effects": {"output_keys": list(spec.output_keys)},
    }
    planner = event_planner(
        model="fixture", create_response=lambda **kw: response({"actions": [raw]}), record_usage=Mock()
    )
    with pytest.raises(PlanningError) as err:
        planner(spec, catalog("sim-2"))
    assert err.value.envelope.code == "planning.capability"


def test_unbound_dimensional_argument_cannot_be_chosen_from_device_limits():
    text = "Mix the plate on the shaker.\nRESULT keys: readings."
    # A resolved caller may still have omitted a duration or speed in its source.
    spec = extract_spec("fixture", text).model_copy(update={"ambiguities": ()})
    n = node(
        "mix",
        "bioshake.shaker_controller.start_for_time",
        [r.requirement_id for r in spec.requirements],
        details={"parameters": {"speed": 500, "duration": 60, "acceleration": 5}},
    )
    fake = Mock(return_value=response({"nodes": [n], "questions": []}))
    with pytest.raises(PlanningError) as err:
        event_planner(model="fixture", create_response=fake, record_usage=Mock())(spec, catalog("sim-2"))
    assert err.value.envelope.code == "planning.quantity"


def test_operator_choices_lower_from_the_cited_source_and_cannot_be_widened():
    protocol = "Collect mode (choice: fast or slow).\nRESULT keys: mode."
    ask = node("ask", "operator.input", ["r1", "r2"], emit=["mode"])
    form = request(protocol, [ask]).actions[0].form.model_dump(mode="json")
    assert form["fields_schema"]["properties"]["mode"]["enum"] == ["fast", "slow"]
    form["fields_schema"]["properties"]["mode"]["enum"].append("other")
    with pytest.raises(PlanningError) as err:
        request(protocol, [ask | {"details_json": json.dumps({"form": form})}])
    assert err.value.envelope.code == "planning.form"


def test_literal_parameter_echo_must_match_exact_cited_source():
    nodes = mean_nodes()
    literal = json.loads(MEAN.split(" with ", 1)[1].split(".\n", 1)[0])
    nodes[0]["details_json"] = json.dumps(literal)
    plan = request(MEAN, nodes)
    assert plan.actions[0].parameters == literal
    nodes[0]["details_json"] = json.dumps({**literal, "wavelength": 493})
    with pytest.raises(PlanningError):
        request(MEAN, nodes)


def sparse_mean_nodes():
    read, mean = mean_nodes()
    return [read | {"sources": ["r1"]}, mean | {"sources": ["r2"]}]


def plan_for_spec(spec, nodes):
    transport = Mock(return_value=response({"nodes": nodes, "questions": []}))
    return event_planner(model="fixture", create_response=transport, record_usage=Mock())(spec, catalog("sim-2"))


def test_injected_composition_binds_field_list_and_aliases_to_both_emitters(monkeypatch):
    monkeypatch.setenv("DEVICE_SET", "sim-2")
    graph = sparse_mean_nodes()
    graph[1]["sources"] = ["r2.instruction.1", "r2.instruction.1"]
    plan, _ = run_composition(
        MEAN,
        graph,
        [
            {"clause_id": "r2", "role": "instruction", "quote": "mean absorbance"},
            {"clause_id": "r3", "role": "instruction", "quote": "readings, mean"},
        ],
    )
    read, mean = plan.actions
    assert read.requirement_ids == ("r1", "r3", "r3.instruction.2")
    assert mean.requirement_ids == ("r2", "r3", "r2.instruction.1", "r3.instruction.2")
    assert read.expected_effects["output_keys"] == ["readings"]
    assert mean.expected_effects["output_keys"] == ["mean"]
    assert mean.parameters == {"read_action_id": read.action_id}


def test_result_keys_in_markdown_bind_only_to_their_own_producers():
    spec = extract_spec("fixture", MEAN.split("RESULT")[0] + "## Result keys\n- readings\n- mean")
    read, mean = plan_for_spec(spec, sparse_mean_nodes()).actions
    assert read.requirement_ids == ("r1", "r3")
    assert mean.requirement_ids == ("r2", "r4")


@pytest.mark.parametrize("label", ["RESULT keys:", "Output fields are"])
def test_quoted_keys_bind_only_when_the_complete_field_list_is_emitted(label):
    text = MEAN.replace("RESULT keys: readings, mean.", f"""{label} "readings" and 'mean'.""")
    read, mean = request(text, sparse_mean_nodes()).actions
    assert read.requirement_ids == ("r1", "r3") and mean.requirement_ids == ("r2", "r3")
    graph = mean_nodes()
    graph[0]["emit"] = []
    with pytest.raises(PlanningError) as err:
        request(text, graph)
    assert err.value.envelope.issues[0].actual == {"requirements": [], "quantities": [], "output_keys": ["readings"]}


def test_source_crossing_two_clauses_is_not_an_alias():
    spec = extract_spec("fixture", MEAN)
    crossed = "absorbance.\nRESULT"
    start = MEAN.index(crossed)
    extra = Requirement(requirement_id="r99", source=Span(start=start, end=start + len(crossed), quote=crossed))
    spec = spec.model_copy(update={"requirements": (*spec.requirements, extra)})
    with pytest.raises(PlanningError, match=r"requirements \[r99\]") as err:
        plan_for_spec(spec, sparse_mean_nodes())
    assert err.value.envelope.code == "planning.coverage"


def test_stale_span_cannot_become_a_source_call():
    spec = extract_spec("fixture", MEAN)
    stale = spec.model_copy(update={"protocol_text": MEAN.replace('"A2"', '"C4"')})
    provider = Mock()
    planner = event_planner(model="fixture", create_response=provider, record_usage=Mock())
    with pytest.raises(PlanningError) as err:
        planner(stale, catalog("sim-2"))
    assert err.value.envelope.code == "planning.span"
    provider.assert_not_called()


def test_nested_instruction_resolves_the_whole_known_command_and_its_arguments():
    spec = extract_spec("fixture", MEAN)
    sample = spec.requirements[0]
    start = MEAN.index(READ)
    nested = Requirement(requirement_id="read-fragment", source=Span(start=start, end=start + len(READ), quote=READ))
    spec = spec.model_copy(update={"requirements": (*spec.requirements, nested)})
    graph = sparse_mean_nodes()
    graph[0]["sources"] = ["read-fragment"]
    read, _ = plan_for_spec(spec, graph).actions
    assert read.parameters == json.loads(sample.source.quote.split(" with ")[1].removesuffix("."))
    assert read.requirement_ids == ("r1", "r3", "read-fragment")
    graph[0]["command"] = "reader.carrier_controller.extend"
    with pytest.raises(PlanningError, match="source instruction"):
        plan_for_spec(spec, graph)


def test_results_cannot_cover_a_missing_scientific_operation():
    read, _ = sparse_mean_nodes()
    with pytest.raises(PlanningError) as err:
        request(MEAN, [read | {"sources": ["r1", "r2", "r3"]}])
    assert err.value.envelope.code == "planning.coverage"
    assert err.value.envelope.issues[0].actual == ["r2"]


@pytest.mark.parametrize("emit_mean", [True, False])
def test_normal_plan_route_binds_or_identifies_missing_fields(tmp_path, monkeypatch, emit_mean):
    from fastapi.testclient import TestClient

    from nightshift.api import create_app
    from nightshift.evidence import ArtifactArchive
    from nightshift.integration import local_mock_services
    from nightshift.integration.openai import openai_planning_services
    from nightshift.model_api import Budget

    monkeypatch.setenv("DEVICE_SET", "sim-2")
    nodes = sparse_mean_nodes()
    if not emit_mean:
        nodes[1]["emit"] = []
    client = Mock()
    create = client.with_options.return_value.responses.create
    create.side_effect = [
        response({"evidence": [], "questions": []}),
        response({"nodes": nodes, "questions": []}),
    ]
    services = openai_planning_services(
        services=local_mock_services(device_set="sim-2"),
        device_set="sim-2",
        model="fixture",
        budget=Budget(max_tokens=96000),
        journal=ArtifactArchive(tmp_path / "journal"),
        use_openai=True,
        client=client,
    )
    with TestClient(create_app(db_path=tmp_path / "db", services=services), base_url="http://127.0.0.1:8100") as api:
        exp = api.post("/api/experiments", json={"protocol_text": MEAN, "mode": "local_mock"})
        assert exp.status_code == 201
        outcome = api.post(f"/api/experiments/{exp.json()['experiment_id']}/plan", json={})
    assert create.call_count == 2
    body = outcome.json()
    if emit_mean:
        assert outcome.status_code == 201, body
        read, mean = body["actions"]
        assert read["requirement_ids"] == ["r1", "r3"] and mean["requirement_ids"] == ["r2", "r3"]
    else:
        assert outcome.status_code == 422 and body["code"] == "planning.coverage"
        assert "requirements [r3]" in body["message"] and "output_keys [mean]" in body["message"]
        assert READ not in body["message"] and "A2" not in body["message"]


@pytest.mark.parametrize(
    "conditional", ["If approved, RESULT keys: readings, mean.", "RESULT keys: readings, mean only if approved."]
)
def test_reporting_condition_cannot_be_filled_from_matching_field_names(conditional):
    text = MEAN.split("RESULT")[0] + conditional
    # Test the planner boundary even if intake already requested clarification.
    spec = extract_spec("fixture", text).model_copy(update={"ambiguities": (), "output_keys": ("readings", "mean")})
    with pytest.raises(PlanningError) as err:
        plan_for_spec(spec, sparse_mean_nodes())
    assert err.value.envelope.code == "planning.coverage"


def test_conditional_emitter_cannot_satisfy_unconditional_result_list():
    graph = sparse_mean_nodes()
    graph[1]["details_json"] = json.dumps({"when": {"action_id": "sample", "field": "wavelength_nm", "equals": 492}})
    with pytest.raises(PlanningError) as err:
        request(MEAN, graph)
    assert err.value.envelope.code == "planning.outputs"


def test_ambiguous_producers_cannot_satisfy_field_list():
    graph = sparse_mean_nodes()
    graph.append(
        node(
            "project",
            "result.project",
            ["r2"],
            after=["average"],
            emit=["mean"],
            details={"parameters": {"fields": {"mean": {"action_id": "average", "field": "mean"}}}},
        )
    )
    with pytest.raises(PlanningError) as err:
        request(MEAN, graph)
    assert err.value.envelope.code == "planning.outputs"


@pytest.mark.parametrize("graph_factory", [sparse_mean_nodes, mean_nodes])
def test_renamed_wavelength_cannot_fill_the_mean_declaration(graph_factory):
    graph = graph_factory()
    graph[1]["emit"] = []
    graph.append(
        node(
            "project",
            "result.project",
            ["r2"],
            after=["sample"],
            emit=["mean"],
            details={"parameters": {"fields": {"mean": {"action_id": "sample", "field": "wavelength_nm"}}}},
        )
    )
    with pytest.raises(PlanningError) as err:
        request(MEAN, graph)
    assert err.value.envelope.code == "planning.outputs"


def test_duplicate_typed_quantity_spans_preserve_exact_named_binding():
    spec = extract_spec("fixture", SINGLE)
    qty = next(r for r in spec.requirements if r.requirement_id == "r3.q1")
    assert qty.quantity.unit == "nm"
    alias = qty.model_copy(update={"requirement_id": "r3.q99"})
    spec = spec.model_copy(update={"requirements": (*spec.requirements, alias)})
    read = node(
        "read",
        READ,
        ["r1", "r2", "r3", "r4", "r5"],
        emit=["readings", "wavelength_nm"],
        details={"quantity_bindings": {"r3.q99": "bandwidth"}},
    )
    bindings = plan_for_spec(spec, [read]).actions[0].expected_effects["quantity_bindings"]
    assert bindings["r3.q1"] == bindings["r3.q99"] == "bandwidth"
    for wrong in ("flashes", True, ["bandwidth"]):
        read["details_json"] = json.dumps({"quantity_bindings": {"r3.q99": wrong}})
        with pytest.raises(PlanningError) as err:
            plan_for_spec(spec, [read])
        assert err.value.envelope.code == "planning.quantity"


def test_false_is_not_the_named_numeric_zero_setting():
    graph = [node("read", READ, ["r1", "r2", "r3", "r4", "r5"], emit=["readings", "wavelength_nm"])]
    with pytest.raises(PlanningError) as err:
        request(SINGLE.replace("reference_wavelength=0", "reference_wavelength=false"), graph)
    assert err.value.envelope.code == "planning.quantity"


def test_one_exact_binding_disambiguates_identical_quantity_citations():
    spec = extract_spec("fixture", "Read B1 at 492 nm once. RESULT keys: readings.")
    qty = next(r for r in spec.requirements if r.quantity)
    alias = qty.model_copy(update={"requirement_id": "r1.q2"})
    spec = spec.model_copy(update={"requirements": (*spec.requirements, alias)})
    # Two equal nm arguments on a fixture reader make inference by value alone ambiguous.
    cap = next(c for c in catalog("sim-2") if c.operation == READ.split(".", 1)[1]).model_copy(deep=True)
    cap.parameters_schema["properties"]["reference_wavelength"]["const"] = 492
    read = node("read", READ, ["r1"], emit=["readings"])
    provider = Mock(side_effect=lambda **_: response({"nodes": [read], "questions": []}))
    planner = event_planner(model="fixture", create_response=provider, record_usage=Mock())
    with pytest.raises(PlanningError, match=r"quantities \[r1.q1, r1.q2\]"):
        planner(spec, [cap])
    read["details_json"] = json.dumps({"quantity_bindings": {"r1.q1": "wavelength"}})
    bindings = planner(spec, [cap]).actions[0].expected_effects["quantity_bindings"]
    assert bindings == {"r1.q1": "wavelength", "r1.q2": "wavelength"}
    read["details_json"] = json.dumps({"quantity_bindings": {"r1.q1": "wavelength", "r1.q2": "reference_wavelength"}})
    with pytest.raises(PlanningError) as err:
        planner(spec, [cap])
    assert err.value.envelope.code == "planning.quantity"
