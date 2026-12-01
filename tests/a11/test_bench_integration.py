"""Cross-module acceptance using an isolated reader plate and a separate, balanced rotor pair."""

import json
from datetime import UTC, datetime

import pytest

from nightshift.capabilities import catalog
from nightshift.chaos import OBSERVATION_UNAVAILABLE, SERVICE_UNAVAILABLE
from nightshift.contracts import Action, ErrorEnvelope, ExperimentSpec, LabState, Requirement, Schedule, Span
from nightshift.evidence import ArtifactArchive
from nightshift.guardian import validate
from nightshift.planning import PlanningError, build_plan, plan_from_actions
from nightshift.recovery import DiagnosisAssumptions, FeatureObservation, RecoveryPolicy, rank_hypotheses
from nightshift.resilience import Limits, compare_revisions, discover_scenarios, run_stress_test
from nightshift.scheduling import makespans, schedule

CYCLE = "MaxCyclesPassedError"
DOOR = "DoorOpenError"
SEED = 23


@pytest.fixture
def bench():
    read_text = "Read wells B2 and G11 on the loaded bench reader and return readings."
    spin_text = "Start the preset balanced rotor. On a cycle refusal, acknowledge once and retry."
    protocol = read_text + "\n" + spin_text
    spec = ExperimentSpec(
        experiment_id="two-instrument-bench",
        protocol_text=protocol,
        requirements=tuple(
            Requirement(
                requirement_id=key,
                source=Span(start=protocol.index(text), end=protocol.index(text) + len(text), quote=text),
            )
            for key, text in (("read-plate", read_text), ("spin-pair", spin_text))
        ),
        output_keys=("readings",),
    )
    caps = tuple(c for c in catalog("sim-1") if c.device_type in {"hettich", "reader"})
    read = Action(
        action_id="read",
        kind="device",
        operation="measurement_controller.read_absorbance",
        resources=("reader",),
        requirement_ids=("read-plate",),
        expected_effects={"output_keys": ["readings"]},
        parameters={
            "wavelength": 492,
            "reference_wavelength": 0,
            "bandwidth": 10,
            "flashes": 10,
            "settle_time": 0,
            "plate_layout": "96",
            "wells": ["B2", "G11"],
        },
    )
    spin = Action(
        action_id="spin",
        kind="device",
        operation="centrifuge_controller.start",
        resources=("hettich",),
        requirement_ids=("spin-pair",),
    )
    parent = plan_from_actions(spec, caps, (read, spin))
    state = LabState(
        timestamp=datetime(2026, 12, 1, 8, tzinfo=UTC),
        source="local_mock",
        connection="connected",
        plate_locations={"reader-plate": "READER", "rotor-a": "HETTICH_POSITION_1", "rotor-b": "HETTICH_POSITION_2"},
        resource_states={
            "reader.carrier": "extended",
            "hettich.standstill": True,
            "hettich.door": "closed",
            "balanced_pairs": [["rotor-a", "rotor-b"]],
            "hettich.config": {"runtime": 30},
            "duration_estimates_s": {"read": 8, "read-retract-carrier": 3, "spin": 95},
        },
        evidence_ids=("bench-observation-at-checkpoint",),
    )
    return spec, caps, parent, state


def trace(report, row):
    events = {event.event_id: event for event in report.events}
    rows = [events[key] for key in row.evidence_ids]
    assert len({e.run_id for e in rows}) == 1
    assert [e.sequence for e in rows] == list(range(1, len(rows) + 1))
    assert all(
        e.source == "local_mock"
        and e.plan_version == report.response.plan_version
        and e.action_id == row.scenario.action_id
        and e.payload["scenario_id"] == row.scenario.scenario_id
        for e in rows
    )
    return rows


def scenario_row(report, action_id, error):
    (row,) = [r for r in report.response.scenarios if (r.scenario.action_id, r.scenario.error) == (action_id, error)]
    return row


