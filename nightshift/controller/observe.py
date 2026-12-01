"""Read a single controller-started run using the organizer's paginated log API."""

import json
import re
import sys

from scripts import run


def observe(api, platform_id: str, run_id: str, slug: str, receipt: str = "strict") -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", platform_id):
        raise ValueError("Invalid platform run ID")
    item = api.get(f"/runs/{platform_id}")
    if item.get("id") != platform_id:
        raise ValueError("Platform run identity does not match the queued job")
    # The unique local run name was supplied to the team-prefixed official start command.
    # Also check the platform workflow relation when the API returns it.
    workflow_id = item.get("workflowId") or (item.get("workflow") or {}).get("id")
    if workflow_id and workflow_id != run.find_workflow(api, run.display_name(slug)):
        raise ValueError("Platform workflow identity mismatch")
    if item.get("name") != run_id:
        # The event platform may assign its own display name to a successful start.
        # Only the run ID returned by our exact start, on our resolved workflow, is accepted.
        assigned_name = run.display_name(slug) if workflow_id and receipt == "started" else None
        if not assigned_name or not re.fullmatch(re.escape(assigned_name) + r"-Run#\d+", item.get("name") or ""):
            raise ValueError("Platform run identity does not match the queued job")
    status = item["status"]
    form = None
    evidence = []
    if status in run.WAITING or status in run.TERMINAL:
        prompts = []
        for line in run.logs_after(api, platform_id, set()):
            message = line["message"]
            if message.startswith("OPERATOR ACTION REQUIRED: "):
                prompts.append(line)
            if message.startswith(
                (
                    "OPERATOR ACTION REQUIRED: ",
                    "RESULT ",
                    "WASH_READINGS ",
                    "OPERATOR_BARCODE ",
                    "Hello, ",
                    "UniteLabs SDK: ",
                )
            ):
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
        "end_time": item.get("endTime"),
    }


if __name__ == "__main__":
    print(json.dumps(observe(run.Api(), *sys.argv[1:])))
