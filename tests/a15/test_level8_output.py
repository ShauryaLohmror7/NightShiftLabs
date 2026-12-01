"""Neutral offline RESULT fixtures. No Level 8 assay is assumed."""

import json
import sqlite3

import pytest
from nightshift.contracts import ExperimentResult
from nightshift.controller import export
from nightshift.platform.levels import load_capture
from test_export import JOB, REMOTE, Records


@pytest.fixture
def unseen(tmp_path):
    records = Records(tmp_path)
    records.set_level(8)
    slug = "w09-unseen"
    (tmp_path / "w02-test").rename(tmp_path / slug)
    manifest = tmp_path / slug / "pyproject.toml"
    manifest.write_text(manifest.read_text().replace("w02-test", slug))
    with sqlite3.connect(records.db) as db:
        db.execute("UPDATE controller_jobs SET slug=? WHERE id=?", (slug, JOB))
    records.observed()
    return records


def obj(properties, **more):
    return {"type": "object", "properties": properties, **more}


def review_file(records, schema, **changes):
    spec = {
        "schema_version": "1",
        "workflow_slug": "w09-unseen",
        "experiment_id": "test-experiment",
        "controller_run_id": JOB,
        "platform_run_id": REMOTE,
        "plan_version": "v1",
        "team_name": "test-team",
        "device_set": "sim-2",
        "schema": schema,
        **changes,
    }
    path = records.root / "offline-review.json"
    path.write_text(json.dumps(spec))
    return path


def emit(records, result, line=None):
    records.event(
        "reported_result",
        {
            "log_id": "result-log",
            "logged_at": "2026-12-01T11:00:00+01:00",
            "result": result,
            "message": line if line is not None else "RESULT " + json.dumps(result),
        },
    )


def publish(records, spec, **kwargs):
    return export.export_run(records.db, JOB, root=records.root, level8_output_spec=spec, **kwargs)


@pytest.mark.parametrize("with_review", [False, True])
def test_follow_sanitized_live_and_terminal(unseen, monkeypatch, capsys, with_review):
    spec = review_file(unseen, obj({"quantity": {"type": "number"}}))
    path = unseen.root / "evidence/platform/level-8" / (REMOTE + ".json")
    monkeypatch.setattr(export, "ROOT", unseen.root)
    polls = []

    def advance(_):
        capture = load_capture(path, 8)
        polls.append(capture["status"])
        assert capture["status"] == "running"
        if len(polls) == 1:
            unseen.event("reader_measurement", {"log_id": "read-log", "readings": {"A1": 0.125}})
            emit(unseen, {"quantity": 0, "extras": "WITHHELD-TEXT", "access_token": "WITHHELD-VALUE"})
            # A running exporter keeps its reviewed specification even if the file is replaced.
            review_file(unseen, obj({"extras": {"type": "string"}}))
        elif len(polls) == 2:
            assert capture["events"][-2]["payload"]["readings"] == {"A1": 0.125}
            assert capture["reported_result"] == ({"quantity": 0} if with_review else None)
            assert capture["timeline"][-1]["logged_at"] == "2026-12-01T10:00:00Z"
            unseen.event("COMPLETED", {"end_time": "2026-12-01T10:00:30Z"})
        else:
            pytest.fail("polled after terminal")

    monkeypatch.setattr(export.time, "sleep", advance)
    options = ["--level8-output-spec", str(spec)] if with_review else []
    assert export.main([JOB, "--follow", "--db", str(unseen.db), *options]) == 0
    stream = capsys.readouterr().out
    capture = load_capture(path, 8)
    assert capture["events"] == [json.loads(line) for line in stream.splitlines()]
    assert capture["reported_result"] == ({"quantity": 0} if with_review else None)
    assert capture["original_result_line"] is None and capture["verification"] == "unverified"
    assert capture["terminal_state"] == "COMPLETED" and capture["end_time"] == "2026-12-01T10:00:30Z"
    assert (capture["platform_run_id"], capture["controller_run_id"], capture["team_name"], capture["device_set"]) == (
        REMOTE,
        JOB,
        "test-team",
        "sim-2",
    )
    receipt = capture["events"][-2]
    assert receipt["payload"]["log_id"] == "result-log"
    assert receipt["payload"]["controller_sequence"] == capture["result_sequence"]
    for private in ("WITHHELD", "extras", "access_token"):
        assert private not in stream and private not in path.read_text()


