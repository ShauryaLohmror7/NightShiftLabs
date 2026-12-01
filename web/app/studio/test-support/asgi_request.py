"""Serve one local HTTP adapter request against the component test's SQLite database."""

import json
import sys

from fastapi.testclient import TestClient

from nightshift.api.app import create_app
from nightshift.api.foundation import CONTRACT_ROOT
from nightshift.api.services import Services
from nightshift.contracts import ExperimentSpec, WorkflowPlan


def fixture(model):
    path = CONTRACT_ROOT / "fixtures" / f"{model.__name__}.json"
    return model.model_validate_json(path.read_bytes())


def extract(experiment_id, protocol_text):
    spec = fixture(ExperimentSpec)
    assert protocol_text == spec.protocol_text
    return spec.model_copy(update={"experiment_id": experiment_id})


def plan(spec, previous, reason):
    assert previous is None and reason is None
    return fixture(WorkflowPlan).model_copy(update={"experiment_id": spec.experiment_id})


if __name__ == "__main__":
    method, path, body, db_path = json.load(sys.stdin)
    services = Services(extract_spec=extract, plan=plan)
    with TestClient(create_app(db_path=db_path, services=services), base_url="http://127.0.0.1:8100") as client:
        response = client.request(method, path, json=body)
        print(json.dumps({"status": response.status_code, "body": response.json()}))
