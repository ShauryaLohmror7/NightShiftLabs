"""Recover the W06 workflow-clock audit on the same terminal job using only offline data."""

import json

import pytest
from nightshift.controller import Controller
from nightshift.controller import _manual_read as manual
from nightshift.controller import _structured as wire
from nightshift.controller.observe import observe
from nightshift.platform.levels import load_capture
from nightshift.verification._capture_inputs import capture_timeline, replay_ids
from test_export import JOB, REMOTE, Records

ASKED = "2026-12-01T10:00:01.123456+00:00"
ANSWERED = "2026-12-01T10:00:02.654321+00:00"
RETURNED = "2026-12-01T10:00:03.111111+00:00"
LOGGED = "2026-12-01T10:05:00Z"


def operator(step, answer, asked=ASKED, answered=ANSWERED):
    return "MANUAL_READ_OPERATOR " + json.dumps(dict(step=step, answer=answer, asked_at=asked, answered_at=answered))


def test_refresh_preexisting_terminal_receipt(tmp_path):
    fixtures = Records(tmp_path)
    fixtures.set_level(5)
    (tmp_path / "w02-test").rename(tmp_path / manual.SLUG)
    manifest = tmp_path / manual.SLUG / "pyproject.toml"
    manifest.write_text(manifest.read_text().replace("w02-test", manual.SLUG))
    fixtures.db.unlink()
    result_log = {"id": "existing-result", "at": LOGGED, "message": 'RESULT {"protocol":"L5","plate":"fixture-plate"}'}
    lines = [{"id": result_log["id"], "loggedAt": LOGGED, "message": result_log["message"]}]

    class Transport:
        source = "platform"
        assignment = ("fixture", "sim-2")

        def get(self, path, **_):
            if path == f"/runs/{REMOTE}/logs":
                return {"data": lines, "pagination": {"totalCount": len(lines)}}
            assert path == f"/runs/{REMOTE}"
            return {"id": REMOTE, "name": JOB, "status": "COMPLETED"}

        def observe(self, remote, local, slug):
            return observe(self, remote, local, slug, device_set=self.assignment[1])

    queue = Controller(fixtures.db, Transport(), lambda *_: None)
    with queue._db() as db:
        db.execute(
            "INSERT INTO controller_jobs VALUES(?,?,?,?,?,'completed','COMPLETED',?,NULL,NULL)",
            (JOB, "fixture", "v1", manual.SLUG, "fixture", REMOTE),
        )
        job = queue._job(db, JOB)
        queue._event(db, job, "started", {"platform_run_id": REMOTE})
        for form_id, answer in [("load-form", {"confirmed": True}), ("clean-form", {"cleaned": False})]:
            form = dict(
                form_id=form_id,
                prompt="Fixture prompt",
                fields_schema={"properties": {k: {"type": "boolean"} for k in answer}},
            )
            queue._event(db, job, "PAUSED", {"pending_form": form})
            queue._event(db, job, "resume_intent", {"form_id": form_id, "answers": answer})
            queue._event(db, job, "resumed", {"form_id": form_id})
        queue._record_logs(db, job, [result_log])
        queue._event(db, job, "COMPLETED", {})
    original_events = queue.events(JOB)
    path = fixtures.publish()
    before = json.loads(path.read_text())
    assert before["terminal_state"] == "COMPLETED"
    assert not any(e["kind"].startswith("manual_read.") for e in before["events"])

    messages = [
        "MANUAL_READ_CARRIER " + json.dumps({"action": "retract", "at": RETURNED, "note": "withhold this comment"}),
        operator("load plate", {"confirmed": True, "private": "withhold this comment"}),
        operator("cleaned", {"cleaned": True}),  # disagrees with the accepted decision
        operator(
            "read request",
            {"barcode": "unconfirmed-text", "initials": "XY", "lid_removed": True, "read_mode": "full plate"},
        ),
        "MANUAL_READ_CARRIER " + json.dumps({"action": "extend", "at": "yesterday"}),
    ]
    lines.extend({"id": f"audit-{i}", "loggedAt": LOGGED, "message": m} for i, m in enumerate(messages))
    assert queue.refresh(JOB)["status"] == "completed"
    refreshed = queue.events(JOB)
    assert refreshed[: len(original_events)] == original_events
    assert len(refreshed) == len(original_events) + 4
    assert not any("withhold this comment" in e.model_dump_json() for e in refreshed)
    assert fixtures.publish() == path
    published = path.read_bytes()
    queue.refresh(JOB)
    assert queue.events(JOB) == refreshed and fixtures.publish().read_bytes() == published
    capture = json.loads(published)
    assert b"unconfirmed-text" not in published and b"withhold this comment" not in published
    assert capture["original_result_line"] == before["original_result_line"] == result_log["message"]
    assert capture["result_sequence"] == before["result_sequence"]
    assert capture["platform_run_id"] == REMOTE and capture["scientific_verdict"] == "unverified"
    assert load_capture(path, 5)["events"] == capture["events"]
    replay_ids(capture, capture_timeline(capture))
    carriers = [e for e in capture["events"] if e["kind"] == manual.CARRIER]
    assert len(carriers) == 1 and carriers[0]["payload"]["action"] == "retract"
    assert carriers[0]["payload"]["at"] == RETURNED
    assert carriers[0]["timestamp"] == RETURNED.replace("+00:00", "Z")
    assert carriers[0]["device_id"] is None
    operators = {e["payload"]["step"]: e for e in capture["events"] if e["kind"] == manual.OPERATOR}
    load = operators["load plate"]
    assert load["timestamp"] == ANSWERED.replace("+00:00", "Z")
    payload = load["payload"]
    assert (payload["asked_at"], payload["answered_at"], payload["logged_at"]) == (ASKED, ANSWERED, LOGGED)
    receipt = next(e for e in before["events"] if e["event_id"] == payload["accepted_event_id"])
    assert receipt["payload"]["form_id"] == payload["form_id"] == "load-form"
    assert receipt["payload"]["answers"] == payload["answer"] == {"confirmed": True}
    for step in ("cleaned", "read request"):
        assert not {"answer", "form_id", "accepted_event_id"}.intersection(operators[step]["payload"])


