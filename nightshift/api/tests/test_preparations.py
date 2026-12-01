import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from nightshift.api.app import create_app
from nightshift.api import preparations

BASE = "http://127.0.0.1:8100"
KEY = {"Idempotency-Key": "practice-only"}


def experiment(client, text, mode="local_mock"):
    response = client.post("/api/experiments", json={"mode": mode, "protocol_text": text})
    assert response.status_code == 201
    return "/api/experiments/" + response.json()["experiment_id"]


def test_rehearsal_exercises_real_runner_with_independent_versions_and_verifiable_report(tmp_path, monkeypatch):
    cfg = {"db_path": tmp_path / "bench.sqlite", "preparation_root": tmp_path / "jobs"}
    secret = "PRIVATE-TRANSPORT-VALUE-FOR-ISOLATION-TEST"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    raw = Path(preparations.STATE).with_name("reader-mean.txt").read_text()
    with TestClient(create_app(**cfg), base_url=BASE) as client:
        exp = experiment(client, raw)
        url = exp + "/agent-preparations"
        other = experiment(client, raw)
        # Issue concurrent identical requests. The receipt precedes worker launch.
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: client.post(url, headers=KEY), range(2)))
        assert all(r.status_code == 202 for r in responses)
        assert responses[0].json() == responses[1].json()
        token = responses[0].json()
        assert token["source"] == "local_mock"
        for _ in range(250):
            history = client.get(url).json()
            assert len(history) == 1
            if history[0]["status"] != "running":
                break
            time.sleep(.1)
        result = history[0]
        assert result["status"] == "completed" and result["stage"] == "REPORT", result
        assert (result["plan_attempts"], result["repairs"]) == (2, 1)
        assert len(result["versions"]) == 2 and result["report"]["plan_version"] == result["versions"][-1]
        assert result["report"]["source"] == "local_mock" and result["report"]["verification"] == "passed"
        assert set(result["report"]["result"]["readings"]) == {"A2", "H11"}
        assert result["report"]["result"]["mean"] == .00485
        assert client.get(exp + "/versions").json() == {"versions": []}
        assert client.get(other + "/agent-preparations").json() == []
        assert all(a["source"] != "openai" and len(a["sha256"]) == 64 for a in result["artifacts"])
        assert [p["sequence"] for p in result["checkpoints"]] == sorted(p["sequence"] for p in result["checkpoints"])
        assert "VALIDATE" in [p["stage"] for p in result["checkpoints"]]
        serialized = json.dumps(result)
        assert secret not in serialized and str(tmp_path) not in serialized and "protocol_path" not in serialized
        assert not any(secret.encode() in p.read_bytes() for p in (tmp_path / "jobs").rglob("*") if p.is_file())

    with TestClient(create_app(**cfg), base_url=BASE) as client:
        with patch.object(preparations, "launch", side_effect=AssertionError("restarted with existing receipt")):
            assert client.post(url, headers=KEY).json() == token
        assert client.get(url).json()[0] == result
        entry = result["artifacts"][-1]["sha256"]
        obj = next((tmp_path / "jobs").rglob(entry + ".json"))
        obj.write_text('{"tampering":true}')
        damaged = client.get(url).json()[0]
        assert damaged["status"] == "invalid_evidence" and damaged["report"] is None and not damaged["artifacts"]


def test_interrupted_reservations_cannot_restart_and_platform_input_cannot_launch(tmp_path):
    cfg = {"db_path": tmp_path / "bench.sqlite", "preparation_root": tmp_path / "jobs"}
    with TestClient(create_app(**cfg), base_url=BASE) as client:
        live = experiment(client, "Wait for local observation.", "platform") + "/agent-preparations"
        with patch.object(preparations, "launch") as start:
            assert client.post(live, headers=KEY).status_code == 403
            assert client.get(live).json() == []
            start.assert_not_called()
        exp = experiment(client, "Clarify this text.") + "/agent-preparations"
        assert client.post(exp).status_code == 422
        with patch.object(preparations, "launch") as lost:
            data = client.post(exp, headers=KEY).json()
            lost.assert_called_once()
        assert client.get(exp).json()[0]["status"] == "interrupted"
    with TestClient(create_app(**cfg), base_url=BASE) as client:
        with patch.object(preparations, "launch") as retried:
            assert client.post(exp, headers=KEY).json() == data
            retried.assert_not_called()


def test_explicit_worker_environment_excludes_service_secrets(tmp_path, monkeypatch):
    tmp_path.mkdir(exist_ok=True)
    monkeypatch.setenv("CLIENT_SECRET", "fixture-controller-value")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-provider-value")
    with preparations.worker_lock(tmp_path) as lock, patch.object(preparations.subprocess, "Popen") as start:
        preparations.launch(tmp_path, lock)
    kwargs = start.call_args.kwargs
    assert "CLIENT_SECRET" not in kwargs["env"] and "OPENAI_API_KEY" not in kwargs["env"]
    assert kwargs["env"]["DEVICE_SET"] == "sim-1"
    assert start.call_args.args[0][:3] == [preparations.sys.executable, "-m", "nightshift.api.preparations"]
