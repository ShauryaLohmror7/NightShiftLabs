import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from nightshift.contracts import ExperimentSpec, WorkflowPlan
from nightshift.model_api import Budget, compose_protocol
from nightshift.model_api import _requests

PROTOCOL = "Retract the empty reader carrier.\r\nRESULT: closed."
ROOT = Path(__file__).resolve().parents[2]


def response(payload, index, **overrides):
    fields = dict(
        id=f"fixture-{index}",
        status="completed",
        model="fixture-response-model",
        output_text=json.dumps(payload),
        usage=SimpleNamespace(
            input_tokens=index * 10,
            output_tokens=index * 5,
            input_tokens_details=SimpleNamespace(cached_tokens=index),
            output_tokens_details=SimpleNamespace(reasoning_tokens=index),
        ),
    )
    return SimpleNamespace(**(fields | overrides))


def replies():
    return [
        response({"evidence": [], "questions": []}, 1),
        response(
            {
                "actions": [
                    {
                        "action_id": "close",
                        "kind": "device",
                        "operation": "carrier_controller.retract",
                        "resources": ["reader"],
                        "requirement_ids": ["r1", "r2"],
                        "expected_effects": {"output_keys": ["closed"]},
                    }
                ]
            },
            2,
        ),
    ]


def compose(**kwargs):
    return compose_protocol("check", PROTOCOL, model="caller-selected-model", device_set="sim-2", **kwargs)


@pytest.fixture(autouse=True)
def fixture_set(monkeypatch):
    monkeypatch.setenv("DEVICE_SET", "sim-2")


def test_actual_facades_create_review_candidate_and_trace_each_artifact():
    create = Mock(side_effect=replies())
    result = compose(create_response=create, budget=Budget(request_timeout=7, max_output_tokens=1500))
    assert result.status == "candidate", result.error
    assert (result.spec.protocol_text, result.protocol_sha256) == (
        PROTOCOL,
        hashlib.sha256(PROTOCOL.encode()).hexdigest(),
    )
    assert result.transport == "injected" and result.mode == "development" and result.stage == "planning"
    assert result.model == "caller-selected-model" and result.plan.experiment_id == result.spec.experiment_id == "check"
    assert isinstance(result.spec, ExperimentSpec) and isinstance(result.plan, WorkflowPlan)
    assert result.plan.actions[0].operation == "carrier_controller.retract"
    calls = [call.kwargs for call in create.call_args_list]
    assert all(c["model"] == result.model and c["store"] is False for c in calls)
    assert all(c["timeout"] == 7 and c["max_output_tokens"] == 1500 for c in calls)
    assert calls[0]["text"]["format"]["name"] == "protocol_evidence"
    payload = json.loads(calls[1]["input"])
    assert payload["spec"] == result.spec.model_dump(mode="json")
    assert all(c["device_set"] == "sim-2" for c in payload["capabilities"])
    assert all("not" not in c["parameters_schema"] for c in payload["capabilities"])
    data = json.dumps(payload["capabilities"], sort_keys=True, separators=(",", ":")).encode()
    assert result.catalog_sha256 == hashlib.sha256(data).hexdigest()
    assert [
        (r.stage, r.response_id, r.input_tokens, r.cached_input_tokens, r.output_tokens, r.reasoning_tokens)
        for r in result.requests
    ] == [("intake", "fixture-1", 10, 1, 5, 1), ("planning", "fixture-2", 20, 2, 10, 2)]


@pytest.mark.parametrize(
    ("budget", "count", "code"),
    [
        (Budget(max_requests=0), 0, "budget.requests"),
        (Budget(max_requests=1), 1, "budget.requests"),
        (Budget(max_tokens=10), 0, "budget.tokens"),
        (Budget(max_tokens=10000), 1, "budget.tokens"),
        (Budget(max_output_tokens=5), 0, "budget.tokens"),
    ],
)
def test_preflight_budgets(budget, count, code):
    create = Mock(side_effect=replies())
    result = compose(create_response=create, budget=budget)
    assert result.status == "blocked" and result.error.code == code
    assert len(result.requests) == create.call_count == count