async def test_repair_retest_diagnose_and_optimize(bench, tmp_path):
    spec, caps, parent, state = bench
    archive = ArtifactArchive(tmp_path / "archive")
    run_id = "a11-reader-centrifuge"
    refs = {}

    def record(kind, data, source):
        entry = archive.record(run_id, kind, data, source=source)
        refs[kind] = entry["sha256"]
        return entry["sha256"]

    original_spec, original_parent = spec.model_dump_json(), parent.model_dump_json()
    record("protocol", spec, "protocol")
    record("checkpoint", state, "local_mock")
    record("parent", parent, "development")
    rejected = validate(spec, parent, caps, state)
    assert rejected.status == "failed"
    assert [(i.rule_id, i.action_id) for i in rejected.issues if i.severity != "warning"] == [
        ("state.interlock", "read")
    ]
    child = build_plan(spec, caps, previous=parent, issues=rejected.issues)
    assert child.parent_version == parent.plan_version and child.plan_version != parent.plan_version
    assert spec.model_dump_json() == original_spec and parent.model_dump_json() == original_parent
    by_id = {a.action_id: a for a in child.actions}
    (guard_id,) = by_id["read"].depends_on
    assert by_id[guard_id].operation == "carrier_controller.retract"
    assert set(child.changed_action_ids) == {guard_id, "read"} and child.evidence_ids == state.evidence_ids
    assert by_id["read"].parameters == parent.actions[0].parameters
    assert by_id["spin"] == parent.actions[1]
    approved = validate(spec, child, caps, state)
    assert approved.status == "passed"
    record("revision", child, "development")

    prediction = schedule(child, state)
    assert isinstance(prediction, Schedule) and prediction.basis == "estimated", prediction
    review = validate(spec, child, caps, state, schedule=prediction)
    assert review.status == "passed", review
    record("guardian", [v.model_dump(mode="json") for v in (rejected, approved, review)], "development")
    record("schedule", prediction, "estimate")
    spans = makespans(prediction)
    intervals = {i.action_id: i for i in prediction.intervals}
    assert set(intervals) == set(by_id)
    assert intervals[guard_id].end_s <= intervals["read"].start_s
    assert intervals["spin"].start_s <= intervals[guard_id].start_s < intervals["read"].end_s <= intervals["spin"].end_s
    assert {key: i.end_s - i.start_s for key, i in intervals.items()} == state.resource_states["duration_estimates_s"]
    assert spans == {"predicted_sequential_makespan_s": 106, "predicted_makespan_s": 95, "measured_makespan_s": None}

    limits = Limits(max_attempts=2)
    expectations = {("spin", CYCLE): "recover"}
    cases = discover_scenarios(parent, caps, expectations=expectations)
    permissions = dict(pre_dispatch_actions=("read", "spin"), cycle_requirements={"spin": "spin-pair"}, max_attempts=2)
    policies = [RecoveryPolicy(p, caps, v, **permissions) for p, v in ((parent, rejected), (child, review))]
    before, after = await compare_revisions(
        parent, child, cases, handler=policies[0].handle, candidate_handler=policies[1].handle, seed=SEED, limits=limits
    )
    for result, kind in ((before, "parent-trials"), (after, "revision-trials")):
        record(kind, result, "injected_fault")
        assert result.scientific_verification == "unverified"
        for row in result.response.scenarios:
            trace(result, row)
    assert [r.scenario for r in before.response.scenarios] == [r.scenario for r in after.response.scenarios]
    for old, new in zip(before.response.scenarios, after.response.scenarios, strict=True):
        assert trace(before, old)[0].payload == trace(after, new)[0].payload
    baseline_cycle = scenario_row(before, "spin", CYCLE)
    assert baseline_cycle.outcome == "failed"
    assert [e.kind for e in trace(before, baseline_cycle)] == ["chaos.declared_error", "resilience.trial_ended"]
    assert trace(before, baseline_cycle)[-1].payload["observed"] == "stop"
    assert all(r.outcome == "passed" for r in after.response.scenarios)
    cycle = trace(after, scenario_row(after, "spin", CYCLE))
    assert [e.kind for e in cycle[:-1]] == ["chaos.declared_error", "chaos.fault_cleared", "mock.operation_returned"]
    assert cycle[1].payload["recovery_operation"] == "error_controller.acknowledge_max_cycles"
    outage = trace(after, scenario_row(after, "read", SERVICE_UNAVAILABLE))
    assert [e.kind for e in outage[:-1]] == ["connection.disconnected", "mock.operation_returned"]
    loss = trace(after, scenario_row(after, "spin", OBSERVATION_UNAVAILABLE))
    assert [e.kind for e in loss] == ["connection.stale", "resilience.operator_required"]
    assert loss[0].payload["attempt"] == 1 and loss[0].payload["outcome"] == "unknown"

    # Exercise the new site separately so the paired comparison keeps its original denominator.
    # This sustained outage must stop at the reviewed two-call budget.
    extended = discover_scenarios(child, caps, expectations={(guard_id, SERVICE_UNAVAILABLE): "stop"})
    (guard_case,) = [c for c in extended if (c.scenario.action_id, c.scenario.error) == (guard_id, SERVICE_UNAVAILABLE)]
    guard_policy = RecoveryPolicy(child, caps, review, pre_dispatch_actions=(guard_id,), max_attempts=2)
    exhausted = await run_stress_test(
        child,
        (guard_case,),
        handler=guard_policy.handle,
        seed=SEED,
        limits=Limits(max_attempts=2, unavailable_attempts=3),
    )
    stop = trace(exhausted, exhausted.response.scenarios[0])
    assert [e.kind for e in stop[:-1]] == ["connection.disconnected"] * 2
    assert [e.payload["attempt"] for e in stop[:-1]] == [1, 2]
    assert stop[-1].payload["observed"] == "stop" and exhausted.response.scenarios[0].outcome == "passed"
    record("persistent-outage", exhausted, "injected_fault")

    # A fixture observation separate from the injector's hidden effect informs two competing explanations.
    cap = next(c.capability for c in cases if c.scenario.error == CYCLE)
    assumptions = DiagnosisAssumptions(
        source="Synthetic bench assumptions restricted to cycle and door faults",
        priors={CYCLE: 0.4, DOOR: 0.6},
        likelihoods={"door_closed": {CYCLE: 0.9, DOOR: 0.1}},
    )
    door = FeatureObservation(
        feature="door_closed", value=state.resource_states["hettich.door"] == "closed", evidence_id=refs["checkpoint"]
    )
    ranking = rank_hypotheses(cap, assumptions, (door,))
    absent = rank_hypotheses(cap, assumptions, (door.model_copy(update={"value": None}),))
    assert absent["conclusion"] == "unknown" and not absent["ranking"]
    assert ranking["conclusion"] == "ranked" and ranking["ranking"][0]["hypothesis"] == CYCLE
    assert ranking["ranking"][0]["posterior"] == pytest.approx(6 / 7)
    assert ranking["role"] == "advisory_diagnosis" and loss[-1].payload["observed"] == "escalate"
    assert ranking["evidence"][0]["evidence_id"] == refs["checkpoint"]
    record(
        "diagnostic-ranking",
        {
            "incident_event_id": loss[0].event_id,
            "fault_trace_sha256": refs["revision-trials"],
            "observed": ranking,
            "without_observation": absent,
        },
        "estimate",
    )

    metrics = {
        "paired_scenarios": len(cases),
        "parent_passed": sum(r.outcome == "passed" for r in before.response.scenarios),
        "revision_passed": sum(r.outcome == "passed" for r in after.response.scenarios),
        "persistent_outage_attempts": len(stop) - 1,
        "unknown_outcome_attempts": len(loss) - 1,
        "seed": SEED,
        "scientific_verification": after.scientific_verification,
        **spans,
    }
    record("summary", {"metrics": metrics, "input_sha256": refs.copy()}, "development")
    entries = {entry["kind"]: (entry, payload) for entry, payload in ArtifactArchive(archive.root).read(run_id)}
    assert entries["summary"][1]["input_sha256"] == {
        k: entry["sha256"] for k, (entry, _) in entries.items() if k != "summary"
    }
    assert entries["parent"][1] == json.loads(original_parent) and entries["protocol"][1] == json.loads(original_spec)
    assert (
        entries["schedule"][0]["source"] == "estimate" and entries["revision-trials"][0]["source"] == "injected_fault"
    )


