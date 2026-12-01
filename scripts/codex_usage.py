# /// script
# requires-python = ">=3.12"
# ///
"""Write usage.json (JUDGING.md, "usage.json") from a Codex CLI session log.

The Codex CLI writes one session log per conversation: ~/.codex/sessions/<year>/<month>/<day>/rollout-*.jsonl.
After each model request it logs a `token_count` event with the request's tokens (`last_token_usage`). This script
turns those events into the `requests` of usage.json.

    uv run scripts/codex_usage.py ~/.codex/sessions/2026/12/01/rollout-....jsonl \\
        --level 1 --owner "<the participant whose event key Codex used>" --timed-run-id <platform run ID> \\
        --out timed-runs/level-1/usage.json

Copy the session log too: it is the transcript (timed-runs/level-1/transcript.jsonl).
"""

import argparse
import json
from pathlib import Path


def requests_from_log(path: Path) -> tuple[str | None, list[dict]]:
    """(model, requests) from a Codex session log. A request counts once: when the session's total grows."""
    model, rows, last_total = None, [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = item.get("payload") or {}
        model = model or payload.get("model")
        if payload.get("type") != "token_count" or not payload.get("info"):
            continue
        info = payload["info"]
        total = (info.get("total_token_usage") or {}).get("total_tokens")
        if total is None or total == last_total:
            continue  # Codex can log the same count twice
        last_total = total
        last = info.get("last_token_usage") or {}
        rows.append(
            {
                "at": item.get("timestamp"),
                "input_tokens": last.get("input_tokens", 0),
                "cached_input_tokens": last.get("cached_input_tokens", 0),
                "output_tokens": last.get("output_tokens", 0),
                "reasoning_tokens": last.get("reasoning_output_tokens", 0),
            }
        )
    return model, rows


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("session_log", type=Path)
    p.add_argument("--level", type=int, required=True)
    p.add_argument("--owner", required=True, help="the participant whose event OpenAI key Codex used")
    p.add_argument("--timed-run-id", required=True, help="the platform run ID that ends the timed run")
    p.add_argument("--model", help="the model, if the log does not name it")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    model, rows = requests_from_log(a.session_log)
    if not rows:
        msg = f"No token_count events in {a.session_log}. Is it a Codex CLI session log?"
        raise SystemExit(msg)
    usage = {
        "level": a.level,
        "model": a.model or model or "unknown",
        "openai_key_owner": a.owner,
        "started": rows[0]["at"],
        "timed_run_id": a.timed_run_id,
        "requests": rows,
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(usage, indent=2))
    total = sum(r["input_tokens"] + r["output_tokens"] for r in rows)
    print(f"{a.out}: {len(rows)} requests, {total:,} tokens (input + output)")


if __name__ == "__main__":
    main()
