"""Offline v1 A15 capture fixtures for a protocol with no registered independent reducer."""

import hashlib
import json
from copy import deepcopy

import pytest

from nightshift.controller._register import bind_verification
from nightshift.evidence import ArtifactArchive
from nightshift.verification import record_capture_verification, verify_capture, verify_platform_capture
from test_capture import capture, with_replay

# Arbitrary public JSON exercises preservation; these fields have no scientific interpretation.
PUBLIC = {"arbitrary": [None, {"some text": "µ"}], "passed": True}


def snapshot(result=PUBLIC, *, state="COMPLETED", projection_only=False, observations=()):
    doc = capture(8, observations, result)
    doc["workflow_slug"] = "w99-fixture"
    doc["run_id"] = "local-job"
    doc["workflow_status"] = doc["timeline"][-1]["status"] = state
    doc["terminal_state"] = state if state in ("COMPLETED", "FAILED", "CANCELLED", "CRASHED") else None
    if projection_only:
        for row in doc["timeline"]:
            if row["kind"] == "reported_result":
                row["original_line"] = None
        doc["original_result_line"] = None
    return with_replay(doc)


def checks(report):
    return {entry["check"]: entry for entry in report["checks"]}


@pytest.mark.parametrize("with_observation", [True, False])
def test_complete_object_is_reported_without_a_scientific_verdict(with_observation):
    observations = [{"kind": "operator_barcode", "barcode": "fixture"}] if with_observation else []
    doc = snapshot(observations=observations)
    # An incoming verdict, even alongside public observations, cannot replace a calculation.
    doc["scientific_verdict"] = "passed"
    original = deepcopy(doc)
    report = verify_capture(doc, expected_platform_run_id=doc["platform_run_id"])
    findings = checks(report)
    assert report["scope"] == "capture_integrity"
    assert report["workflow_status"] == report["terminal_state"] == "COMPLETED"
    assert report["scientific_verdict"] == "unverified" and report["assay_passed"] is None
    assert report["reported_result"] == PUBLIC and report["recomputed"] == {}
    assert findings["scientific_calculation"]["verdict"] == "unverified"
    assert findings["scientific_calculation"]["event_ids"] == []
    ids = {e["kind"]: e["event_id"] for e in doc["events"]}
    for check, kind in (
        ("capture.receipt", "remote_identity"),
        ("capture.state", "run_state"),
        ("capture.result", "reported_result"),
    ):
        assert findings[check]["verdict"] == "passed"
        assert findings[check]["event_ids"] == [ids[kind]]
    if with_observation:
        assert findings["capture.observations"]["event_ids"] == [ids["operator_barcode"]]
    else:
        assert "capture.observations" not in findings
    canonical = verify_platform_capture(doc)
    assert canonical.run_status == "completed" and canonical.verification == "unverified"
    assert canonical.result == PUBLIC and canonical.evidence_by_requirement == {}
    basis = json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    assert report["capture_sha256"] == hashlib.sha256(basis).hexdigest()
    assert doc == original


@pytest.mark.parametrize("state", ["RUNNING", "AWAITING_INPUT", "PAUSED", "QUEUED", "SCHEDULED", "PENDING"])
@pytest.mark.parametrize("result", [None, PUBLIC])
def test_nonterminal_snapshot(state, result):
    doc = snapshot(result, state=state)
    report = verify_capture(doc)
    assert report["workflow_status"] == state and report["terminal_state"] is None
    assert report["experiment_result"] is None and report["scientific_verdict"] == "unverified"
    assert report["reported_result"] == result
    assert checks(report)["capture.result"]["verdict"] == ("unverified" if result is None else "passed")
    with pytest.raises(ValueError, match="terminal export"):
        verify_platform_capture(doc)


@pytest.mark.parametrize(
    ("state", "wire_status"),
    [
        ("COMPLETED", "completed"),
        ("FAILED", "failed"),
        ("CRASHED", "failed"),
        ("CANCELLED", "stopped"),
    ],
)
@pytest.mark.parametrize(("public", "partial"), [(None, False), ({}, True), ({"arbitrary": None}, True), ({}, False)])
def test_missing_partial_and_empty_result(state, wire_status, public, partial):
    doc = snapshot(public, state=state, projection_only=partial)
    report = verify_capture(doc)
    assert report["reported_result"] == public and report["scientific_verdict"] == "unverified"
    assert report["experiment_result"]["run_status"] == wire_status
    assert report["experiment_result"]["result"] == ({} if public is None else public)
    finding = checks(report)["capture.result"]
    assert finding["verdict"] == ("unverified" if public is None or partial else "passed")
    assert len(finding["event_ids"]) == (0 if public is None else 1)
    if partial:
        assert "projection" in finding["reason"]