def test_slow_response_is_accounted_and_blocks_second_request(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(_requests, "monotonic", lambda: now[0])

    def slow(**kwargs):
        assert kwargs["timeout"] == 2
        now[0] += 3
        return replies()[0]

    result = compose(create_response=slow, budget=Budget(wall_seconds=2, request_timeout=5))
    assert result.error.code == "budget.time" and result.requests[0].output_tokens == 5


def test_transport_error_never_echoes_request_or_claims_usage():
    exception = RuntimeError("sensitive request content")
    exception.status_code = 429
    result = compose(create_response=Mock(side_effect=exception))
    assert result.error.code == "model.transport" and "429" in result.error.message
    assert "sensitive request content" not in result.model_dump_json()
    assert len(result.requests) == 1 and result.requests[0].input_tokens is None


def test_missing_usage_is_unknown_and_reported_overrun_retained():
    reply = replies()[0]
    reply.usage.output_tokens = None
    result = compose(create_response=Mock(return_value=reply))
    assert result.error.code == "usage.missing"
    assert result.requests[0].input_tokens == 10 and result.requests[0].output_tokens is None
    reply.usage.output_tokens = 100000
    result = compose(create_response=Mock(return_value=reply))
    assert result.error.code == "budget.tokens" and result.requests[0].output_tokens == 100000


def test_ambiguous_intake_and_invalid_plan_keep_receipts():
    result = compose(create_response=Mock(return_value=response({"questions": ["Which plate?"], "evidence": []}, 1)))
    assert result.error.code == "intake.ambiguity" and result.spec.ambiguities == ("Which plate?",)
    assert result.plan is None and len(result.requests) == 1
    intake, plan = replies()
    plan.output_text = "<raw model reply>"
    result = compose(create_response=Mock(side_effect=[intake, plan]))
    assert result.error.code == "planning.proposal" and len(result.requests) == 2
    assert result.spec.protocol_text == PROTOCOL and "<raw model reply>" not in result.model_dump_json()


@pytest.mark.parametrize(
    ("kind", "operation", "resources"),
    [
        ("compute", "shell.exec", []),
        ("wait", "arbitrary.run", []),
        ("device", "pipette.transfer", ["reader"]),
        ("device", "carrier_controller.retract", ["reader", "foreign-reader"]),
    ],
)
def test_only_event_operations_can_be_returned(kind, operation, resources):
    receipt, proposed = replies()
    body = json.loads(proposed.output_text)
    body["actions"][0].update(kind=kind, operation=operation, resources=resources)
    if kind == "wait":
        body["actions"][0]["parameters"] = {"duration_s": 1}
    proposed.output_text = json.dumps(body)
    result = compose(create_response=Mock(side_effect=[receipt, proposed]))
    assert result.status == "blocked" and result.plan is None and len(result.requests) == 2


def test_opt_in_and_timed_mode_are_explicit():
    assert compose().error.code == "model.disabled"
    create = Mock()
    recorder = Mock()
    assert compose(create_response=create, timed_recorder=recorder).error.code == "usage.mode"
    assert compose(create_response=create, timed_recorder=recorder, mode="timed_run").error.code == "usage.mode"
    assert compose(use_openai=True, mode="timed_run").error.code == "usage.mode"
    create.assert_not_called()
    recorder.assert_not_called()


def test_server_client_and_timed_recorder_use_real_facades_with_fake_transport(monkeypatch):
    test_replies = replies()
    client = MagicMock()
    client.__enter__.return_value.responses.create.side_effect = test_replies
    factory = Mock(return_value=client)
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=factory))
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-fixture")
    recorder = Mock()
    result = compose(use_openai=True, timed_recorder=recorder, mode="timed_run", budget=Budget(request_timeout=3))
    assert result.status == "candidate" and result.mode == "timed_run"
    factory.assert_called_once_with(
        api_key="synthetic-fixture", base_url="https://api.openai.com/v1", timeout=3, max_retries=0
    )
    assert [c.args[0] for c in recorder.call_args_list] == test_replies
    assert "synthetic-fixture" not in result.model_dump_json()
    client.__exit__.assert_called_once()


