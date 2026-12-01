"""Harvest actual w06 workflow logs using in-memory pause, reader and clock boundaries."""

import asyncio
import inspect
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from nightshift.verification import verify_capture
from test_capture import accepted, capture, measured, with_replay

ROOT = Path(__file__).resolve().parents[2]
SLUG = "w06-manual-read"
LOG_TIME = "2026-12-01T22:00:00Z"


@pytest.fixture
def harvest(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / SLUG / "src"))
    from w06_manual_read import audit, phase_01_request, phase_02_read, phase_03_cleanup, workflow

    def run(*answers):
        observations, messages = [], []
        responses = iter(answers)
        start = datetime(2026, 12, 1, 10, 0, 0, 123456, UTC)
        ticks = iter((start + timedelta(seconds=i)).isoformat() for i in range(50))
        logger = SimpleNamespace(info=messages.append)
        monkeypatch.setattr(audit, "utc_now", lambda: next(ticks))
        monkeypatch.setattr(audit, "get_logger", lambda: logger)
        monkeypatch.setattr(workflow, "get_logger", lambda: logger)
        monkeypatch.setattr(workflow, "current_device_set", lambda: "sim-2")

        async def pause(prompt, form, **kwargs):
            answer = next(responses)
            observations.append(accepted(**answer))
            return form(**answer)

        async def read(reader, wells):
            values = {w: 0.125 if w == "A1" else 0.25 for w in wells}
            observations.append(measured(values))
            return values.copy()

        for module, name in ((phase_01_request, "phase_request"), (phase_02_read, "phase_read"),
                             (phase_03_cleanup, "phase_cleanup")):
            monkeypatch.setattr(workflow, name, inspect.unwrap(getattr(module, name).fn))
            monkeypatch.setattr(module, "ask_operator", pause)
        for module in (phase_02_read, phase_03_cleanup):
            for name in ("extend_carrier", "retract_carrier"):
                monkeypatch.setattr(module, name, AsyncMock())
        monkeypatch.setattr(phase_02_read, "read_absorbance", read)
        asyncio.run(inspect.unwrap(workflow.manual_read_flow.fn)())
        assert list(responses) == []
        line, = [line for line in messages if line.startswith("RESULT ")]
        return observations, [m for m in messages if m.startswith("MANUAL_READ_")], json.loads(line[7:])

    return run


REQUEST = dict(barcode="PB-01", initials="QA", read_mode="columns 1-6", lid_removed=False)
RESPONSES = (REQUEST, {"lid_removed": True}, {"confirmed": True},
             {"plate_removed": True, "spill": True}, {"cleaned": True})


def export_fixture(observations, logs, result):
    """Minimal allowlisted timeline/replay fixture; RESULT never supplies an observation."""
    records = []
    kinds = {"MANUAL_READ_OPERATOR": "manual_read.operator", "MANUAL_READ_CARRIER": "manual_read.carrier"}
    for i, line in enumerate(logs):
        prefix, payload = line.split(" ", 1)
        fields = json.loads(payload)
        for key in fields.keys() & {"asked_at", "answered_at", "at"}:
            fields[key] = fields[key].replace("+00:00", "Z")
        records.append(dict(kind=kinds[prefix], log_id=f"log-{i}", logged_at=LOG_TIME, **fields))
    # Late arrival is independent of the order of workflow boundaries.
    data = capture(5, observations + records[::-1], result)
    data["workflow_slug"] = SLUG
    return with_replay(data)


def test_manual_clocks_follow_emitted_observations(harvest):
    observations, logs, result = harvest(*RESPONSES)
    report = verify_capture(export_fixture(observations, logs, result))
    assert report["scientific_verdict"] == "passed"
    assert len(report["recomputed"]["readings"]) == 48
    assert report["recomputed"]["operator_steps"] == result["operator_steps"]
    assert report["recomputed"]["carrier"] == result["carrier"]
    refs = report["experiment_result"]["evidence_by_requirement"]
    assert len(refs["operator_steps"]) == 10 and len(refs["carrier"]) == 4


@pytest.mark.parametrize(("field", "index", "key"), [
    ("operator_steps", 3, "asked_at"), ("operator_steps", 4, "answered_at"), ("carrier", 2, "at"),
])
def test_one_microsecond_result_tamper_fails(harvest, field, index, key):
    observations, logs, result = harvest(*RESPONSES)
    actual = result[field][index][key]
    result[field][index][key] = (datetime.fromisoformat(actual) + timedelta(microseconds=1)).isoformat()
    report = verify_capture(export_fixture(observations, logs, result))
    assert report["scientific_verdict"] == "failed"
    assert report["recomputed"][field][index][key] == actual
    assert {c["check"] for c in report["checks"] if c["verdict"] == "failed"} == {field}


@pytest.mark.parametrize(("missing","field"), [("MANUAL_READ_OPERATOR","operator_steps"), ("MANUAL_READ_CARRIER","carrier")])
def test_missing_workflow_clock_is_not_filled_by_receipt_or_result(harvest, missing, field):
    observations, logs, result = harvest(*RESPONSES)
    logs.pop(next(i for i, line in enumerate(logs) if line.startswith(missing)))
    report = verify_capture(export_fixture(observations, logs, result))
    assert report["scientific_verdict"] == "unverified"
    assert any(c["check"] == field and c["verdict"] == "unverified" for c in report["checks"])


def test_lid_stop_with_a_logged_carrier_command_fails(harvest):
    observations, logs, result = harvest(REQUEST, {"lid_removed": False}, {"lid_removed": False})
    assert verify_capture(export_fixture(observations, logs, result))["scientific_verdict"] == "passed"
    _, normal_logs, _ = harvest(*RESPONSES)
    logs.append(next(line for line in normal_logs if line.startswith("MANUAL_READ_CARRIER")))
    assert verify_capture(export_fixture(observations, logs, result))["scientific_verdict"] == "failed"


