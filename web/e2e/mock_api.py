"""Disposable B02/B04 HTTP application with one synthetic carrier QA scenario."""

from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from nightshift.api.app import create_app
from nightshift.api.foundation import CONTRACT_ROOT
from nightshift.api.models import ScenarioOutcome, StressResult
from nightshift.api.services import Services
from nightshift.contracts import (
    Action, Condition, ExecutionEvent, ExperimentResult, ExperimentSpec, FaultScenario,
    OperatorForm, ValidationResult, WorkflowPlan,
)

FORM = OperatorForm(prompt="Can you confirm the reader carrier is empty?",
                    fields_schema={"type": "object", "properties": {"empty": {"type": "boolean"}},
                                   "required": ["empty"], "additionalProperties": False})


def fixture(model):
    return model.model_validate_json((CONTRACT_ROOT / "fixtures" / f"{model.__name__}.json").read_bytes())


def extract(experiment_id, protocol_text):
    spec = fixture(ExperimentSpec)
    if protocol_text != spec.protocol_text:
        raise ValueError("This QA adapter accepts only the published carrier specimen")
    return spec.model_copy(update={"experiment_id": experiment_id})


def plan(spec, previous, reason):
    specimen = fixture(WorkflowPlan)
    if previous is None:
        return specimen.model_copy(update={"experiment_id": spec.experiment_id})
    carrier, = specimen.actions
    guard = Action(action_id="check-empty", kind="operator", operation="confirm_empty", form=FORM,
                   requirement_ids=carrier.requirement_ids)
    move = carrier.model_copy(update={"depends_on": (guard.action_id,),
                                      "when": Condition(action_id=guard.action_id, field="empty", equals=True)})
    return WorkflowPlan(experiment_id=spec.experiment_id, plan_version=uuid4().hex,
                        parent_version=previous.plan_version, reason=reason, actions=(guard, move),
                        changed_action_ids=(guard.action_id, move.action_id))


def guarded(plan):
    carrier = plan.actions[-1]
    return (len(plan.actions) == 2 and plan.actions[0].form == FORM and
            carrier.when == Condition(action_id=plan.actions[0].action_id, field="empty", equals=True)
            and plan.actions[0].action_id in carrier.depends_on)


def validate(spec, plan):
    if guarded(plan):
        return ValidationResult(plan_version=plan.plan_version, status="passed", issues=())
    return fixture(ValidationResult).model_copy(update={"plan_version": plan.plan_version})


def stress(spec, plan):
    scenario = fixture(FaultScenario)
    # Inject the canonical lost observation. Walk until the mock requests human
    # input or hits the affected device action with occupancy still unknown.
    observed = "blocked"
    for action in plan.actions:
        if action.action_id == scenario.action_id:
            break
        if action.form == FORM:
            observed = "escalate"
            break
    outcome = ScenarioOutcome(scenario=scenario,
                              outcome="passed" if observed == scenario.expected_response else "blocked",
                              evidence_ids=())
    return StressResult(plan_version=plan.plan_version, source="local_mock", scenarios=(outcome,))


def event(store, run_id, version, sequence, kind, payload):
    return store.append_event(ExecutionEvent(event_id=uuid4().hex, run_id=run_id, plan_version=version,
                              sequence=sequence, timestamp=datetime.now(UTC), source="local_mock",
                              kind=kind, payload=payload))


def start(store, run_id, plan):
    if not guarded(plan):
        raise ValueError("Missing operator guard")
    event(store, run_id, plan.plan_version, 1, "operator.requested", {"experiment_id": plan.experiment_id})
    store.update_run(run_id, "awaiting_operator", {"form_id": "occupancy", **FORM.model_dump(mode="json")})


def respond(store, run_id, form_id, answers):
    # The fixture has no device observation. Both answers end before a movement.
    request, = store.read_events(run_id)
    answer = event(store, run_id, request.plan_version, 2, "operator.answered", {"empty": answers["empty"]})
    store.update_run(run_id, "stopped")
    store.save_report(ExperimentResult(experiment_id=request.payload["experiment_id"], run_id=run_id,
                      plan_version=request.plan_version, source="local_mock", run_status="stopped",
                      verification="unverified", result={}, evidence_by_requirement={
                          fixture(ExperimentSpec).requirements[0].requirement_id: (request.event_id, answer.event_id),
                      }))


def mock_app(db_path):
    return create_app(db_path=db_path, web_origins=("http://127.0.0.1:3215",), services=Services(extract_spec=extract, plan=plan, validate=validate,
                      stress_test=stress, start_mock=start, respond_mock=respond))


if __name__ == "__main__":
    import uvicorn

    with TemporaryDirectory(prefix="nightshift-fixture-") as directory:
        uvicorn.run(mock_app(Path(directory) / "qa.sqlite3"), host="127.0.0.1", port=8215, access_log=False)