def test_cli_preserves_file_bytes_and_is_off_by_default(tmp_path):
    protocol_file = tmp_path / "input.txt"
    protocol_file.write_bytes(PROTOCOL.encode())
    command = [
        sys.executable,
        str(ROOT / "scripts/nightshift-model.py"),
        str(protocol_file),
        "--model",
        "local",
        "--device-set",
        "sim-2",
        "--experiment-id",
        "demo",
    ]
    run = subprocess.run(command, capture_output=True, text=True, check=False)
    assert run.returncode == 2
    result = json.loads(run.stdout)
    assert result["error"]["code"] == "model.disabled" and result["requests"] == []
    assert result["protocol_sha256"] == hashlib.sha256(protocol_file.read_bytes()).hexdigest()


def test_planner_clarification_is_actionable_without_raw_http_payload():
    intake, _ = replies()
    missing = "Which position holds the plate?"
    result = compose(create_response=Mock(side_effect=[intake, response({"questions": [missing]}, 2)]))
    assert result.spec.protocol_text == PROTOCOL and result.plan is None
    assert result.error.issues[0].actual == [missing]
    assert len(result.requests) == 2


def test_wrong_assigned_set_rejected_before_provider(monkeypatch):
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    create = Mock()
    result = compose(create_response=create)
    assert result.error.code == "scope.device_set" and result.requests == ()
    create.assert_not_called()


def test_truthy_input_cannot_enable_provider():
    assert compose(use_openai="false").error.code == "model.disabled"


def test_cli_development_and_timed_receipts_use_separate_destinations(monkeypatch, tmp_path, capsys):
    import runpy

    main = runpy.run_path(str(ROOT / "scripts/nightshift-model.py"))["main"]
    monkeypatch.setitem(main.__globals__, "ROOT", tmp_path)
    protocol = tmp_path / "input.txt"
    protocol.write_bytes(PROTOCOL.encode())
    client = MagicMock()
    factory = Mock(return_value=client)
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=factory))
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-cli-fixture")
    args = [
        "nightshift-model.py",
        str(protocol),
        "--use-openai",
        "--model",
        "fixture",
        "--device-set",
        "sim-2",
        "--experiment-id",
        "trial",
    ]
    monkeypatch.setattr(sys, "argv", args)
    client.__enter__.return_value.responses.create.side_effect = replies()
    assert main() == 0
    candidate = json.loads(capsys.readouterr().out)
    assert candidate["mode"] == "development" and candidate["spec"]["protocol_text"] == PROTOCOL
    assert not (tmp_path / "timed-runs").exists()

    monkeypatch.setattr(sys, "argv", [*args, "--timed-level", "1", "--key-owner", "test-owner"])
    client.__enter__.return_value.responses.create.side_effect = replies()
    assert main() == 0
    candidate = json.loads(capsys.readouterr().out)
    assert candidate["mode"] == "timed_run"
    usage = tmp_path / "timed-runs/level-1/usage.json"
    assert [r["input_tokens"] for r in json.loads(usage.read_bytes())["requests"]] == [10, 20]
    previous = usage.read_bytes()
    monkeypatch.setattr(sys, "argv", [*args, "--timed-level", "1", "--key-owner", "different-owner"])
    assert main() == 2 and json.loads(capsys.readouterr().out)["error"]["code"] == "usage.conflict"
    assert usage.read_bytes() == previous and factory.call_count == 2