def test_enrich_existing_terminal_receipt_preserving_history_and_exact_line(unseen):
    line = r'RESULT { "group" : [ {"tag":"\u03b1","value":-0.0}, {"tag":"B","value":null} ], "ok":false }'
    result = json.loads(line[7:])
    emit(unseen, result, line)
    unseen.event("COMPLETED")
    path = unseen.publish()
    before = load_capture(path, 8)
    assert before["reported_result"] is before["original_result_line"] is None
    item = obj(
        {"tag": {"type": "string", "enum": ["α", "B"]}, "value": {"type": ["number", "null"]}},
        required=["tag", "value"],
        additionalProperties=False,
    )
    spec = review_file(unseen, obj({"group": {"type": "array", "items": item}, "ok": {"type": "boolean"}}))
    publish(unseen, spec)
    after = load_capture(path, 8)
    assert before["result_sequence"] == after["result_sequence"]
    assert [r["event_id"] for r in before["events"]] == [r["event_id"] for r in after["events"]]
    assert after["reported_result"] == result and after["original_result_line"] == line
    assert after["timeline"][-2]["original_line"] == after["events"][-2]["payload"]["original_line"] == line
    assert after["verification"] == "unverified"
    digest = json.loads(path.read_bytes())["level8_output_spec_sha256"]
    assert len(digest) == 64
    snapshot = path.read_bytes(), path.stat().st_mtime_ns
    spec.write_text(json.dumps(json.loads(spec.read_bytes()), indent=2, sort_keys=True))
    publish(unseen, spec)
    for replacement in (None, review_file(unseen, obj({"ok": {"type": "boolean"}}))):
        with pytest.raises(export.ExportError, match="pinned"):
            publish(unseen, replacement)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == snapshot


def test_nested_privacy_types_and_index_protection(unseen):
    private = "PRIVATE-NOTE"
    unseen.event("resume_intent", {"form_id": "a", "answers": {"note": private}})
    text = {"type": "string"}
    schema = obj(
        {
            "flag": {"type": "boolean"},
            "note": text,
            "rows": {"type": "array", "items": obj({"n": {"type": "integer"}, "tag": text})},
            "tuple": {"type": "array", "items": {"type": "number"}},
            "servicePrivateKey": text,
            "credentials": obj({"value": text}),
            "nestedPasswordField": text,
            "header": text,
            "embedded": text,
            "at": {"type": "string", "format": "date-time"},
            "choice": {"type": "string", "enum": ["selected"]},
            "partial": {"type": "null"},
        }
    )
    result = {
        "flag": 0,
        "note": "from " + private,
        "rows": [{"n": 1, "tag": "Bearer SAMPLE"}, {"n": 2, "tag": "A"}],
        "tuple": [1, False, 3],
        "nestedPasswordField": "DISALLOWED",
        "servicePrivateKey": "DISALLOWED",
        "credentials": {"value": "DISALLOWED"},
        "header": "secret=DISALLOWED",
        "embedded": '{"extra":"DISALLOWED"}',
        "at": "2026-12-01",
        "choice": "unlisted",
        "partial": None,
    }
    emit(unseen, result)
    unseen.event("FAILED")
    path = publish(unseen, review_file(unseen, schema))
    capture = load_capture(path, 8)
    assert capture["reported_result"] == {"rows": [{"n": 1}, {"n": 2, "tag": "A"}], "partial": None}
    assert capture["original_result_line"] is None and capture["terminal_state"] == "FAILED"
    for hidden in (private, "SAMPLE", "DISALLOWED", "unlisted", "nestedPasswordField", "servicePrivateKey"):
        assert hidden not in path.read_text()


