"""Diagnostic probabilities in these tests are hand-selected arithmetic fixtures."""

import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from unitelabs.sdk.core.error import ExecutionError, OutcomeUnknownError

from nightshift.capabilities import lookup
from nightshift.contracts import Action, ExecutionEvent, ValidationIssue, ValidationResult, WorkflowPlan
from nightshift.recovery import DiagnosisAssumptions, FeatureObservation, RecoveryPolicy, rank_hypotheses

DOOR = "DoorOpenError"
CYCLE = "MaxCyclesPassedError"
SOURCE = "Synthetic assumptions from the A12 arithmetic fixture"
CAPABILITY = lookup("sim-1", "hettich", "centrifuge_controller.start")


def model(priors, likelihoods):
    return DiagnosisAssumptions(source=SOURCE, priors=priors, likelihoods=likelihoods)


def obs(feature, value, evidence_id="local-e1"):
    return FeatureObservation(feature=feature, value=value, evidence_id=evidence_id)


def test_hand_calculation_normalizes_with_true_and_false_features_and_archives_inputs():
    assumptions = model(
        {DOOR: 0.6, CYCLE: 0.4}, {"door_open": {DOOR: 0.8, CYCLE: 0.2}, "maintenance_due": {DOOR: 0.25, CYCLE: 0.75}}
    )
    evidence = [obs("door_open", True), obs("maintenance_due", False, "local-e2")]
    report = rank_hypotheses(CAPABILITY, assumptions, evidence)
    # Joint masses 0.6 * 0.8 * 0.75 and 0.4 * 0.2 * 0.25 respectively.
    assert report["conclusion"] == "ranked"
    assert [r["hypothesis"] for r in report["ranking"]] == [DOOR, CYCLE]
    assert [r["posterior"] for r in report["ranking"]] == pytest.approx([18 / 19, 1 / 19])
    assert sum(r["posterior"] for r in report["ranking"]) == pytest.approx(1.0)
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    assert report["evidence"] == [o.model_dump(mode="json") for o in evidence]
    assert report["scope"]["document_ref"] == CAPABILITY.source_ref
    assert report["assumptions"]["basis"] == "caller_supplied_assumptions"
    for key, value in assumptions.model_dump().items():
        assert report["assumptions"][key] == value


def test_absent_assumptions_do_not_create_uniform_priors_or_likelihoods():
    report = rank_hypotheses(CAPABILITY, model({}, {}), [obs("sensor", True)])
    assert (report["conclusion"], report["reason"], report["ranking"]) == ("unknown", "insufficient_evidence", [])
    assert report["assumptions"]["priors"] == report["assumptions"]["likelihoods"] == {}


@pytest.mark.parametrize("p_present, observed", [(0, True), (1, False)])
def test_impossible_evidence_has_no_posterior(p_present, observed):
    assumptions = model({DOOR: 0.9, CYCLE: 0.1}, {"sensor": {DOOR: p_present, CYCLE: p_present}})
    result = rank_hypotheses(CAPABILITY, assumptions, [obs("sensor", observed)])
    assert (result["conclusion"], result["reason"], result["ranking"]) == ("unknown", "impossible_evidence", [])
    assert json.loads(json.dumps(result, allow_nan=False)) == result


def test_contradiction_retains_both_evidence_ids_in_either_arrival_order():
    assumptions = model({DOOR: 0.5, CYCLE: 0.5}, {"sensor": {DOOR: 0.9, CYCLE: 0.1}})
    observations = [obs("sensor", True, "door-sensor"), obs("sensor", False, "operator-check")]
    for evidence in (observations, observations[::-1]):
        report = rank_hypotheses(CAPABILITY, assumptions, evidence)
        assert (report["conclusion"], report["reason"], report["ranking"]) == (
            "unknown",
            "contradictory_observations",
            [],
        )
        assert {o["evidence_id"] for o in report["evidence"]} == {"door-sensor", "operator-check"}


def test_repeat_and_missing_feature_value_do_not_multiply_the_likelihood():
    assumptions = model({DOOR: 0.5, CYCLE: 0.5}, {"sensor": {DOOR: 0.75, CYCLE: 0.25}})
    evidence = [obs("sensor", None), obs("sensor", True, "e2"), obs("sensor", True, "e3"), obs("unused", None)]
    report = rank_hypotheses(CAPABILITY, assumptions, evidence)
    assert report["ranking"][0]["posterior"] == pytest.approx(0.75)
    assert len(report["evidence"]) == 4


def test_informative_tie_does_not_choose_a_winner_by_insertion_order():
    for priors in ({CYCLE: 0.75, DOOR: 0.25}, {DOOR: 0.25, CYCLE: 0.75}):
        assumptions = model(priors, {"sensor": {DOOR: 0.75, CYCLE: 0.25}})
        report = rank_hypotheses(CAPABILITY, assumptions, [obs("sensor", True)])
        assert (report["conclusion"], report["reason"]) == ("unknown", "tied_leaders")
        assert [r["posterior"] for r in report["ranking"]] == pytest.approx([0.5, 0.5])


