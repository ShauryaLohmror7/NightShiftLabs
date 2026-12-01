import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from nightshift.contracts import ExecutionEvent
from nightshift.events import local_event, parse_cursor, stream_events
from nightshift.events.fixture import fixture_events_after

CATALOG = Path(__file__).resolve().parents[3] / "contracts/v1"
AT = datetime(2026, 12, 1, tzinfo=UTC)


def example(sequence, run_id="run"):
    return local_event(
        run_id, "v1", sequence, record_id=str(sequence), timestamp=AT - timedelta(seconds=sequence),
        kind="action.started", payload={"description": "one\ntwo\n\nid: 9"}, action_id="transfer",
    )


def decode(frame):
    event_id, data, blank, terminator = frame.split("\n")
    assert blank == terminator == ""
    assert data.startswith("data: ")
    event = ExecutionEvent.model_validate_json(data.removeprefix("data: "))
    assert event_id == f"id: {event.sequence}"
    return event


@pytest.mark.asyncio
async def test_ui_fixture_is_canonical_and_resumes_at_end():
    [frame] = [f async for f in stream_events(fixture_events_after, "fixture-run", follow=False)]
    event = decode(frame)
    wire = json.loads(frame.splitlines()[1].removeprefix("data: "))
    schema = json.loads((CATALOG / "schema.json").read_bytes())
    Draft202012Validator({**schema, "$ref": "#/$defs/ExecutionEvent"}, format_checker=FormatChecker()).validate(wire)
    assert wire == json.loads((CATALOG / "fixtures/ExecutionEvent.json").read_bytes())
    assert event.source == "local_mock"
    assert [f async for f in stream_events(fixture_events_after, event.run_id, event.sequence, follow=False)] == []
    with pytest.raises(KeyError):
        await anext(stream_events(fixture_events_after, "unknown", follow=False))


@pytest.mark.asyncio
async def test_disconnect_resume_pages_and_live_appends_in_commit_order():
    rows = [example(1), example(2)]
    cursors = []

    def read(run_id, after):
        cursors.append(after)
        return [r for r in rows if r.run_id == run_id and r.sequence > after][:1]

    first = stream_events(read, "run")
    assert decode(await anext(first)) == rows[0]
    await first.aclose()
    assert cursors == [0]

    stream = stream_events(read, "run", parse_cursor("1"), poll_seconds=0.001, heartbeat_seconds=0.002)
    assert decode(await anext(stream)) == rows[1]
    assert await asyncio.wait_for(anext(stream), 1) == "event: heartbeat\ndata: {}\n\n"
    rows.append(example(3))
    assert decode(await asyncio.wait_for(anext(stream), 1)) == rows[2]
    await stream.aclose()

    replay = [decode(f) async for f in stream_events(read, "run", follow=False)]
    assert replay == rows  # All IDs, source, timestamps and payloads survive replay.


@pytest.mark.asyncio
async def test_duplicate_skipped_but_corrupt_pages_stop_before_offending_frame():
    one, two = example(1), example(2)

    def duplicated(run_id, after):
        return [r for r in (one, one, two) if r.run_id == run_id and r.sequence > after]

    assert [decode(f) async for f in stream_events(duplicated, "run", follow=False)] == [one, two]
    for invalid in (example(2, "foreign"), example(3), one.model_copy(update={"kind": "conflict"})):
        stream = stream_events(lambda run, after: (one, invalid), "run")
        assert decode(await anext(stream)) == one
        with pytest.raises(ValueError, match="non-contiguous"):
            await anext(stream)


@pytest.mark.parametrize(("header", "expected"), [(None, 0), ("0", 0), ("00012", 12), (str(2**53 - 1), 2**53 - 1)])
def test_resume_cursor(header, expected):
    assert parse_cursor(header) == expected


@pytest.mark.parametrize("header", ["", "-1", "+1", "1.0", " 1", "١", "1\n", str(2**53), "9" * 5000])
def test_bad_header(header):
    with pytest.raises(ValueError):
        parse_cursor(header)