def test_revised_plan_cannot_schedule_or_validate_a_missing_counterweight(bench):
    spec, caps, plan, state = bench
    child = build_plan(spec, caps, previous=plan, issues=validate(spec, plan, caps, state).issues)
    missing = state.model_copy(
        update={
            "plate_locations": state.plate_locations | {"rotor-b": None},
            "evidence_ids": ("missing-rotor-observation",),
        }
    )
    rejected = schedule(child, missing)
    assert isinstance(rejected, ErrorEnvelope) and rejected.code == "schedule.location", rejected
    verdict = validate(spec, child, caps, missing)
    assert verdict.status == "blocked" and any(i.action_id == "spin" for i in verdict.issues if i.severity == "unknown")


def test_changed_protocol_cannot_reuse_parent_validation_issues(bench):
    spec, caps, parent, state = bench
    issues = validate(spec, parent, caps, state).issues
    changed = spec.model_copy(update={"protocol_text": spec.protocol_text + " Keep both instruments idle."})
    with pytest.raises(PlanningError) as exc:
        build_plan(changed, caps, previous=parent, issues=issues)
    assert exc.value.envelope.code == "planning.lineage"


def test_revalidation_rejects_an_earlier_read_that_overlaps_its_own_carrier(bench):
    spec, caps, parent, state = bench
    child = build_plan(spec, caps, previous=parent, issues=validate(spec, parent, caps, state).issues)
    prediction = schedule(child, state)
    assert isinstance(prediction, Schedule)
    # Keep every device duration; moving the read violates both the repair edge and its reader reservation.
    rows = tuple(
        i.model_copy(update={"start_s": 0.0, "end_s": i.end_s - i.start_s}) if i.action_id == "read" else i
        for i in prediction.intervals
    )
    candidate = prediction.model_copy(update={"intervals": rows})
    rejected = validate(spec, child, caps, state, schedule=candidate)
    bad = {i.rule_id for i in rejected.issues if i.severity == "error"}
    assert rejected.status == "failed" and {"schedule.dependency", "schedule.conflict"} <= bad
