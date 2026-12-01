"""Generate disposable CLI fixtures. Nothing under timed-runs/ is test output."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from timed_evidence import reconcile

ROOT = Path(__file__).resolve().parents[2]

FIRST = "2026-01-02T10:00:00Z"
RESPONSE = "2026-01-02T10:00:03Z"
END = "2026-01-02T10:01:00Z"


@pytest.fixture
def capture(tmp_path):
    level = tmp_path / "timed-runs/level-3"
    level.mkdir(parents=True)
    receipts = tmp_path / "controller"
    statuses = receipts / "statuses"
    statuses.mkdir(parents=True)
    counter = {"type": "token_count", "model": "fixture-model", "info": {
        "total_token_usage": {"total_tokens": 15}, "last_token_usage": {
            "input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 5, "reasoning_output_tokens": 1,
        },
    }}
    transcript = level / "transcript.jsonl"
    event = json.dumps({"timestamp": RESPONSE, "payload": counter})
    transcript.write_text(event + "\n" + event + "\n")  # repeated cumulative counter
    subprocess.run([sys.executable, ROOT / "scripts/codex_usage.py", transcript, "--level", "3",
                    "--owner", "fixture owner", "--timed-run-id", "second", "--out", level / "usage.json"], check=True)
    starts = []
    for run_id, status in (("first", "FAILED"), ("second", "COMPLETED")):
        starts.append(f"run {run_id} started (SCHEDULED). A run waits about 1 to 2 min before it starts.")
        (statuses / f"{run_id}.json").write_text(json.dumps({"id": run_id, "status": status, "endTime": END}))
    (receipts / "starts.log").write_text("\n".join([starts[0], *starts]) + "\n")
    return level, receipts


def test_official_export_matches_transcript_and_attempts(capture):
    level, receipts = capture
    run = subprocess.run(
        [sys.executable, Path(__file__).with_name("timed_evidence.py"), "--level", "3", "--timed-root", level.parent,
         "--receipts", receipts, "--codex", "--first-request", FIRST], check=True, capture_output=True, text=True,
    )
    summary = json.loads(run.stdout)
    assert summary == {
        "completed_run_id": "second", "observed_run_ids": ["first", "second"], "observed_attempts": 2,
        "attempts": [{"platform_run_id": rid, "status": state, "start_time_utc": None, "end_time_utc": END,
                      "duration_s": None} for rid, state in (("first", "FAILED"), ("second", "COMPLETED"))],
        "requests": 1, "input_plus_output_tokens": 15, "first_request_utc": FIRST, "end_time_utc": END, "elapsed_s": 60,
    }
    assert reconcile(level, receipts, 3)["elapsed_s"] is None


def test_observed_run_duration_is_independent_of_conversation_timer(capture):
    level, receipts = capture
    path = receipts / "statuses/first.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"startTime": RESPONSE}))
    report = reconcile(level, receipts, 3)
    assert report["attempts"][0]["duration_s"] == 57
    assert report["attempts"][1]["duration_s"] is None and report["elapsed_s"] is None


@pytest.mark.parametrize(("filename", "key", "value"), [
    ("usage.json", "timed_run_id", "unrelated"),
    ("usage.json", "level", True),
    ("usage.json", "requests", []),
    ("statuses/first.json", "status", "COMPLETED"),
    ("statuses/second.json", "status", "PAUSED"),
    ("statuses/second.json", "id", "unrelated"),
    ("statuses/first.json", "endTime", "2026-01-03T10:01:00Z"),
    ("statuses/second.json", "endTime", "2026-01-02T10:01:00"),
])
def test_bad_evidence_fails(capture, filename, key, value):
    level, receipts = capture
    path = (level if filename == "usage.json" else receipts) / filename
    data = json.loads(path.read_text())
    path.write_text(json.dumps(data | {key: value}))
    with pytest.raises(ValueError):
        reconcile(level, receipts, 3)


@pytest.mark.parametrize("filename", ["transcript.jsonl", "statuses/first.json", "starts.log"])
def test_missing_evidence_fails(capture, filename):
    level, receipts = capture
    ((level if filename == "transcript.jsonl" else receipts) / filename).unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        reconcile(level, receipts, 3)


def test_codex_mismatch_fails_cli(capture):
    level, receipts = capture
    data = json.loads((level / "usage.json").read_text())
    data["requests"][0]["input_tokens"] += 1
    (level / "usage.json").write_text(json.dumps(data))
    command = [sys.executable, Path(__file__).with_name("timed_evidence.py"), "--level", "3",
               "--timed-root", level.parent, "--receipts", receipts, "--codex"]
    run = subprocess.run(command, capture_output=True, text=True)
    assert run.returncode == 1
    assert "transcript and usage.json disagree" in run.stderr


def test_missing_raw_counters_fail_even_if_exporter_default_matches(capture):
    level, receipts = capture
    transcript = level / "transcript.jsonl"
    event = json.loads(transcript.read_text().splitlines()[0])
    del event["payload"]["info"]["last_token_usage"]["cached_input_tokens"]
    transcript.write_text(json.dumps(event) + "\n")
    usage = json.loads((level / "usage.json").read_text())
    usage["requests"][0]["cached_input_tokens"] = 0
    (level / "usage.json").write_text(json.dumps(usage))
    with pytest.raises(ValueError, match="missing observed"):
        reconcile(level, receipts, 3, codex=True)
