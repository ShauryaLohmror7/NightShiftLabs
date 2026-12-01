import pytest
from nightshift.controller import observe as observer


def test_server_assigned_names_require_matching_start_receipt_and_workflow(monkeypatch):
    record = dict(id="returned-id", name="[team] Hello World-Run#1", status="RUNNING", workflowId="verified-workflow")
    class Api:
        def get(self, path):
            return record
    monkeypatch.setattr(observer.run, "display_name", lambda slug: "[team] Hello World")
    monkeypatch.setattr(observer.run, "find_workflow", lambda api, name: "verified-workflow")
    monkeypatch.setattr(observer.run, "logs_after", lambda *args: [])
    assert observer.observe(Api(), "returned-id", "local-id", "slug", "started")["verified_workflow"]
    with pytest.raises(ValueError):
        observer.observe(Api(), "returned-id", "local-id", "slug")
    record["workflowId"] = "other-workflow"
    with pytest.raises(ValueError):
        observer.observe(Api(), "returned-id", "local-id", "slug", "started")
