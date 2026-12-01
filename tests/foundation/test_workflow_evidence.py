import json
from unittest.mock import Mock

import pytest

from shared.utils import evidence


def test_interrupted_operation_records_no_completion(monkeypatch):
    logger = Mock()
    monkeypatch.setattr(evidence, "get_logger", lambda: logger)
    with pytest.raises(RuntimeError):
        with evidence.observe_operation("fixture-reader", "extend"):
            raise RuntimeError("private diagnostic detail")
    messages = [c.args[0] for c in logger.info.call_args_list]
    assert all(m.startswith(evidence.PREFIX) for m in messages)
    events = [json.loads(m[len(evidence.PREFIX):]) for m in messages]
    assert [e["kind"] for e in events] == ["instrument.operation.started", "instrument.operation.interrupted"]
    assert events[1]["payload"]["duration_s"] >= 0
    assert "private diagnostic detail" not in messages[1]


def test_observation_preserves_recorded_time_and_identity(monkeypatch):
    logger = Mock()
    monkeypatch.setattr(evidence, "get_logger", lambda: logger)
    evidence.emit_event("plate.location.observed", action_id="move-1", device_id="robot", plate_id="p1",
                        timestamp="2026-12-01T10:01:00Z", payload={"from":"IN_1", "to":"READER"})
    record = json.loads(logger.info.call_args.args[0][len(evidence.PREFIX):])
    assert record["timestamp"] == "2026-12-01T10:01:00Z"
    assert record["plate_id"] == "p1"
    assert record["payload"]["to"] == "READER"
    assert "source" not in record
