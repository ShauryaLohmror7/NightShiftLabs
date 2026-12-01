"""Socket-free smoke for the exact application started by the integrated browser suite."""

from fastapi.testclient import TestClient

from .mock_api import ExperimentSpec, fixture, mock_app


def test_revised_mock_stops_on_operator_answer_and_links_evidence(tmp_path):
    with TestClient(mock_app(tmp_path / "qa.sqlite3"), base_url="http://127.0.0.1:8100") as client:
        spec = fixture(ExperimentSpec)
        record = client.post("/api/experiments", json={"mode": "local_mock", "protocol_text": spec.protocol_text})
        assert record.status_code == 201
        exp = "/api/experiments/" + record.json()["experiment_id"]
        initial = client.post(exp + "/plan", json={}).json()
        version = {"plan_version": initial["plan_version"]}
        validation = client.post(exp + "/validate", json=version).json()
        assert validation["status"] == "blocked"
        original = client.post(exp + "/stress-test", json=version).json()["scenarios"][0]
        assert original["outcome"] == "blocked"
        revision = client.post(exp + "/plan", json={"parent_version": version["plan_version"],
                               "reason": validation["issues"][0]["remediation"]})
        assert revision.status_code == 201
        version = {"plan_version": revision.json()["plan_version"]}
        assert client.post(exp + "/validate", json=version).json()["status"] == "passed"
        revised = client.post(exp + "/stress-test", json=version).json()["scenarios"][0]
        assert revised["scenario"] == original["scenario"] and revised["outcome"] == "passed"
        receipt = client.post(exp + "/execute", headers={"Idempotency-Key": "start"}, json=version)
        assert receipt.status_code == 202
        run = "/api/runs/" + receipt.json()["run_id"]
        snapshot = client.get(run).json()
        assert (snapshot["source"], snapshot["status"]) == ("local_mock", "awaiting_operator")
        body = {"form_id": snapshot["pending_form"]["form_id"], "answers": {"empty": False}}
        result = client.post(run + "/operator-responses", json=body, headers={"Idempotency-Key": "answer"})
        assert result.status_code == 200 and result.json()["status"] == "stopped"
        report = client.get(run + "/report").json()
        assert report["source"] == "local_mock" and report["verification"] == "unverified"
        assert not report["result"] and len(report["evidence_by_requirement"][spec.requirements[0].requirement_id]) == 2
