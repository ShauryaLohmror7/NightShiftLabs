"""Reconcile one timed conversation with the official CLI receipts supplied by A15."""

import argparse
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

START = re.compile(r"run ([A-Za-z0-9_-]+) started \([A-Z_]+\)\. A run waits about 1 to 2 min before it starts\.")
TERMINAL = {"FAILED", "CANCELLED", "CRASHED", "COMPLETED"}


def utc(value):
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("missing UTC timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("expected a UTC timestamp")
    return parsed


def read_usage(directory, level):
    usage = json.loads((directory / "usage.json").read_text())
    if type(usage["level"]) is not int or usage["level"] != level:
        raise ValueError("usage level differs from requested level")
    for key in ("model", "openai_key_owner", "timed_run_id"):
        if not isinstance(usage[key], str) or usage[key].strip() in {"", "unknown"}:
            raise ValueError(f"missing {key}")
    previous = utc(usage["started"])
    rows = usage["requests"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("usage has no request rows")
    total = 0
    for row in rows:
        at = utc(row["at"])
        if at < previous:
            raise ValueError("usage timestamps out of order")
        previous = at
        for key in ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_tokens"):
            if type(row[key]) is not int or row[key] < 0:
                raise ValueError(f"invalid {key}")
        if row["cached_input_tokens"] > row["input_tokens"] or row["reasoning_tokens"] > row["output_tokens"]:
            raise ValueError("detail token counts exceed parent counts")
        total += row["input_tokens"] + row["output_tokens"]
    transcripts = [p for p in directory.glob("transcript.*") if p.is_file() and p.stat().st_size]
    if len(transcripts) != 1:
        raise ValueError("expected one nonempty reviewed transcript")
    if transcripts[0].suffix.lower() not in {".json", ".jsonl", ".md"}:
        raise ValueError("expected a JSON, JSONL or Markdown transcript")
    return usage, total, transcripts[0]


def verify_codex_rows(usage, lines):
    # The official exporter defaults absent counters to zero. Verify the four
    # raw response counters before reporting any totals as observed.
    fields = {"input_tokens": "input_tokens", "cached_input_tokens": "cached_input_tokens",
              "output_tokens": "output_tokens", "reasoning_tokens": "reasoning_output_tokens"}
    previous_total = None
    model = None
    index = 0
    for line in lines:
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError("invalid Codex transcript record")
        payload = item.get("payload") or {}
        if not isinstance(payload, dict):
            raise ValueError("invalid Codex transcript payload")
        model = model or payload.get("model")
        if payload.get("type") != "token_count" or not payload.get("info"):
            continue
        info = payload["info"]
        total = (info.get("total_token_usage") or {}).get("total_tokens")
        if type(total) is not int:
            raise ValueError("Codex event missing cumulative token count")
        if total == previous_total:
            continue
        previous_total = total
        raw = info.get("last_token_usage") or {}
        if any(type(raw.get(key)) is not int for key in fields.values()):
            raise ValueError("Codex event missing observed response counters")
        row = {key: raw[source] for key, source in fields.items()}
        row["at"] = item.get("timestamp")
        if index >= len(usage["requests"]) or row != usage["requests"][index]:
            raise ValueError("Codex transcript and usage.json disagree")
        index += 1
    if index != len(usage["requests"]) or (model is not None and model != usage["model"]):
        raise ValueError("Codex transcript and usage.json disagree")


def reconcile(directory, receipts, level, *, codex=False, first_request=None):
    usage, total, transcript = read_usage(directory, level)
    if codex:
        with transcript.open(encoding="utf-8") as lines:
            verify_codex_rows(usage, lines)

    ids = []
    for line in (receipts / "starts.log").read_text().splitlines():
        match = START.fullmatch(line)
        if not match:
            raise ValueError("unexpected start receipt (use start without --follow)")
        if match[1] not in ids:
            ids.append(match[1])
    if not ids or ids[-1] != usage["timed_run_id"]:
        raise ValueError("final start receipt must identify the timed_run_id")
    if set(p.stem for p in (receipts / "statuses").glob("*.json")) != set(ids):
        raise ValueError("start receipts and status IDs disagree")

    start = utc(first_request) if first_request is not None else None
    previous_end = start
    attempts = []
    for run_id in ids:
        status = json.loads((receipts / "statuses" / f"{run_id}.json").read_text())
        if status["id"] != run_id or status["status"] not in TERMINAL:
            raise ValueError("missing matching terminal status")
        if (status["status"] == "COMPLETED") != (run_id == ids[-1]):
            raise ValueError("timed session must end at its first completion")
        for field in ("startTime", "endTime"):
            if status.get(field) is not None:
                observed = utc(status[field])
                if previous_end is not None and observed < previous_end:
                    raise ValueError("run timestamps disagree with serialized session order")
                previous_end = observed
        began, ended = status.get("startTime"), status.get("endTime")
        attempts.append({"platform_run_id": run_id, "status": status["status"],
                         "start_time_utc": began, "end_time_utc": ended,
                         "duration_s": (utc(ended) - utc(began)).total_seconds() if began and ended else None})
    end = utc(status["endTime"])
    # Both organizer loggers may stamp a response, later than request dispatch.
    # Only independently observed request-start evidence supports elapsed time.
    elapsed = None
    if start is not None:
        if start > utc(usage["requests"][0]["at"]):
            raise ValueError("first request start exceeds the response or completion")
        elapsed = (end - start).total_seconds()
    return {
        "completed_run_id": ids[-1], "observed_run_ids": ids, "observed_attempts": len(ids), "attempts": attempts,
        "requests": len(usage["requests"]), "input_plus_output_tokens": total,
        "end_time_utc": status["endTime"], "first_request_utc": first_request, "elapsed_s": elapsed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", required=True, type=int)
    parser.add_argument("--timed-root", type=Path, default=Path("timed-runs"))
    parser.add_argument("--receipts", required=True, type=Path)
    parser.add_argument("--codex", action="store_true", help="cross-check rows with the Codex transcript")
    parser.add_argument("--first-request", help="observed UTC instant of first model request dispatch")
    args = parser.parse_args()
    try:
        summary = reconcile(args.timed_root / f"level-{args.level}", args.receipts, args.level,
                            codex=args.codex, first_request=args.first_request)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"Evidence incomplete: {error}\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
