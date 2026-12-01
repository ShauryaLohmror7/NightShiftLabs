from datetime import UTC, datetime, timedelta

import pytest

from nightshift.contracts import LabState
from nightshift.events import (
    local_event, mode_label, observation_connection, observed_state_event, platform_log_event, platform_status_event,
)

AT = datetime(2026, 12, 1, tzinfo=UTC)
SINCE = AT.isoformat()
ARGS = ("app-run", "revision", 1, "platform-run")


def test_log_repoll_preserves_identity_without_exporting_private_text_or_inferring_motion():
    row = {"id": "l1", "loggedAt": SINCE, "message": "Moving plate to the reader", "extra": "private"}
    event = platform_log_event(*ARGS, row)
    duplicate = platform_log_event("app-run", "revision", 2, "platform-run", row)
    assert event.event_id == duplicate.event_id
    assert (event.kind, event.timestamp, event.source, event.plate_id) == ("run.log", AT, "platform", None)
    assert event.payload == {"sdk_run_id": "platform-run", "log_id": "l1"}
    assert platform_log_event(*ARGS, row, public_message="Move requested").payload["message"] == "Move requested"
    assert platform_log_event(*ARGS, {**row, "id": "l2"}).event_id != event.event_id
    for message, kind in [("RESULT {}", "result.logged"), ("OPERATOR ACTION REQUIRED: confirm", "operator.prompt_logged")]:
        assert platform_log_event(*ARGS, {**row, "message": message}).kind == kind


def test_status_transition_identity_and_unknown_status():
    row = {"status": "AWAITING_INPUT", "statusSince": SINCE, "input": {"private": True}}
    first = platform_status_event(*ARGS, row)
    assert first.kind == "run.status" and first.source == "platform"
    assert first.payload == {"sdk_run_id": "platform-run", "platform_status": "AWAITING_INPUT",
                             "status": "awaiting_operator"}
    assert platform_status_event(*ARGS, {**row, "statusSince": "2026-12-01T01:00:00+01:00"}) == first
    later = platform_status_event(*ARGS, {**row, "statusSince": "2026-12-01T00:01:00Z"})
    assert later.event_id != first.event_id  # A second pause is a distinct transition.
    completed = platform_status_event(*ARGS, {**row, "status": "COMPLETED"})
    assert completed.payload["status"] == "completed" and completed.plate_id is None
    assert platform_status_event(*ARGS, {**row, "status": "FUTURE_STATE"}).payload["status"] is None
    with pytest.raises(ValueError, match="timezone"):
        platform_status_event(*ARGS, {**row, "statusSince": "2026-12-01T00:00:00"})


def test_local_completion_and_explicit_state_have_distinct_evidence():
    args = ("app-run", "revision", 1)
    event = local_event(*args, record_id="cmd", timestamp=AT, kind="action.completed",
                        plate_id="p", payload={"target": "reader"})
    assert event.source == "local_mock" and event.kind == "action.completed"
    assert event.payload == {"target": "reader"}
    with pytest.raises(ValueError, match="measured"):
        local_event(*args, record_id="cmd", timestamp=AT, kind="lab_state.observed", payload={})
    state = LabState(timestamp=AT, source="platform", connection="connected", evidence_ids=("observation",),
                     plate_locations={"p": None}, resource_states={})
    snapshot = observed_state_event(*args, record_id="snapshot", state=state)
    assert snapshot.kind == "lab_state.observed" and snapshot.source == state.source
    assert snapshot.payload == state.model_dump(mode="json")
    assert mode_label(snapshot.source, replay=True) == "REPLAY · PLATFORM SIMULATION"
    assert mode_label(event.source, replay=True) == "REPLAY · LOCAL MOCK"
    assert mode_label("replay", replay=True) == "REPLAY"
    with pytest.raises(ValueError, match="evidence"):
        observed_state_event(*args, record_id="unknown", state=state.model_copy(update={"evidence_ids": ()}))


def test_stale_boundary_uses_observation_time_and_preserves_explicit_loss():
    window = timedelta(seconds=30)
    state = LabState(timestamp=AT, source="platform", connection="connected", evidence_ids=("observed",),
                     plate_locations={}, resource_states={})
    assert observation_connection(state, now=AT, stale_after=window) == "connected"
    assert observation_connection(state, now=AT + window, stale_after=window) == "stale"
    assert observation_connection(state, now=AT - window, stale_after=window) == "stale"
    for status in ("stale", "disconnected"):
        lost = state.model_copy(update={"connection": status})
        assert observation_connection(lost, now=AT, stale_after=window) == status
