"""Run a pinned v1 plan to its next pause inside the caller's SQLite transaction."""

import json
from datetime import UTC, datetime
from uuid import uuid4

from jsonschema.exceptions import SchemaError
from referencing.exceptions import Unresolvable

from nightshift.capabilities import catalog
from nightshift.contracts import ExecutionEvent, ExperimentSpec, Fields, LabState, WorkflowPlan
from nightshift.guardian import guard_action, validate
from nightshift.storage import Conflict, InvalidData, SQLiteStore

from ._operations import (
    DEVICES,
    READ,
    SHAKE,
    matches,
    ordered,
    preflight,
    reduce_action,
    require,
    schema_valid,
    simulate,
)
from ._report import OBSERVATION, make_report


def _bench():
    return LabState(
        timestamp=datetime.now(UTC),
        source="local_mock",
        connection="connected",
        plate_locations={"fixture-plate": "IN_1"},
        resource_states={"reader.carrier": "extended"},
        evidence_ids=("local_mock:reader-bench-v1:inventory", "local_mock:reader-bench-v1:carrier"),
    )


def _local_run(store, run_id):
    run = store.get_run(run_id)
    if run["source"] != "local_mock":
        msg = "Local callbacks accept local_mock runs only"
        raise Conflict(msg)
    return run


def _record(store, run, kind, payload, action=None, plate=None):
    return store.record_event(
        run["run_id"],
        lambda seq: ExecutionEvent(
            event_id=str(uuid4()),
            run_id=run["run_id"],
            plan_version=run["plan_version"],
            source="local_mock",
            sequence=seq,
            timestamp=datetime.now(UTC),
            kind=kind,
            action_id=action.action_id if action else None,
            device_id=DEVICES.get(action.operation) if action else None,
            plate_id=plate,
            payload=payload,
        ),
    )


def _block(store, run, reason, action=None, issues=()):
    _record(
        store,
        run,
        "run.blocked",
        {"status": "blocked", "reason": reason, "issues": [i.model_dump(mode="json") for i in issues]},
        action,
    )
    store.update_run(run["run_id"], "blocked")


def _documents(store, experiment_id, version):
    experiment = store.get_experiment(experiment_id)
    if experiment["mode"] != "local_mock" or experiment["spec"] is None:
        msg = "A stored local specification is required"
        raise Conflict(msg)
    plan = next((p for p in store.list_versions(experiment_id) if p.plan_version == version), None)
    if plan is None:
        msg = "Pinned local plan is missing"
        raise Conflict(msg)
    return ExperimentSpec.model_validate_json(json.dumps(experiment["spec"])), plan


def _history(store, run_id):
    return store.read_events(run_id, limit=max(1, store.latest_sequence(run_id)))


def start_mock(
    store: SQLiteStore, run_id: str, plan: WorkflowPlan, *, state: LabState | None = None, device_set: str = "sim-1"
) -> None:
    """Start an approved vocabulary test on an explicit local bench; persist the fixture for resume."""
    with store.transaction():
        run = _local_run(store, run_id)
        spec, pinned = _documents(store, plan.experiment_id, run["plan_version"])
        if pinned != plan:
            msg = "Supplied plan differs from the stored version"
            raise Conflict(msg)
        if run["status"] != "queued":
            first = store.read_events(run_id, limit=1)
            if first and first[0].kind == "run.started" and first[0].payload.get("experiment_id") == plan.experiment_id:
                return
            msg = "Local run already started by another executor"
            raise Conflict(msg)
        snapshot = state if state is not None else _bench()
        if snapshot.source != "local_mock" or not snapshot.evidence_ids:
            msg = "Expected an attributed local_mock fixture"
            raise InvalidData(msg)
        _record(
            store,
            run,
            "run.started",
            {"status": "running", "experiment_id": plan.experiment_id, "device_set": device_set},
        )
        _record(store, run, "lab_state.observed", snapshot.model_dump(mode="json"))
        store.update_run(run_id, "running")
        by_id = {a.action_id: a for a in plan.actions}
        for action in plan.actions:
            try:
                preflight(action, by_id)
            except (ValueError, KeyError, TypeError, SchemaError) as exc:
                _block(store, run, str(exc), action)
                return
        verdict = validate(spec, plan, catalog(device_set), snapshot)
        if verdict.status != "passed":
            _block(store, run, "Resolve the Guardian findings before local execution", issues=verdict.issues)
            return
        _advance(store, run, spec, plan)


def _pause(store, run, action):
    form = {"form_id": str(uuid4()), **action.form.model_dump(mode="json")}
    _record(store, run, "operator.requested", form, action)
    store.update_run(run["run_id"], "awaiting_operator", form)