@pytest.mark.parametrize(
    "line",
    [
        operator("lid", {"lid_removed": 1}),
        operator("lid", {"lid_removed": True}, ANSWERED, ASKED),
        operator("load plate", {"confirmed": True}, ASKED, ANSWERED.replace("654321", "6543219")),
        operator("unknown", {}),
        operator(
            "read request",
            {"barcode": "Bearer sample", "initials": "QA", "read_mode": "full plate", "lid_removed": True},
        ),
        'MANUAL_READ_CARRIER {"action":"extend","action":"retract","at":"' + RETURNED + '"}',
        'MANUAL_READ_CARRIER {"action":"extend","at":"2026-12-01T10:00:00"}',
        'NIGHTSHIFT_EVENT {"kind":"manual_read.carrier","timestamp":"'
        + RETURNED
        + '","payload":{"at":"'
        + RETURNED
        + '","action":"extend"}}',
    ],
)
def test_invalid_or_unscoped_audit(line):
    parsed = wire.log_record(line, LOGGED, manual.SLUG)
    assert wire.observation(parsed, "sim-2", manual.SLUG) is None
    assert wire.observation(wire.log_record(line, LOGGED, "w02-test"), "sim-2", "w02-test") is None


def test_repeated_lid_responses_use_source_order_and_cannot_reuse_a_receipt():
    def link(clocks):
        rows = [
            {"kind": "operator_answer_accepted", "form_id": f"lid-{i}", "answers": {"lid_removed": False}}
            for i in range(2)
        ]
        rows.extend(
            {
                "kind": manual.OPERATOR,
                "step": "lid",
                "asked_at": at,
                "answered_at": at,
                "answer": {"lid_removed": False},
            }
            for at in clocks
        )
        events = [{"event_id": f"event-{i}", "payload": dict(r)} for i, r in enumerate(rows)]
        manual.link_receipts(rows, events)
        return [r.get("form_id") for r in rows[2:]]

    assert link([ANSWERED, ASKED]) == ["lid-1", "lid-0"]
    assert link([ASKED]) == [None]
    assert link([ASKED, ASKED]) == [None, None]