def test_distinct_result_logs_fail_capture_check_only():
    doc = capture(
        8, [{"kind": "reported_result", "result": {}, "original_line": "RESULT {}", "log_id": "first"}], PUBLIC
    )
    doc = with_replay(doc)
    report = verify_capture(doc)
    assert report["scientific_verdict"] == report["experiment_result"]["verification"] == "unverified"
    finding = checks(report)["capture.result"]
    assert finding["verdict"] == "failed"
    assert finding["event_ids"] == [e["event_id"] for e in doc["events"] if e["kind"] == "reported_result"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("run_id", "another-local-run"),
        ("controller_run_id", "another-job"),
        ("plan_version", "other-plan"),
        ("source", "local_mock"),
        ("terminal_state", "CANCELLED"),
        ("reported_result", {"arbitrary": False}),
        ("result_sequence", 101),
        ("original_result_line", "RESULT {}"),
    ],
)
def test_contradictory_capture_is_rejected(field, value):
    with pytest.raises(ValueError):
        verify_capture(snapshot() | {field: value})


@pytest.mark.parametrize("field", ["run_id", "source", "plan_version", "event_id", "kind", "device_id"])
def test_mixed_or_relabelled_event_identity(field):
    doc = snapshot()
    doc["events"][1][field] = doc["events"][0]["event_id"] if field == "event_id" else "other"
    with pytest.raises(ValueError):
        verify_capture(doc)


@pytest.mark.parametrize("field", ["platform_run_id", "sdk_run_id", "experiment_id", "plan_version"])
def test_even_matching_projections_cannot_rebind_declared_identity(field):
    doc = capture(8, [], PUBLIC)
    doc["timeline"][0][field] = "other"
    with pytest.raises(ValueError):
        verify_capture(with_replay(doc))


def test_archive_rejects_wrong_expected_remote_and_keeps_distinct_snapshots(tmp_path):
    archive = ArtifactArchive(tmp_path)
    doc = snapshot()
    with pytest.raises(ValueError, match="expected platform run"):
        record_capture_verification(doc, archive, expected_platform_run_id="other-remote")
    assert list(archive.read(doc["platform_run_id"])) == []
    a = record_capture_verification(doc, archive, expected_platform_run_id=doc["platform_run_id"])
    b = record_capture_verification(snapshot({"some other field": 0}), archive)
    assert a["receipt"]["sha256"] != b["receipt"]["sha256"]
    assert a["report"]["capture_sha256"] != b["report"]["capture_sha256"]
    assert [entry["report"]["scientific_verdict"] for _, entry in archive.read(doc["platform_run_id"])] == [
        "unverified",
        "unverified",
    ]
    doc_before = deepcopy(doc)
    bind_verification(doc, verify_platform_capture(doc))
    assert doc == doc_before


def test_timeline_only_keeps_sequences_and_omits_wire_report():
    doc = capture(8, [], PUBLIC)
    report = verify_capture(doc)
    assert report["experiment_result"] is None
    finding = checks(report)["capture.result"]
    assert finding["evidence_sequences"] == [doc["result_sequence"]] and finding["event_ids"] == []
    assert report["scientific_verdict"] == "unverified"


@pytest.mark.parametrize("field", ["controller_run_id", "experiment_id", "plan_version"])
def test_missing_replay_identity_fails_cleanly_even_while_running(field):
    doc = snapshot(state="RUNNING")
    del doc[field]
    with pytest.raises(ValueError, match="identity"):
        verify_capture(doc)


@pytest.mark.parametrize("line", [False, 'RESULT {"x":0,"x":1}', "RESULT []", 'RESULT {"x":true}'])
def test_invalid_original_is_rejected_even_when_both_projections_repeat_it(line):
    doc = capture(8, [], {"x": 1})
    row = next(r for r in doc["timeline"] if r["kind"] == "reported_result")
    doc["original_result_line"] = row["original_line"] = line
    with pytest.raises(ValueError):
        verify_capture(with_replay(doc))


def test_cli_preserves_unknown_result_and_run_binding(tmp_path, monkeypatch, capsys):
    import sys

    from nightshift.verification import __main__

    doc = snapshot({"arbitrary": 0})
    path = tmp_path / "offline.json"
    path.write_text(json.dumps(doc))
    monkeypatch.setattr(
        sys, "argv", ["verify", str(path), "--expected-platform-run-id", doc["platform_run_id"], "--experiment-result"]
    )
    __main__.main()
    assert json.loads(capsys.readouterr().out) == verify_capture(doc)["experiment_result"]