def _advance(store, run, spec, plan, *, response=None):
    run_id = run["run_id"]
    events = _history(store, run_id)
    outputs = {e.action_id: e.payload["outputs"] for e in events if e.kind == OBSERVATION}
    skipped = {e.action_id for e in events if e.kind == "action.skipped"}
    state_doc = next(e.payload for e in reversed(events) if e.kind == "lab_state.observed")
    state = LabState.model_validate_json(json.dumps(state_doc))
    by_id = {a.action_id: a for a in plan.actions}
    for action in ordered(plan):
        key = action.action_id
        if key in outputs or key in skipped:
            continue
        try:
            if action.when and not matches(action.when, outputs):
                _record(store, run, "action.skipped", {"reason": "condition false"}, action)
                continue
            require(all(parent in outputs for parent in action.depends_on), "Dependency has no completed observation")
            findings = guard_action(spec, plan, key, state)
            if findings:
                _block(store, run, "Local action interlock blocked dispatch", action, findings)
                return
            resource_changes = {}
            locations = dict(state.plate_locations)
            plate = None
            if action.kind == "operator":
                if response is None:
                    _pause(store, run, action)
                    return
                answered_action, answers = response
                require(answered_action == key, "Pending form does not match the execution cursor")
                response = None
                if action.repeat_until and not matches(action.repeat_until, {key: answers}):
                    attempts = sum(e.action_id == key and e.kind == "operator.answered" for e in events)
                    require(attempts < action.max_iterations, "Operator attempts exhausted before the exit condition")
                    _pause(store, run, action)
                    return
                values = answers
                move = action.expected_effects.get("plate_move")
                if move:
                    plate = move["plate"]
                    locations[plate] = move["to"]
            elif action.kind == "compute":
                values = reduce_action(action, outputs, by_id)
            else:
                values, resource_changes = simulate(action)
                if action.operation in (READ, SHAKE):
                    station = "READER" if action.operation == READ else "BIOSHAKE"
                    (plate,) = [p for p, place in locations.items() if place == station]
            schema = action.expected_effects.get("outputs_schema")
            require(
                schema is None or schema_valid(schema, values), "Observation differs from the declared output schema"
            )
            basis = {"operator": "operator_answer", "compute": "recomputed"}.get(action.kind, "synthetic_fixture")
            event = _record(
                store,
                run,
                OBSERVATION,
                {"basis": basis, "operation": action.operation, "parameters": action.parameters, "outputs": values},
                action,
                plate,
            )
            outputs[key] = values
            if resource_changes or locations != state.plate_locations:
                state = state.model_copy(
                    update={
                        "plate_locations": locations,
                        "resource_states": state.resource_states | resource_changes,
                        "timestamp": event.timestamp,
                        "evidence_ids": (event.event_id,),
                    }
                )
                _record(store, run, "lab_state.observed", state.model_dump(mode="json"), action, plate)
        except (ValueError, KeyError, TypeError, Unresolvable) as exc:
            if isinstance(exc, (Conflict, InvalidData)):
                raise
            _block(store, run, f"{action.operation}: {exc}", action)
            return
    try:
        report = make_report(spec, plan, run_id, _history(store, run_id))
    except (ValueError, KeyError, TypeError) as exc:
        _block(store, run, f"Local result reduction: {exc}")
        return
    _record(store, run, "run.completed", {"status": "completed", "verification": report.verification})
    store.update_run(run_id, "completed")
    store.save_report(report)


def respond_mock(store: SQLiteStore, run_id: str, form_id: str, answers: Fields) -> None:
    """Consume one exact pending form and continue from its committed local observations."""
    with store.transaction():
        run = _local_run(store, run_id)
        scope = ("local-executor", "respond", run_id, form_id)
        request = {"answers": answers}
        if store.get_receipt(*scope, request) is not None:
            return
        pending = run["pending_form"]
        if run["status"] != "awaiting_operator" or not pending or pending["form_id"] != form_id:
            msg = "Form is no longer pending"
            raise Conflict(msg)
        events = _history(store, run_id)
        started = events[0]
        asked = next((e for e in reversed(events) if e.kind == "operator.requested"), None)
        if asked is None or asked.payload != pending or started.kind != "run.started":
            msg = "Stored form differs from its execution checkpoint"
            raise Conflict(msg)
        spec, plan = _documents(store, started.payload["experiment_id"], run["plan_version"])
        action = next(a for a in plan.actions if a.action_id == asked.action_id)
        if not schema_valid(pending["fields_schema"], answers) or (action.operation == "operator.confirm" and answers):
            msg = "Answers do not match the pending operator form"
            raise InvalidData(msg)
        _record(store, run, "operator.answered", {"form_id": form_id, "answers": answers}, action)
        store.update_run(run_id, "running")
        _advance(store, run, spec, plan, response=(action.action_id, answers))
        store.save_receipt(*scope, request, {"consumed": True})
