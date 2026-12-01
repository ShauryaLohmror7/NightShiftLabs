"""Read the published development practice recording without exposing compiled source."""
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter

from nightshift.api.errors import Problem
from nightshift.api.models import StressResult
from nightshift.contracts import ExperimentResult, ExperimentSpec, ExecutionEvent, LabState, Schedule, ValidationResult, WorkflowPlan
from nightshift.evidence.archive import json_bytes
from nightshift.planning._validation import version_id
from nightshift.storage._data import check_content

FILE = Path("evidence/development/model-practice/reader-mean.json")
SOURCES = {
    "initial_state": "local_mock", "model_requests": "openai", "experiment_spec": "development",
    "plan_origin": "development", "plan_revision": "development", "validation": "development",
    "mock_rehearsal": "local_mock", "fault_trials": "injected_fault", "recovery_decisions": "injected_fault",
    "schedule": "estimate", "compiled.workflow": "development", "execution_observations": "local_mock",
    "scientific_verification": "local_mock", "metrics": "development",
}


def require(condition):
    if not condition:
        raise ValueError("Inconsistent practice evidence")


def document(model, data):
    return model.model_validate_json(json.dumps(data)).model_dump(mode="json")


def load_practice(root: Path):
    path = root / FILE
    require(path.resolve() == path.absolute() and path.stat().st_size <= 2_000_000)
    capture = json.loads(path.read_bytes())
    experiment = capture["practice_run_id"]
    require(str(UUID(experiment)) == experiment and capture["schema_version"] == "1"
            and capture["instrument_source"] == "local_mock" and capture["provider"] == "OpenAI Responses API"
            and capture["purpose"] == "development practice")
    rows = defaultdict(list)
    stages = []
    previous = 0
    for row in capture["records"]:
        seq, kind, value = row["sequence"], row["kind"], row["data"]
        require(type(seq) is int and seq > previous and SOURCES[kind] == row["source"]
                and datetime.fromisoformat(row["timestamp"]).utcoffset() is not None
                and sha256(json_bytes(value)).hexdigest() == row["sha256"])
        stages.append({k: row[k] for k in ("sequence", "kind", "source", "timestamp", "sha256")})
        if kind != "compiled.workflow":
            check_content(value)
            rows[kind].append(value)
        previous = seq

    def one(kind):
        value, = rows[kind]
        return value

    require(sum(s["kind"] == "compiled.workflow" for s in stages) == 1)
    spec = document(ExperimentSpec, one("experiment_spec"))
    require(spec["experiment_id"] == experiment)
    require(document(LabState, one("initial_state"))["source"] == "local_mock")
    model = one("model_requests")
    require(model["transport"] == "openai_responses" and model["requests"]
            and sha256(spec["protocol_text"].encode()).hexdigest() == model["protocol_sha256"])
    receipts = []
    for req in model["requests"]:
        require(isinstance(req["response_id"], str) and req["response_id"].startswith("resp_"))
        receipts.append({k:req[k] for k in ("at","stage","response_model","response_status","response_id",
                                            "input_tokens","output_tokens","cached_input_tokens","reasoning_tokens","prompt_sha256")})
    plans = [document(WorkflowPlan,p) for p in rows["plan_revision"]]
    require(plans)
    typed_spec = ExperimentSpec.model_validate_json(json.dumps(spec))
    versions = set()
    for plan in plans:
        require(plan["experiment_id"] == experiment and plan["plan_version"] not in versions and
                (plan["parent_version"] in versions if versions else plan["parent_version"] is None))
        typed_plan = WorkflowPlan.model_validate_json(json.dumps(plan))
        require(plan["plan_version"] == version_id(typed_spec, typed_plan))
        versions.add(plan["plan_version"])
    origins = rows["plan_origin"]
    require(len(origins) == len(plans) and {o["plan_version"] for o in origins} == versions)
    provider_ids = {r["response_id"] for r in receipts}
    require(all(o["response_id"] is None or o["response_id"] in provider_ids for o in origins))
    require(len(provider_ids) == len(receipts))
    validations = []
    for raw in rows["validation"]:
        require(raw["plan_version"] in versions)
        validations.append({"scheduled":raw["scheduled"], "result":document(ValidationResult,{k:v for k,v in raw.items() if k != "scheduled"})})

    def run(kind):
        value = one(kind)
        events = [document(ExecutionEvent,e) for e in value["events"]]
        require(value["plan_version"] in versions and value["source"] == "local_mock" and
                len({e["event_id"] for e in events}) == len(events) and
                all(e["sequence"] == i and e["source"] == "local_mock" and e["run_id"] == value["run_id"]
                    and e["plan_version"] == value["plan_version"] for i,e in enumerate(events,1)))
        return {k:value[k] for k in ("run_id","plan_version","status")} | {"events":events}

    execution = run("execution_observations")
    rehearsal = run("mock_rehearsal")
    report = document(ExperimentResult,one("scientific_verification"))
    require(report["run_id"] == execution["run_id"] and report["plan_version"] == execution["plan_version"]
            and report["experiment_id"] == experiment and report["source"] == "local_mock"
            and report["run_status"] == execution["status"])
    event_ids = {e["event_id"] for e in execution["events"]}
    require(all(set(v) <= event_ids for v in report["evidence_by_requirement"].values()))
    trials = one("fault_trials")
    stress = document(StressResult,trials["response"])
    events = [document(ExecutionEvent,e) for e in trials["events"]]
    trial_ids = {e["event_id"] for e in events}
    by_event_id = {e["event_id"]: e for e in events}
    require(len(by_event_id) == len(events) and all(
        by_event_id[eid]["payload"].get("scenario_id") == result["scenario"]["scenario_id"]
        and by_event_id[eid]["action_id"] == result["scenario"]["action_id"]
        for result in stress["scenarios"] for eid in result["evidence_ids"]
    ))
    require(stress["source"] == "local_mock" and stress["plan_version"] in versions and
            all(e["source"] == "local_mock" and e["plan_version"] == stress["plan_version"] for e in events) and
            all(set(s["evidence_ids"]) <= trial_ids for s in stress["scenarios"]))
    recovery = one("recovery_decisions")
    require(recovery["plan_version"] == stress["plan_version"] and
            all(set(d["evidence_ids"]) <= trial_ids for d in recovery["decisions"]))
    timing = one("schedule")
    schedule = document(Schedule,timing["schedule"])
    require(schedule["plan_version"] in versions and schedule["basis"] == "estimated")
    metrics = one("metrics")
    require(metrics["source"] == "local_mock" and metrics["model_requests"] == len(receipts)
            and metrics["plan_attempts"] == len(plans) and metrics["execution_status"] == execution["status"]
            and metrics["tokens_used"] == sum(r["input_tokens"] + r["output_tokens"] for r in receipts))
    return {"practice_run_id":experiment, "title":"Reader mean absorbance", "provider":capture["provider"],
            "instrument_source":"local_mock", "spec":spec, "plans":plans, "origins":origins, "validations":validations,
            "model":model["model"], "receipts":receipts, "metrics":metrics, "stages":stages,
            "rehearsal":rehearsal, "execution":execution, "report":report, "stress":stress,
            "trial_events":events, "recovery":recovery["decisions"], "fault_verification":trials["scientific_verification"],
            "schedule":schedule, "makespans":timing["makespans"]}


def practice_router(root: Path):
    router = APIRouter(prefix="/api/practices", tags=["Recorded development practice"])

    def read():
        try:
            return load_practice(root)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise Problem(422,"invalid_recording","The published practice record failed validation.") from error

    @router.get("")
    def list_practices():
        record = read()
        return [{k:record[k] for k in ("practice_run_id","title","provider","instrument_source")}] if record else []

    @router.get("/{id}")
    def detail(id: str):
        record = read()
        if record is None or id != record["practice_run_id"]:
            raise Problem(404,"not_found","Unknown development practice recording.")
        return record

    return router