@pytest.mark.parametrize(
    ("line", "required"),
    [
        ('RESULT {"n":0,"n":1}', []),
        ('RESULT {"n":true}', []),
        ('RESULT {"n":1}', ["missing"]),
        ('RESULT {"n":1,"unreviewed":"PRIVATE"}', []),
    ],
)
def test_exact_line_requires_complete_typed_match(unseen, line, required):
    emit(unseen, {"n": 1}, line)
    spec = review_file(unseen, obj({"n": {"type": "integer"}, "missing": {"type": "null"}}, required=required))
    path = publish(unseen, spec)
    body = load_capture(path, 8)
    assert body["reported_result"] == {"n": 1} and body["original_result_line"] is None
    assert "PRIVATE" not in path.read_text()


@pytest.mark.parametrize(
    "key",
    [
        "team_name",
        "device_set",
        "experiment_id",
        "plan_version",
        "controller_run_id",
        "platform_run_id",
        "workflow_slug",
        "schema_version",
    ],
)
def test_spec_must_match_exact_authenticated_scope_and_version(unseen, key):
    path = unseen.publish()
    before = path.read_bytes()
    spec = review_file(unseen, obj({}), **{key: "mismatch"})
    with pytest.raises(export.ExportError):
        publish(unseen, spec)
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object", "$ref": "external"},
        obj({}, additionalProperties=True),
        obj({"item": {"type": "array"}}),
        obj({}, required=["unspecified"]),
        obj({"x": {"type": ["null", "unrestricted"]}}),
        obj({"x": {"type": "string", "pattern": ".*"}}),
    ],
)
def test_reject_ambiguous_or_open_ended_review(unseen, schema):
    spec = review_file(unseen, schema)
    with pytest.raises(export.ExportError, match="output specification"):
        publish(unseen, spec)
    assert not (unseen.root / "evidence").exists()


def test_duplicate_declaration_and_level_isolation(tmp_path):
    known = Records(tmp_path)
    known.observed()
    spec = review_file(known, obj({}))
    with pytest.raises(export.ExportError, match="assignment"):
        publish(known, spec)
    spec.write_text(spec.read_text().replace('"properties": {}', '"properties": {}, "properties": {}'))
    with pytest.raises(export.ExportError, match="output specification"):
        publish(known, spec)
    assert "level8_output_spec_sha256" not in json.loads(known.publish().read_bytes())


def test_partial_review_cannot_verify(unseen):
    unseen.event("reader_measurement", {"log_id": "read", "readings": {"A1": 0.125}})
    emit(unseen, {"n": 1, "extra": False})
    unseen.event("COMPLETED")
    spec = review_file(unseen, obj({"n": {"type": "integer"}}))
    path = publish(unseen, spec)
    before = path.read_bytes()
    report = ExperimentResult(
        experiment_id="test-experiment",
        run_id=JOB,
        plan_version="v1",
        source="platform",
        run_status="completed",
        verification="passed",
        result={"n": 1},
        evidence_by_requirement={"fixture": ("test-3",)},
    )
    with pytest.raises(export.ExportError, match="entire reviewed"):
        publish(unseen, spec, verification=report)
    assert path.read_bytes() == before


def test_complete_review_accepts_independent_verification_and_preserves_it_on_reconnect(unseen):
    unseen.event("reader_measurement", {"log_id": "read", "readings": {"A1": 0.125}})
    result = {"n": 1}
    emit(unseen, result)
    unseen.event("COMPLETED")
    spec = review_file(unseen, obj({"n": {"type": "integer"}}, required=["n"]))
    report = ExperimentResult(
        experiment_id="test-experiment",
        run_id=JOB,
        plan_version="v1",
        source="platform",
        run_status="completed",
        verification="passed",
        result=result,
        evidence_by_requirement={"fixture": ("test-3",)},
    )
    path = publish(unseen, spec, verification=report)
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert load_capture(path, 8)["verification"] == "passed"
    assert (
        list(export.follow_run(unseen.db, JOB, root=unseen.root, level8_output_spec=spec))
        == load_capture(path, 8)["events"]
    )
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
