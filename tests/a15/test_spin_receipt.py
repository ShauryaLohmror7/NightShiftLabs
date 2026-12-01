"""Public collector contract from w03-spin-down/tests/spin-receipt.md."""

import json
from copy import deepcopy

import pytest
from nightshift.controller import _structured as wire
from test_workflow_records import publish

SLUG = "w03-spin-down"
END = "2026-12-01T10:02:30.654321+00:00"


def receipt(recovered):
    sent = {
        "rcf_mode": True,
        "target_rcf": 1000,
        "target_speed": 2930,
        "radius": 104,
        "runtime": 29,
        "ramp": 9,
        "brake": 9,
        "brake_cutoff_speed": 50,
        "time_at_speed": True,
    }
    spin = {
        "started_at": "2026-12-01T10:02:01.123456+00:00",
        "ended_at": END,
        "settings": sent,
        "outcome": "standstill",
    }
    attempts = [spin]
    ack = None
    if recovered:
        refusal = {
            "started_at": "2026-12-01T10:01:00.000001+00:00",
            "ended_at": "2026-12-01T10:01:01.000002+00:00",
            "settings": {**sent, "runtime": 17},
            "outcome": "MaxCyclesPassedError",
        }
        ack = {"outcome": "returned", "at": "2026-12-01T10:01:04.000004+00:00"}
        attempts.insert(0, refusal)
    return {
        "kind": "hettich.spin.completed",
        "action_id": "spin-down",
        "device_id": "SBS 300 Robotic - Sim 2",
        "timestamp": END,
        "payload": {"attempts": attempts, "acknowledgement": ack},
    }


@pytest.mark.parametrize("recovered", [False, True])
def test_spin_receipt_and_result_are_independent(tmp_path, recovered):
    row = receipt(recovered)
    receipt_fields = deepcopy(row["payload"])
    row["payload"]["attempts"][0]["settings"]["notes"] = "private addition"
    # An inconsistent RESULT cannot change settings, the refusal count or the returned acknowledgement.
    reported = {"spin": {"runtime_s": 120, "max_cycles_acknowledged": not recovered}}
    capture = publish(tmp_path, SLUG, 2, [row, "RESULT " + json.dumps(reported)])
    (observed,) = [e for e in capture["events"] if e["kind"] == row["kind"]]
    assert observed["device_id"] == row["device_id"] and observed["action_id"] == "spin-down"
    assert observed["timestamp"] == END.replace("+00:00", "Z")
    assert {k: observed["payload"][k] for k in receipt_fields} == receipt_fields
    assert capture["reported_result"] == reported and capture["scientific_verdict"] == "unverified"


def test_separate_conflicting_log_ids_remain_separate(tmp_path):
    a, b = receipt(False), receipt(False)
    b["payload"]["attempts"][0]["settings"]["runtime"] = 43
    capture = publish(tmp_path, SLUG, 2, [a, b])
    observations = [e for e in capture["events"] if e["kind"] == a["kind"]]
    assert [e["payload"]["attempts"][0]["settings"]["runtime"] for e in observations] == [29, 43]
    assert len({e["payload"]["log_id"] for e in observations}) == 2


MISSING = object()


@pytest.mark.parametrize(
    ("path", "replacement"),
    [
        (("payload", "acknowledgement"), MISSING),
        (("payload", "acknowledgement", "outcome"), "granted"),
        (("payload", "attempts", 0, "outcome"), "standstill"),
        (("payload", "attempts", 1, "outcome"), "started"),
        (("timestamp",), "2026-12-01T10:02:01.123456+00:00"),
        (("payload", "acknowledgement", "at"), END),
        (("device_id",), "SBS 300 Robotic - Sim 3"),
        (("action_id",), "grant"),
        (("plate_id",), "P1"),
        (("payload", "attempts", 1, "settings", "runtime"), MISSING),
        (("payload", "attempts", 1, "settings", "runtime"), True),
        (("timestamp",), END.replace("654321", "6543219")),
        (("payload", "attempts", 0), MISSING),
        (("payload", "attempts", 0, "started_at"), END),
    ],
)
def test_conflicting_or_unsubstantiated_spin_is_not_a_completion(path, replacement):
    row = receipt(True)
    parent = row
    for key in path[:-1]:
        parent = parent[key]
    if replacement is MISSING:
        del parent[path[-1]]
    else:
        parent[path[-1]] = replacement
    assert wire.observation(row, "sim-2", SLUG) is None


def test_receipt_kind_is_scoped_to_reviewed_workflow():
    assert wire.observation(receipt(True), "sim-2", "w07-kinetic-read") is None
