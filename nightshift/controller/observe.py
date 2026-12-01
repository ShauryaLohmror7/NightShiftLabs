"""Read a single controller-started run using the organizer's paginated log API."""

import json
import os
import re
import sys

from scripts import run

from . import _structured as structured


def observe(
    api, platform_id: str, run_id: str, slug: str, receipt: str = "strict", *, device_set: str | None = None
) -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", platform_id):
        raise ValueError("Invalid platform run ID")
    item = api.get(f"/runs/{platform_id}")
    if item.get("id") != platform_id:
        raise ValueError("Platform run identity does not match the queued job")
    # The unique local run name was supplied to the team-prefixed official start command.
    # Also check the platform workflow relation when the API returns it.
    workflow = item.get("workflow")
    workflow_id = item.get("workflowId") or (workflow.get("id") if isinstance(workflow, dict) else workflow)
    if workflow_id and workflow_id != run.find_workflow(api, run.display_name(slug)):
        raise ValueError("Platform workflow identity mismatch")
    if item.get("name") != run_id:
        # The event platform may assign its own display name to a successful start.
        # Only the run ID returned by our exact start, on our resolved workflow, is accepted.
        assigned_name = run.display_name(slug) if workflow_id and receipt == "started" else None
        if not assigned_name or not re.fullmatch(re.escape(assigned_name) + r"-Run#\d+", item.get("name") or ""):
            raise ValueError("Platform run identity does not match the queued job")
    status = item.get("status")
    if not isinstance(status, str) or not re.fullmatch(r"[A-Z_]{1,48}", status):
        raise ValueError("Run observation requires a platform status")
    form = None
    evidence = []
    prompts = []
    lines = run.logs_after(api, platform_id, set())
    records = {
        line["id"]: structured.log_record(line.get("message"), line.get("loggedAt"), slug)
        for line in lines
        if structured.safe_id(line.get("id"))
    }
    roles = structured.service_roles(records.values(), slug)
    for line in lines:
        message = line.get("message")
        if not isinstance(message, str) or not structured.safe_id(line.get("id")):
            continue
        if records[line["id"]] is not None:
            obs = structured.observation(records[line["id"]], device_set or os.environ.get("DEVICE_SET"), slug, roles)
            if obs:
                evidence.append(
                    {"id": line["id"], "at": structured.timestamp(line.get("loggedAt")), "observation": obs}
                )
            continue
        if message.startswith("OPERATOR ACTION REQUIRED: "):
            prompts.append(line)
        if message.startswith(structured.LOG_PREFIXES):
            evidence.append({"id": line["id"], "at": line["loggedAt"], "message": message})
    if status in run.WAITING:
        forms = api.get(f"/runs/{platform_id}/status").get("input") or {}
        if len(forms) == 1 and prompts:
            node, spec = next(iter(forms.items()))
            schema = spec.get("schema")
            if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
                prompt = prompts[-1]
                form = {"form_id": f"{node}/{prompt['id']}", "prompt": prompt["message"], "fields_schema": schema}
    return {
        "verified_workflow": bool(workflow_id),
        "status": status,
        "pending_form": form,
        "evidence": evidence,
        "start_time": structured.timestamp(item.get("startTime")),
        "end_time": item.get("endTime"),
    }


if __name__ == "__main__":
    print(json.dumps(observe(run.Api(), *sys.argv[1:])))
