"""Feed A14's computed result through B04 and B02, entirely in-process."""

from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from nightshift.api.app import create_app
from nightshift.contracts import ExperimentResult, ExperimentSpec, WorkflowPlan
from nightshift.storage import SQLiteStore
from shared.library.science import wash_result

protocol = "Read the plate."
spec = ExperimentSpec(
    experiment_id="local-plate", protocol_text=protocol,
    requirements=({"requirement_id": "read", "source": {"quote": protocol, "start": 0, "end": len(protocol)}},),
    output_keys=("mean", "above_threshold", "readings", "passed"),
)
plan = WorkflowPlan(
    experiment_id=spec.experiment_id, plan_version="v1", reason="Local test",
    actions=({
        "action_id": "read", "kind": "device", "operation": "read",
        "resources": ("reader",), "requirement_ids": ("read",),
    },),
)
readings = {f"{row}{col}": 0.005 for row in "ABCDEFGH" for col in range(1, 13)}
readings["H12"] = 0.101
result = wash_result("LOCAL-PLATE", readings, 0.005, 492)

with TemporaryDirectory() as temp:
    store = SQLiteStore(Path(temp) / "reports.sqlite3")
    try:
        store.create_experiment(spec.experiment_id, protocol, "local_mock")
        store.save_spec(spec)
        store.append_plan(plan)
        run_id = "local-wash"
        store.create_run(run_id, spec.experiment_id, plan.plan_version, "local_mock", status="completed")
        store.save_report(ExperimentResult(
            experiment_id=spec.experiment_id, run_id=run_id, plan_version=plan.plan_version,
            source="local_mock", run_status="completed", verification="unverified",
            result=result, evidence_by_requirement={},
        ))
        with TestClient(create_app(store=store), base_url="http://127.0.0.1:8100") as client:
            response = client.get(f"/api/runs/{run_id}/report")
            response.raise_for_status()
            print(response.text)
    finally:
        store.close()
