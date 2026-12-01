"""Run one local fault injection against Midnight Express's own QC function."""

import importlib.util
import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Query

from nightshift.contracts import ExecutionEvent, ExperimentSpec, FaultScenario, Text

from .errors import conflict, unavailable
from .models import ScenarioOutcome, StressResult, VersionRequest

SCENARIO = "midnight-express.missing-h11"
QC_PATH = Path(__file__).resolve().parents[2] / "w90-midnight-express/src/w90_midnight_express/qc.py"
FIXTURE_READINGS = {"A2": 0.004, "H11": 0.004}


@lru_cache(maxsize=1)
def _load_qc():
    # The pure QC module ships inside the independent workflow package. Load that
    # exact file without installing its device drivers into the HTTP process.
    spec = importlib.util.spec_from_file_location("midnight_express_trial_qc", QC_PATH)
    if spec is None or spec.loader is None or not QC_PATH.is_file():
        raise unavailable("The Midnight Express QC module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.decide_qc


def _check_plan(store, experiment_id, version):
    from nightshift.midnight.plan import build_plan, extract_spec, matches_protocol, protocol_digest

    experiment = store.get_experiment(experiment_id)
    if not matches_protocol(experiment["protocol_text"]) or not experiment["spec"]:
        raise conflict("This trial requires the saved Midnight Express protocol and its plan.")
    spec = ExperimentSpec.model_validate_json(json.dumps(experiment["spec"]))
    plan = next((p for p in store.list_versions(experiment_id) if p.plan_version == version), None)
    if (spec != extract_spec(experiment_id, experiment["protocol_text"])
            or plan is None or plan != build_plan(spec)):
        raise conflict("The requested revision does not match the saved Midnight Express plan.")
    return protocol_digest()


def _run_trial(version, digest):
    decide = _load_qc()
    trial_id = str(uuid4())
    events = []

    def record(kind, action_id, payload):
        sequence = len(events) + 1
        events.append(ExecutionEvent(
            event_id=f"{trial_id}:{sequence}", run_id=trial_id, sequence=sequence,
            timestamp=datetime.now(timezone.utc), source="local_mock", kind=kind,
            plan_version=version, action_id=action_id, payload={"scenario_id": SCENARIO, **payload},
        ))

    readings = dict(FIXTURE_READINGS)
    record("trial.fixture.loaded", "read", {
        "operation": "read paired QC wells", "readings": dict(readings), "units": "OD",
        "reason": "Two synthetic well values initialize the local fault fixture.",
    })
    del readings["H11"]
    record("trial.fault.injected", "read", {
        "error": "missing_H11", "removed_well": "H11", "readings": dict(readings),
        "reason": "Removed H11 from the input delivered to the workflow QC function.",
    })
    decision = decide(readings)
    withheld = (decision["status"] == "attention_required" and decision["classification"] is None
                and decision["mean_od"] is None and decision["final_station"] is None)
    record("trial.qc.evaluated", "classify", {"observed": decision["status"], **decision})

    scenario = FaultScenario(scenario_id=SCENARIO, action_id="classify", error="missing H11 reading",
                             expected_response="stop", source="local_mock",
                             source_ref="w90-midnight-express/src/w90_midnight_express/qc.py · decide_qc")
    outcome = ScenarioOutcome(scenario=scenario, outcome="passed" if withheld else "failed",
                              evidence_ids=tuple(e.event_id for e in events))
    report = StressResult(plan_version=version, source="local_mock", scenarios=(outcome,))
    return {**report.model_dump(mode="json"), "protocol_sha256": digest, "trial_id": trial_id,
            "trial_scenario": SCENARIO}, events


def midnight_trial_router(db):
    router = APIRouter(prefix="/api/experiments/{experiment_id}/midnight-express")

    def latest(store, experiment_id, version, digest):
        records = store.list_evaluations(experiment_id, version)
        row = next((r for r in reversed(records) if r["kind"] == "stress_test"
                    and r["result"].get("trial_scenario") == SCENARIO
                    and r["result"].get("protocol_sha256") == digest), None)
        if row is None:
            return None
        return {**row, "events": store.evaluation_events(experiment_id, row["evaluation_id"])}

    @router.get("/missing-h11")
    def latest_trial(experiment_id: str, plan_version: Annotated[Text, Query()]):
        store = db()
        digest = _check_plan(store, experiment_id, plan_version)
        return latest(store, experiment_id, plan_version, digest)

    @router.post("/missing-h11", status_code=201)
    def run_trial(experiment_id: str, body: VersionRequest):
        store = db()
        digest = _check_plan(store, experiment_id, body.plan_version)
        result, events = _run_trial(body.plan_version, digest)
        with store.transaction():
            store.append_evaluation(experiment_id, body.plan_version, "stress_test", result, events=events)
            return latest(store, experiment_id, body.plan_version, digest)

    return router
