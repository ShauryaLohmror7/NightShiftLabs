# /// script
# requires-python = ">=3.12"
# dependencies = ["openai>=2.41.1,<3", "pydantic>=2.12,<3", "jsonschema>=4.23,<5"]
# ///
"""Compose a review candidate from a UTF-8 protocol. Emit one JSON document to stdout."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "shared/src")]


def blocked(code, message):
    print(
        json.dumps({"status": "blocked", "stage": "setup", "error": {"code": code, "message": message}, "requests": []})
    )
    return 2


def main():
    from pydantic import ValidationError

    from nightshift.model_api import Budget, compose_protocol
    from scripts.usage_log import UsageLog

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--device-set", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--use-openai", action="store_true", help="Allow two budgeted server-side Responses stages.")
    parser.add_argument("--max-requests", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=96000)
    parser.add_argument("--max-output-tokens", type=int, default=12000)
    parser.add_argument("--wall-seconds", type=float, default=120)
    parser.add_argument("--request-timeout", type=float, default=45)
    parser.add_argument("--timed-level", type=int, choices=range(1, 9), help="Write organizer usage for a timed run.")
    parser.add_argument("--key-owner", help="Event key owner, required with --timed-level.")
    args = parser.parse_args()
    if bool(args.timed_level) != bool(args.key_owner and args.key_owner.strip()):
        return blocked("usage.mode", "Timed runs require both --timed-level and --key-owner.")
    try:
        # read_text() would normalize CRLF, changing source spans and the input digest.
        protocol = args.protocol.read_bytes().decode("utf-8")
    except (OSError, UnicodeError):
        return blocked("input.file", "Cannot read the specified file as UTF-8.")
    try:
        budget = Budget(
            max_requests=args.max_requests,
            max_tokens=args.max_tokens,
            max_output_tokens=args.max_output_tokens,
            wall_seconds=args.wall_seconds,
            request_timeout=args.request_timeout,
        )
    except ValidationError:
        return blocked("budget.invalid", "Invalid request, token or time limits.")
    recorder = None
    if args.timed_level and args.use_openai:
        try:
            path = ROOT / "timed-runs" / f"level-{args.timed_level}" / "usage.json"
            log = UsageLog(path, args.timed_level, args.model, args.key_owner)
            if (log.data["level"], log.data["model"], log.data["openai_key_owner"], log.data["timed_run_id"]) != (
                args.timed_level,
                args.model,
                args.key_owner,
                None,
            ) or not isinstance(log.data["requests"], list):
                return blocked("usage.conflict", "Timed-run log belongs to another or completed run.")
            recorder = log.record
        except (OSError, ValueError, KeyError, TypeError):
            return blocked("usage.invalid", "Cannot open the organizer timed-run log.")
    result = compose_protocol(
        args.experiment_id,
        protocol,
        device_set=args.device_set,
        model=args.model,
        use_openai=args.use_openai,
        budget=budget,
        timed_recorder=recorder,
        mode="timed_run" if args.timed_level else "development",
    )
    print(result.model_dump_json())
    return 0 if result.status == "candidate" else 2


if __name__ == "__main__":
    raise SystemExit(main())
