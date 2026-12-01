"""Answer a test browser request using B02, temporary SQLite, and local fixture services."""

import json
import sys

from fastapi.testclient import TestClient

from nightshift.api.app import create_app
from nightshift.api.foundation import CONTRACT_ROOT
from nightshift.api.services import Services
from nightshift.contracts import ExperimentSpec, Schedule, WorkflowPlan


def fixture(model):
    return model.model_validate_json((CONTRACT_ROOT / "fixtures" / f"{model.__name__}.json").read_bytes())


def extract(experiment_id, protocol_text):
    spec = fixture(ExperimentSpec)
    assert protocol_text == spec.protocol_text
    return spec.model_copy(update={"experiment_id": experiment_id})


def plan(spec, previous, reason):
    return fixture(WorkflowPlan).model_copy(update={"experiment_id": spec.experiment_id})


def schedule(spec, revision):
    assert spec.experiment_id == revision.experiment_id
    return fixture(Schedule)


if __name__ == "__main__":
    method, path, body = json.load(sys.stdin)
    services = Services(extract_spec=extract, plan=plan, schedule=schedule)
    with TestClient(create_app(db_path=sys.argv[1], services=services), base_url="http://127.0.0.1:8100") as client:
        response = client.request(method, path, json=body)
        print(json.dumps({"body": response.json(), "status": response.status_code}))
