"""Probe the local-mock intake, planner and Guardian with an independent bench request."""

import argparse
import json

import httpx

from nightshift.contracts import ExperimentSpec, ValidationResult, WorkflowPlan

REQUEST = (
    "An inert reference plate stays on the bench during our reader drawer check. "
    "Ask the operator to type its asset_tag. Extend the empty reader carrier, "
    "then retract it. Leave the plate on the bench. Return the entered asset_tag as the only result key."
)


def document(response, status, model=None):
    if response.status_code != status:
        raise ValueError(f"{response.request.method} {response.request.url.path} returned HTTP {response.status_code}")
    return model.model_validate_json(response.content) if model else response.json()


def check_plan(spec, plan):
    if spec.protocol_text != REQUEST or spec.output_keys != ("asset_tag",) or spec.ambiguities:
        raise ValueError("intake lost the practice request or its requested result")
    if plan.experiment_id != spec.experiment_id:
        raise ValueError("plan belongs to a different experiment")
    required = {r.requirement_id for r in spec.requirements}
    if {r for action in plan.actions for r in action.requirement_ids} != required:
        raise ValueError("plan requirement links differ from intake")
    operations = {"carrier_controller.extend": "extend", "extend_carrier": "extend",
                  "carrier_controller.retract": "retract", "retract_carrier": "retract"}
    movements = {}
    forms = []
    for action in plan.actions:
        if action.kind == "operator":
            schema = action.form.fields_schema
            tag = schema.get("properties", {}).get("asset_tag", {})
            if tag.get("type") == "string" and "asset_tag" in schema.get("required", []):
                if action.when or action.repeat_until:
                    raise ValueError("the operator tag must be collected once on every path")
                forms.append(action.action_id)
        if action.kind == "device":
            move = operations.get(action.operation)
            if not move or move in movements or action.when or action.repeat_until or "reader" not in action.resources:
                raise ValueError("unexpected, repeated or conditional device operation")
            movements[move] = action.action_id
    if len(forms) != 1 or set(movements) != {"extend", "retract"}:
        raise ValueError("plan must collect the tag and operate the empty carrier")
    for action in plan.actions:
        if action.expected_effects.get("plate_move"):
            raise ValueError("the reference plate must remain on the bench")
        if action.operation == "result.project":
            expected = {"asset_tag": {"action_id": forms[0], "field": "asset_tag"}}
            if action.parameters.get("fields") != expected or forms[0] not in action.depends_on:
                raise ValueError("result must preserve the operator's asset tag")

    dependencies = {a.action_id: a.depends_on for a in plan.actions}

    def ancestors(action_id):
        seen = set()
        pending = list(dependencies[action_id])
        while pending:
            item = pending.pop()
            if item not in seen:
                seen.add(item)
                pending.extend(dependencies[item])
        return seen

    if forms[0] not in ancestors(movements["extend"]) or movements["extend"] not in ancestors(movements["retract"]):
        raise ValueError("plan does not enforce the requested action order")


def probe(client):
    created = document(client.post("/api/experiments", json={"mode": "local_mock", "protocol_text": REQUEST}), 201)
    if created["mode"] != "local_mock" or created["protocol_text"] != REQUEST:
        raise ValueError("backend changed the requested mode or protocol")
    eid = created["experiment_id"]
    path = f"/api/experiments/{eid}"
    plan = document(client.post(path + "/plan", json={}), 201, WorkflowPlan)
    snapshot = document(client.get(path), 200)
    spec = ExperimentSpec.model_validate_json(json.dumps(snapshot["spec"]))
    if spec.experiment_id != eid:
        raise ValueError("intake belongs to a different experiment")
    check_plan(spec, plan)
    result = document(client.post(path + "/validate", json={"plan_version": plan.plan_version}), 200, ValidationResult)
    if result.plan_version != plan.plan_version or result.status != "passed":
        raise ValueError(f"validation {result.status} for {result.plan_version}: {[i.rule_id for i in result.issues]}")
    return plan.plan_version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8100, help="loopback port of the local-mock API")
    args = parser.parse_args()
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=30) as client:
        try:
            version = probe(client)
        except (ValueError, KeyError, httpx.HTTPError) as error:
            parser.exit(1, f"Practice gate incomplete: {error}\n")
    print(f"Practice intake, ordered plan and local validation passed for {version}")


if __name__ == "__main__":
    main()
