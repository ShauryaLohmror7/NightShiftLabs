"""Write usage.json for a timed run (JUDGING.md, "usage.json") from your agent's OpenAI responses.

Copy this file next to your agent, or import it from here. It has no dependencies.

    from usage_log import UsageLog

    log = UsageLog("timed-runs/level-1/usage.json", level=1, model="<model>", openai_key_owner="<name>")
    response = client.responses.create(...)   # every model request of the timed run
    log.record(response)                      # writes the file after each request
    ...
    log.finish(timed_run_id="<platform run ID>")

It reads the Responses API usage (`input_tokens`, `input_tokens_details.cached_tokens`, `output_tokens`,
`output_tokens_details.reasoning_tokens`) and the Chat Completions usage (`prompt_tokens`,
`prompt_tokens_details.cached_tokens`, `completion_tokens`, `completion_tokens_details.reasoning_tokens`).
`record()` also takes a plain dict with the usage fields.
"""

from __future__ import annotations

import datetime as dt
import json
import warnings
from pathlib import Path


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _get(obj, *path):
    for key in path:
        if obj is None:
            return None
        obj = obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)
    return obj


class UsageLog:
    def __init__(self, path: str | Path, level: int, model: str, openai_key_owner: str) -> None:
        self.path = Path(path)
        if self.path.is_file():  # the agent restarted during the timed run: continue the same file
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
            return
        self.data = {
            "level": level,
            "model": model,
            "openai_key_owner": openai_key_owner,
            "started": None,
            "timed_run_id": None,
            "requests": [],
        }

    def record(self, response) -> None:
        """Add one model request. `response` is an OpenAI response object, or its `usage` as a dict."""
        usage = _get(response, "usage") or response
        if _get(usage, "input_tokens") is None and _get(usage, "prompt_tokens") is None:
            warnings.warn(
                "UsageLog.record: the response has no usage. For a streamed response, ask the API for usage "
                "(stream_options={'include_usage': True}) and record the final chunk.",
                stacklevel=2,
            )
        row = {
            "at": _now(),
            "input_tokens": _get(usage, "input_tokens") or _get(usage, "prompt_tokens") or 0,
            "cached_input_tokens": _get(usage, "input_tokens_details", "cached_tokens")
            or _get(usage, "prompt_tokens_details", "cached_tokens")
            or 0,
            "output_tokens": _get(usage, "output_tokens") or _get(usage, "completion_tokens") or 0,
            "reasoning_tokens": _get(usage, "output_tokens_details", "reasoning_tokens")
            or _get(usage, "completion_tokens_details", "reasoning_tokens")
            or 0,
        }
        if self.data["started"] is None:
            self.data["started"] = row["at"]
        self.data["requests"].append(row)
        self._write()

    def finish(self, timed_run_id: str) -> None:
        """Add the ID of the platform run that ends the timed run."""
        self.data["timed_run_id"] = timed_run_id
        self._write()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2))