def test_workflow_logs_through_controller_export(harvest, monkeypatch):
    """Drive the production collector and exporter with an in-memory event sink."""
    from unittest.mock import Mock

    from nightshift.contracts import ExecutionEvent
    from nightshift.controller import Controller, _structured, export

    observations, messages, result = harvest(*RESPONSES)
    job = dict(id="fixture-job", remote="fixture-run", experiment="fixture", version="v1", slug=SLUG)
    events = []

    def emit(kind, payload, timestamp=LOG_TIME, device_id=None):
        seq = len(events) + 1
        events.append(ExecutionEvent(event_id=f"fixture-{seq}", sequence=seq, kind=kind, source="platform",
                                     run_id=job["id"], plan_version="v1", timestamp=datetime.fromisoformat(timestamp),
                                     device_id=device_id, payload=payload))

    emit("started", {"platform_run_id": job["remote"]})
    for i, observation in enumerate(observations):
        if observation["kind"] == "instrument.measurement":
            emit("instrument.measurement", {k: observation[k] for k in ("wavelength_nm", "read_started_at", "readings")}
                 | {"log_id": "read-1"}, observation["timestamp"], observation["device_id"])
            continue
        answers = observation["answers"]
        form_id = f"form-{i}"
        properties = {k: {"type": "boolean" if isinstance(v, bool) else "string"} for k, v in answers.items()}
        form = dict(form_id=form_id, prompt="Fixture prompt", fields_schema={"properties": properties})
        emit("PAUSED", {"pending_form": form})
        emit("resume_intent", {"form_id": form_id, "answers": answers})
        emit("resumed", {"form_id": form_id})

    def collect(db, job, kind, payload, *, observation=None):
        when = observation["timestamp"] if observation else LOG_TIME
        emit(kind, payload, when, (observation or {}).get("device_id"))

    sink = SimpleNamespace(platform=SimpleNamespace(assignment=("fixture", "sim-2")), _event=collect)
    seen = Mock()
    seen.execute.return_value.rowcount = 1
    Controller._record_logs(sink, seen, job, [
        {"id": f"manual-{i}", "at": LOG_TIME, "message": line} for i, line in enumerate(messages)
    ])
    monkeypatch.setattr(export, "read_run", lambda *args: (job, "fixture", "sim-2", events[0], events[1:]))
    for tampered in (False, True):
        original_size = len(events)
        reported = deepcopy(result)
        if tampered:
            reported["carrier"][0]["at"] = LOG_TIME
        emit("reported_result", dict(result=reported, message="RESULT " + json.dumps(reported), log_id="result"))
        emit("COMPLETED", {})
        data = export.build_export(None, job["id"], ROOT)
        report = verify_capture(data)
        if "manual_read.operator" not in _structured.KINDS:
            # Older A15 release drops both prefixes. An existing RESULT cannot fill the gaps.
            assert report["scientific_verdict"] == "unverified"
            assert {c["check"] for c in report["checks"] if c["verdict"] == "unverified"} == {"operator_steps", "carrier"}
        else:
            assert report["scientific_verdict"] == ("failed" if tampered else "passed")
            assert report["recomputed"]["carrier"] == result["carrier"]
            assert report["recomputed"]["operator_steps"] == result["operator_steps"]
        del events[original_size:]


def test_changed_workflow_observation_defeats_unchanged_result(harvest):
    observations, messages, result = harvest(*RESPONSES)
    index = next(i for i, line in enumerate(messages) if line.startswith("MANUAL_READ_CARRIER"))
    _, payload = messages[index].split(" ", 1)
    event = json.loads(payload)
    event["at"] = (datetime.fromisoformat(event["at"]) + timedelta(microseconds=1)).isoformat()
    messages[index] = "MANUAL_READ_CARRIER " + json.dumps(event)
    report = verify_capture(export_fixture(observations, messages, result))
    assert report["scientific_verdict"] == "failed"
    assert report["recomputed"]["carrier"][0] == event


def test_workflow_answers_must_match_accepted_forms(harvest):
    observations, messages, result = harvest(*RESPONSES)
    observations[2]["answers"]["confirmed"] = False
    report = verify_capture(export_fixture(observations, messages, result))
    assert report["scientific_verdict"] == "failed"
    assert any(c["check"] == "operator_steps.answers" and c["verdict"] == "failed" for c in report["checks"])


def test_carrier_and_operator_handoffs_use_the_same_workflow_clock(harvest):
    observations, messages, result = harvest(*RESPONSES)
    index = next(i for i, line in enumerate(messages) if line.startswith("MANUAL_READ_CARRIER"))
    _, payload = messages[index].split(" ", 1)
    event = json.loads(payload)
    event["at"] = result["operator_steps"][0]["asked_at"]
    messages[index] = "MANUAL_READ_CARRIER " + json.dumps(event)
    result["carrier"][0] = event
    report = verify_capture(export_fixture(observations, messages, result))
    assert any(c["check"] == "carrier" and c["verdict"] == "failed" and "handoff" in c["reason"]
               for c in report["checks"])


def test_fractional_clock_tamper_cannot_round_to_a_match(harvest):
    observations, messages, result = harvest(*RESPONSES)
    result["operator_steps"][0]["asked_at"] = result["operator_steps"][0]["asked_at"].replace("123456+", "1234561+")
    report = verify_capture(export_fixture(observations, messages, result))
    assert report["scientific_verdict"] == "failed"
    assert report["recomputed"]["mean"] == pytest.approx((47 * 0.25 + 0.125) / 48)
