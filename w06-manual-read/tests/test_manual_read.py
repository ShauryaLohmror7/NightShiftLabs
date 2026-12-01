"""Run the installed entrypoint and SDK bodies with local reader and pause boundaries."""

import json
from collections import deque
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from shared import devices
from shared.steps.reader import _helpers
from shared.utils import operator_input
from w06_manual_read import __main__, phase_01_request, phase_02_read, phase_03_cleanup, workflow


RESULT_KEYS = {
    "protocol", "plate", "initials", "read_mode", "wavelength_nm", "readings",
    "mean", "operator_steps", "spill", "carrier", "carrier_retracted",
}


def request(mode="full plate", lid=True):
    return {"barcode": "TEST-Ω-42", "initials": "QK", "read_mode": mode, "lid_removed": lid}


def unload(removed=True, spill=False):
    return {"plate_removed": removed, "spill": spill}


@pytest.fixture
def lab(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVICE_SET", "sim-7")
    monkeypatch.setitem(devices._cache, "devices", [("Infinite 200 Pro - Sim 7", ["local-reader"])])
    # Preserve the SDK workflow/phase/step wrappers. Bypass Prefect's server submission.
    monkeypatch.setattr(__main__, "manual_read_flow", workflow.manual_read_flow.fn)
    for name in ("phase_request", "phase_read", "phase_cleanup"):
        monkeypatch.setattr(workflow, name, getattr(workflow, name).fn)
    for module, names in [(phase_02_read, ["extend_carrier", "retract_carrier", "read_absorbance"]),
                          (phase_03_cleanup, ["extend_carrier", "retract_carrier"])]:
        for name in names:
            monkeypatch.setattr(module, name, getattr(module, name).fn)

    events, answers, pauses, movements, messages = [], deque(), [], [], []
    extended = False

    async def pause(*, wait_for_input, timeout):
        start = datetime.now(UTC)
        data = answers.popleft()
        assert set(data) == set(wait_for_input.model_fields)
        answer = wait_for_input(**data)
        pauses.append((start, datetime.now(UTC), wait_for_input._description, data))
        events.append(wait_for_input.__name__)
        return answer

    async def extend():
        nonlocal extended
        assert not extended
        extended = True
        events.append("extend")
        movements.append(datetime.now(UTC))

    async def retract():
        nonlocal extended
        assert extended
        extended = False
        events.append("retract")
        movements.append(datetime.now(UTC))

    async def measure(*, wavelength, reference_wavelength, bandwidth, flashes, settle_time, plate_layout, wells):
        assert not extended
        assert (wavelength, reference_wavelength, bandwidth, flashes, settle_time, plate_layout) == (492, 0, 10, 10, 0, "96")
        events.append("read")
        ids = list(reversed(wells))
        return {"Wavelength": 492, "Bandwidth": 10, "WellIds": ids, "Absorbances": [float(int(w[1:])) for w in ids]}

    reader = SimpleNamespace(
        carrier_controller=SimpleNamespace(extend=extend, retract=retract),
        measurement_controller=SimpleNamespace(read_absorbance=measure),
    )
    client = MagicMock()
    client.__aenter__.return_value = client
    client.get_service = AsyncMock(side_effect={"local-reader": reader}.__getitem__)
    monkeypatch.setattr(_helpers, "Client", lambda: client)
    monkeypatch.setattr(operator_input, "pause_flow_run", pause)
    monkeypatch.setattr(workflow, "get_logger", lambda: SimpleNamespace(info=messages.append))

    def run(*responses):
        answers.extend(responses)
        __main__.main()
        assert not answers
        result, = [json.loads(message[7:]) for message in messages if message.startswith("RESULT ")]
        assert set(result) == (RESULT_KEYS | {"stopped"} if "stopped" in result else RESULT_KEYS)
        assert result["protocol"] == "L5" and result["wavelength_nm"] == 492
        assert result["plate"] == responses[0]["barcode"] and result["initials"] == responses[0]["initials"]
        assert result["read_mode"] == responses[0]["read_mode"]
        assert len(pauses) == len(result["operator_steps"])
        for event, (entered, exited, description, data) in zip(result["operator_steps"], pauses, strict=True):
            assert description
            assert set(event) == {"step", "asked_at", "answered_at", "answer"}
            asked, answered = map(datetime.fromisoformat, (event["asked_at"], event["answered_at"]))
            assert asked.utcoffset() == answered.utcoffset() == timedelta(0)
            assert asked <= entered <= exited <= answered
            assert event["answer"] == data
        for event, returned in zip(result["carrier"], movements, strict=True):
            assert set(event) == {"action", "at"}
            at = datetime.fromisoformat(event["at"])
            assert at.utcoffset() == timedelta(0) and returned <= at <= datetime.now(UTC)
        assert result["carrier_retracted"] is (not extended)
        return result

    return SimpleNamespace(run=run, events=events, pauses=pauses, messages=messages, answers=answers)


def test_scripted_spill_and_half_plate(lab):
    result = lab.run(request("columns 1-6", lid=False), {"lid_removed": True}, {"confirmed": True},
                     unload(spill=True), {"cleaned": True})
    assert lab.events == [
        "ReadRequest", "LidCheck", "extend", "OperatorConfirmation", "retract", "read", "extend", "UnloadCheck",
        "CleanCheck", "retract",
    ]
    assert [s["step"] for s in result["operator_steps"]] == ["read request", "lid", "load plate", "unload plate", "cleaned"]
    assert [c["action"] for c in result["carrier"]] == ["extend", "retract", "extend", "retract"]
    assert "Take the lid off" in lab.pauses[1][2]
    assert "well A1 at the back left" in lab.pauses[2][2]
    assert all(term in lab.pauses[4][2] for term in ["70 % ethanol", "lint-free tissue", "dry"])
    assert result["spill"] is True and result["mean"] == 3.5 and "stopped" not in result
    assert result["readings"] == {f"{row}{col}": col for row in "ABCDEFGH" for col in range(1, 7)}


def test_lid_stop_does_not_move_or_read(lab):
    result = lab.run(request(lid=False), {"lid_removed": False}, {"lid_removed": False})
    assert lab.events == ["ReadRequest", "LidCheck", "LidCheck"]
    assert [s["step"] for s in result["operator_steps"]] == ["read request", "lid", "lid"]
    assert result["stopped"] == "lid" and result["carrier"] == [] and result["readings"] == {}
    assert result["mean"] is None and result["spill"] is None


def test_full_plate_without_spill(lab):
    result = lab.run(request(), {"confirmed": True}, unload())
    assert result["readings"] == {f"{row}{col}": col for row in "ABCDEFGH" for col in range(1, 13)}
    assert result["mean"] == 6.5 and result["spill"] is False
    assert [s["step"] for s in result["operator_steps"]] == ["read request", "load plate", "unload plate"]


def test_last_allowed_answers_and_spill_persists(lab):
    result = lab.run(request(lid=False), {"lid_removed": False}, {"lid_removed": True}, {"confirmed": True},
                     unload(False, True), unload(False), unload(), {"cleaned": False}, {"cleaned": False},
                     {"cleaned": True})
    assert result["spill"] and result["carrier_retracted"] and "stopped" not in result
    assert [s["step"] for s in result["operator_steps"]] == (
        ["read request", "lid", "lid", "load plate"] + ["unload plate"] * 3 + ["cleaned"] * 3
    )


@pytest.mark.parametrize(("responses", "last_event", "error"), [
    ([{"confirmed": False}], "OperatorConfirmation", "loading"),
    ([{"confirmed": True}, *[unload(False)] * 3], "UnloadCheck", "Plate removal"),
    ([{"confirmed": True}, unload(spill=True), *[{"cleaned": False}] * 3], "CleanCheck", "Cleaning"),
])
def test_unconfirmed_handoff_keeps_carrier_extended(lab, responses, last_event, error):
    with pytest.raises(RuntimeError, match=error):
        lab.run(request(), *responses)
    assert not lab.answers and lab.events[-1] == last_event
    assert [e for e in lab.events if e in ("extend", "retract")][-1] == "extend"
    assert not any(m.startswith("RESULT ") for m in lab.messages)


def test_dropdown_values_and_invalid_input():
    schema = phase_01_request.ReadRequest.model_json_schema()
    assert schema["properties"]["read_mode"]["enum"] == ["full plate", "columns 1-6"]
    with pytest.raises(ValidationError):
        phase_01_request.ReadRequest(**request("half plate"))