@pytest.mark.parametrize(
    ("observations", "likelihoods", "reason"),
    [
        ([], {}, "insufficient_evidence"),
        ([obs("sensor", None)], {}, "insufficient_evidence"),
        ([obs("sensor", True)], {}, "missing_likelihoods"),
        ([obs("sensor", True)], {"sensor": {DOOR: 0.8}}, "missing_likelihoods"),
        ([obs("sensor", True)], {"sensor": {DOOR: 0.42, CYCLE: 0.42}}, "uninformative_evidence"),
    ],
)
def test_insufficient_evidence_never_selects_by_prior_alone(observations, likelihoods, reason):
    report = rank_hypotheses(CAPABILITY, model({DOOR: 0.99, CYCLE: 0.01}, likelihoods), observations)
    assert (report["conclusion"], report["reason"]) == ("unknown", reason)


def test_zero_prior_cannot_gain_mass_and_tiny_likelihood_products_remain_rankable():
    evidence = [obs("a", True), obs("b", True)]
    rows = {e.feature: {DOOR: 1e-200, CYCLE: 2e-200} for e in evidence}
    report = rank_hypotheses(CAPABILITY, model({DOOR: 0.5, CYCLE: 0.5}, rows), evidence)
    assert report["ranking"][0]["hypothesis"] == CYCLE
    assert report["ranking"][0]["posterior"] == pytest.approx(0.8)
    report = rank_hypotheses(CAPABILITY, model({DOOR: 1, CYCLE: 0}, rows), evidence)
    assert report["ranking"][1] == {"hypothesis": CYCLE, "posterior": 0}
    assert report["conclusion"] == "unknown"


@pytest.mark.parametrize(
    "priors,likelihoods",
    [
        ({CYCLE: 0.2, DOOR: 0.9}, {}),
        ({CYCLE: True}, {}),
        ({CYCLE: float("nan")}, {}),
        ({CYCLE: 1}, {"sensor": {CYCLE: 1.1}}),
        ({CYCLE: 1}, {"sensor": {CYCLE: -0.1}}),
        ({CYCLE: 1}, {"sensor": {CYCLE: float("inf")}}),
        ({CYCLE: 1}, {"sensor": {DOOR: 0.3}}),
    ],
)
def test_invalid_probability_tables_are_rejected(priors, likelihoods):
    with pytest.raises(ValidationError):
        model(priors, likelihoods)


def test_hypotheses_must_be_declared_for_this_operation_and_have_an_assumption_source():
    assumptions = model({"MotionFaultError": 1.0}, {})
    with pytest.raises(ValueError, match="declared errors"):
        rank_hypotheses(CAPABILITY, assumptions, [])
    with pytest.raises(ValidationError):
        DiagnosisAssumptions(priors={CYCLE: 1}, likelihoods={})


@pytest.mark.parametrize("outcome_unknown", [False, True])
def test_certain_diagnostic_ranking_preserves_both_stop_and_operator_escalation(outcome_unknown):
    cap = CAPABILITY
    action = Action(
        action_id="spin",
        kind="device",
        operation=cap.operation,
        resources=(cap.device_type,),
        requirement_ids=("fixture-maintenance-permission",),
    )
    plan = WorkflowPlan(experiment_id="fixture", plan_version="v1", reason="fixture trial", actions=(action,))
    issue = ValidationIssue(
        rule_id="balance",
        severity="error",
        expected=True,
        actual=False,
        source_ref="balance-event",
        remediation="Verify balance before starting.",
    )
    validation = ValidationResult(
        plan_version="v1", status="passed" if outcome_unknown else "failed", issues=() if outcome_unknown else (issue,)
    )
    policy = RecoveryPolicy(plan, [cap], validation, cycle_requirements={"spin": action.requirement_ids[0]})
    event = ExecutionEvent(
        event_id="fault-event",
        run_id="trial",
        sequence=1,
        timestamp=datetime.now(UTC),
        source="local_mock",
        action_id="spin",
        device_id=cap.device_type,
        plan_version="v1",
        kind="chaos.declared_error",
        payload={"operation": cap.operation, "error": CYCLE, "attempt": 1},
    )
    exc = OutcomeUnknownError("start") if outcome_unknown else ExecutionError(CYCLE)
    authoritative = policy.decide(plan, action, exc, event)
    assumptions = model({DOOR: 0.5, CYCLE: 0.5}, {"cycle_warning": {DOOR: 0, CYCLE: 1}})
    diagnosis = rank_hypotheses(cap, assumptions, [obs("cycle_warning", True, event.event_id)])
    assert diagnosis["ranking"][0] == {"hypothesis": CYCLE, "posterior": 1.0}
    archived = ExecutionEvent(**{**event.model_dump(), "payload": {**event.payload, "diagnosis": diagnosis}})
    restored = ExecutionEvent.model_validate_json(archived.model_dump_json())
    assert restored.payload["diagnosis"] == diagnosis
    assert authoritative.response == ("escalate" if outcome_unknown else "stop")
    assert policy.decide(plan, action, exc, restored) == authoritative
