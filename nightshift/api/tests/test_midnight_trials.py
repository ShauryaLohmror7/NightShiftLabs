from fastapi.testclient import TestClient

from nightshift.api.app import create_app
from nightshift.midnight.plan import build_plan, extract_spec, protocol_digest, protocol_text
from nightshift.storage import SQLiteStore


def test_workflow_fault_injection_is_saved_without_creating_a_run(tmp_path):
    store = SQLiteStore(tmp_path / "test.sqlite3")
    try:
        with TestClient(create_app(store=store), base_url="http://127.0.0.1:8100") as client:
            response = client.post("/api/experiments", json={"protocol_text": protocol_text(), "mode": "local_mock"})
            exp = "/api/experiments/" + response.json()["experiment_id"]
            planned = client.post(exp + "/plan", json={})
            assert planned.status_code == 201, planned.text
            version = planned.json()["plan_version"]
            endpoint = exp + "/midnight-express/missing-h11"
            params = {"plan_version": version}
            assert client.get(endpoint, params=params).json() is None
            receipt = client.post(endpoint, json=params)
            assert receipt.status_code == 201, receipt.text
            row = receipt.json()
            assert client.get(endpoint, params=params).json() == row
            assert row["experiment_id"] == response.json()["experiment_id"] and row["plan_version"] == version
            report = row["result"]
            assert report["source"] == "local_mock" and report["protocol_sha256"] == protocol_digest()
            scenario, = report["scenarios"]
            assert scenario["outcome"] == "passed"
            before, fault, observed = row["events"]
            assert [e["event_id"] for e in row["events"]] == scenario["evidence_ids"]
            assert all(e["source"] == "local_mock" and e["run_id"] == report["trial_id"]
                       and e["plan_version"] == version for e in row["events"])
            assert [e["sequence"] for e in row["events"]] == [1, 2, 3]
            assert before["payload"]["readings"] == {"A2": 0.004, "H11": 0.004}
            assert fault["payload"]["readings"] == {"A2": 0.004}
            decision = observed["payload"]
            assert decision["status"] == "attention_required" and "H11" in decision["reason"]
            assert decision["classification"] is decision["final_station"] is decision["mean_od"] is None
            assert client.get(exp + f"/evaluations/{row['evaluation_id']}/events").json() == row["events"]
            again = client.post(endpoint, json=params).json()
            assert again["evaluation_id"] != row["evaluation_id"]
            assert again["result"]["trial_id"] != report["trial_id"]
            assert not store.list_runs(row["experiment_id"])
            assert client.post(endpoint, json={"plan_version": "wrong"}).status_code == 409
            assert client.post(endpoint, json={**params, "mode": "platform"}).status_code == 422

            other = client.post("/api/experiments", json={"protocol_text": protocol_text()+" altered", "mode":"local_mock"})
            wrong = "/api/experiments/" + other.json()["experiment_id"] + "/midnight-express/missing-h11"
            assert client.post(wrong, json=params).status_code == 409
    finally:
        store.close()


def test_rejects_relabelled_actual_plan(tmp_path):
    store = SQLiteStore(tmp_path / "test.sqlite3")
    try:
        text = protocol_text()
        store.create_experiment("relabelled", text, "local_mock")
        spec = extract_spec("relabelled", text)
        store.save_spec(spec)
        expected = build_plan(spec)
        changed = expected.model_copy(update={"reason": "unrelated graph reusing the canonical version"})
        store.append_plan(changed)
        with TestClient(create_app(store=store), base_url="http://127.0.0.1:8100") as client:
            path = "/api/experiments/relabelled/midnight-express/missing-h11"
            assert client.post(path, json={"plan_version": expected.plan_version}).status_code == 409
            assert store.list_evaluations("relabelled") == []
    finally:
        store.close()
