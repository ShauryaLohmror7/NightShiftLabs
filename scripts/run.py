# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "requests>=2.34.1",
#     "python-dotenv>=1.2.2",
# ]
# ///
"""Start, follow, and resume runs of your deployed workflows on the UniteLabs platform.

Reads BASE_URL, AUTH_URL, CLIENT_ID, CLIENT_SECRET, and TEAM_NAME from `.env` in the
repository root. A workflow is named by its slug (`[project].name` in its pyproject.toml),
as with scripts/deploy.py.

    uv run scripts/run.py start <slug> [--param key=value ...] [--follow]
    uv run scripts/run.py follow <run-id>
    uv run scripts/run.py resume <run-id> [--data '{"field": value}'] [--follow]
    uv run scripts/run.py status <run-id>
    uv run scripts/run.py logs <run-id>

`follow` prints the status and the new log lines until the run ends. When the run waits
for an operator, `follow` prints the operator instruction and the input fields, then stops
with exit code 3. Do what the instruction says (in the simulation: nothing), then run
`resume`. `--data` gives the values of the input fields as a JSON object. `resume` sends
them to the phase that waits. Yes/no fields that `--data` leaves out are sent as true
(except `completed`), so a plain confirmation (`operator_confirm`) needs no `--data`.
`resume --follow` follows the run again until it ends or waits for the next answer.

Exit codes: 0 the run completed, 1 the run failed or was cancelled, 2 usage error,
3 the run waits for an operator.
"""

import argparse
import json
import os
import sys
import time
import tomllib
from pathlib import Path

import requests
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "CRASHED"}
WAITING = {"PAUSED", "AWAITING_INPUT"}


def token_endpoint(auth_url: str) -> str:
    """The OAuth token URL. AUTH_URL is either the OIDC discovery document (ending with
    /.well-known/openid-configuration, the form the SDK expects) or the realm's openid-connect base."""
    if auth_url.rstrip("/").endswith("/.well-known/openid-configuration"):
        r = requests.get(auth_url.rstrip("/"), timeout=60)
        r.raise_for_status()
        return r.json()["token_endpoint"]
    return auth_url.rstrip("/") + "/token"


class Api:
    def __init__(self) -> None:
        load_dotenv(REPO_ROOT / ".env")
        missing = [k for k in ("BASE_URL", "AUTH_URL", "CLIENT_ID", "CLIENT_SECRET") if not os.environ.get(k)]
        if missing:
            sys.exit(f"Set {', '.join(missing)} in {REPO_ROOT / '.env'}.")
        self.base = os.environ["BASE_URL"].rstrip("/") + "/v1"
        self.session = requests.Session()
        self.login()

    def login(self) -> None:
        """Get an access token. It expires after a few minutes, so `_request` logs in again on a 401."""
        token = requests.post(
            token_endpoint(os.environ["AUTH_URL"]),
            data={
                "grant_type": "client_credentials",
                "client_id": os.environ["CLIENT_ID"],
                "client_secret": os.environ["CLIENT_SECRET"],
            },
            timeout=60,
        )
        if token.status_code in (400, 401):
            sys.exit(f"Login failed ({token.status_code}). Check CLIENT_ID and CLIENT_SECRET in {REPO_ROOT / '.env'}.")
        token.raise_for_status()
        self.session.headers["Authorization"] = f"Bearer {token.json()['access_token']}"

    def _request(self, method: str, path: str, **kwargs):
        r = self.session.request(method, self.base + path, timeout=60, **kwargs)
        if r.status_code == 401:
            self.login()
            r = self.session.request(method, self.base + path, timeout=60, **kwargs)
        return r

    def get(self, path: str, **params):
        r = self._request("GET", path, params=params)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict):
        r = self._request("POST", path, json=body)
        if not r.ok:
            sys.exit(f"POST {path} failed: {r.status_code} {r.text[:500]}")
        return r.json() if r.text else {}


def display_name(slug: str) -> str:
    """The name scripts/deploy.py gives the workflow on the platform: [TEAM_NAME] <display_name>."""
    for pp in REPO_ROOT.glob("*/pyproject.toml"):
        data = tomllib.loads(pp.read_text())
        if data.get("project", {}).get("name") == slug and "workflow" in data.get("tool", {}).get("unitelabs", {}):
            team = os.environ.get("TEAM_NAME", "").strip()
            if not team:
                sys.exit(f"Set TEAM_NAME in {REPO_ROOT / '.env'}.")
            return f"[{team}] {data['tool']['unitelabs']['workflow']['display_name']}"
    sys.exit(f"No workflow with slug {slug!r}. The slug is [project].name in the workflow's pyproject.toml.")


def find_workflow(api: Api, name: str) -> str:
    skip = 0
    while True:
        page = api.get("/workflows", _take=100, _skip=skip)
        for wf in page["data"]:
            if wf["name"] == name:
                return wf["id"]
        skip += len(page["data"])
        if not page["data"] or skip >= page["pagination"]["totalCount"]:
            sys.exit(f"Workflow {name!r} is not on the platform. Deploy it first: uv run scripts/deploy.py <slug>")


def parse_value(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def logs_after(api: Api, run_id: str, seen: set[str]) -> list[dict]:
    """All log lines of the run that are not in `seen`, oldest first. The API returns at most 100 per page."""
    new, skip = [], 0
    while True:
        page = api.get(f"/runs/{run_id}/logs", _take=100, _skip=skip)
        data = page.get("data", []) if isinstance(page, dict) else page
        new.extend(x for x in data if x["id"] not in seen)
        skip += len(data)
        total = page.get("pagination", {}).get("totalCount", 0) if isinstance(page, dict) else 0
        if not data or skip >= total:
            break
    new.sort(key=lambda x: x["loggedAt"])
    return new


def pending_input(api: Api, run_id: str) -> tuple[str | None, dict]:
    """(phase ID, JSON schema of the input form) of a run that waits for an operator."""
    forms = (api.get(f"/runs/{run_id}/status").get("input") or {}).items()
    for node_id, spec in forms:
        if len(forms) > 1:
            print(f"--- {len(forms)} input forms wait; this answers the first one, then run resume again.")
        return node_id, spec.get("schema") or {}
    return None, {}


def describe_field(spec: dict, defs: dict) -> str:
    """The type of one form field, with the allowed values of a choice (a Literal or an Enum)."""
    ref = spec.get("$ref") or next((x.get("$ref") for x in spec.get("allOf", []) if "$ref" in x), None)
    if ref:
        spec = {**defs.get(ref.rsplit("/", 1)[-1], {}), **{k: v for k, v in spec.items() if k not in ("$ref", "allOf")}}
    choices = spec.get("enum") or ([spec["const"]] if "const" in spec else None)
    if choices:
        return "one of " + " | ".join(json.dumps(c) for c in choices)
    return spec.get("type", "?")


def describe_fields(schema: dict) -> str:
    props, defs = schema.get("properties", {}), schema.get("$defs", {})
    return ", ".join(f"{name} ({describe_field(spec, defs)})" for name, spec in props.items()) or "none"


def follow(api: Api, run_id: str, poll: float = 5.0) -> int:
    seen: set[str] = set()
    last_status = None
    while True:
        run = api.get(f"/runs/{run_id}")
        for line in logs_after(api, run_id, seen):
            seen.add(line["id"])
            if line.get("name", "").startswith("prefect.flow_runs.") or line["message"].startswith("Finished in state"):
                continue  # worker scheduling and state noise
            print(f"{line['loggedAt'][11:19]}Z  {line['message']}")
        status = run["status"]
        if status != last_status:
            print(f"--- run {run_id}: {status}")
            last_status = status
        if status in TERMINAL:
            return 0 if status == "COMPLETED" else 1
        if status in WAITING:
            time.sleep(2)  # the operator line can reach the log just after the pause
            for line in logs_after(api, run_id, seen):
                seen.add(line["id"])
                if not line.get("name", "").startswith("prefect.flow_runs."):
                    print(f"{line['loggedAt'][11:19]}Z  {line['message']}")
            _, schema = pending_input(api, run_id)
            print(f"--- the run waits for an operator. Input fields: {describe_fields(schema)}.")
            print(f"--- after the operator action: uv run scripts/run.py resume {run_id} [--data '{{...}}']")
            return 3
        time.sleep(poll)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("start", help="start a run of a deployed workflow")
    s.add_argument("slug")
    s.add_argument(
        "--param", action="append", default=[], help="a workflow parameter, key=value (value as JSON if it parses)"
    )
    s.add_argument("--name", help="a name for the run")
    s.add_argument("--follow", action="store_true", help="follow the run after the start")
    for name in ("follow", "status", "logs"):
        sub.add_parser(name).add_argument("run_id")
    r = sub.add_parser("resume", help="resume a run that waits for an operator")
    r.add_argument("run_id")
    r.add_argument("--data", help="the operator input as a JSON object, for a run that waits for input")
    r.add_argument("--follow", action="store_true", help="follow the run after the resume")
    a = p.parse_args()

    api = Api()
    if a.command == "start":
        params = {}
        for kv in a.param:
            if "=" not in kv:
                p.error(f"--param {kv!r}: use key=value")
            k, v = kv.split("=", 1)
            params[k] = parse_value(v)
        wf_id = find_workflow(api, display_name(a.slug))
        run = api.post(
            f"/workflows/{wf_id}/runs",
            {"name": a.name or f"{a.slug} {time.strftime('%H:%M:%S')}", "parameters": params},
        )
        print(f"run {run['id']} started ({run['status']}). A run waits about 1 to 2 min before it starts.")
        return follow(api, run["id"]) if a.follow else 0
    if a.command == "follow":
        return follow(api, a.run_id)
    if a.command == "status":
        run = api.get(f"/runs/{a.run_id}")
        print(
            json.dumps({k: run.get(k) for k in ("id", "name", "status", "startTime", "endTime", "duration")}, indent=2)
        )
        return 0
    if a.command == "logs":
        for line in logs_after(api, a.run_id, set()):
            print(f"{line['loggedAt'][11:19]}Z  {line['message']}")
        return 0
    if a.command == "resume":
        body: dict = {"status": "RUNNING"}
        run = api.get(f"/runs/{a.run_id}")
        if run["status"] not in WAITING:
            sys.exit(f"Run {a.run_id} is {run['status']}, not waiting for an operator.")
        node_id, schema = pending_input(api, a.run_id)
        try:
            data = json.loads(a.data) if a.data else {}
        except json.JSONDecodeError as error:
            sys.exit(f'--data is not valid JSON ({error}). Example: --data \'{{"barcode": "P-0042"}}\'')
        if not isinstance(data, dict):
            sys.exit('--data must be a JSON object, for example \'{"barcode": "P-0042"}\'')
        props = schema.get("properties", {})
        for name, spec in props.items():
            # Confirm-only forms. Never claim `completed` (the SDK asks it after a device command with an
            # unknown outcome): the operator checks the device and passes it with --data.
            if name not in data and spec.get("type") == "boolean" and name != "completed":
                data[name] = True
        unknown = sorted(set(data) - set(props))
        missing = sorted(set(schema.get("required", [])) - set(data))
        if unknown or missing:
            sys.exit(
                f"The input form has the fields {describe_fields(schema)}. "
                + (f"Unknown in --data: {unknown}. " if unknown else "")
                + (f"Missing in --data: {missing}." if missing else "")
            )
        if node_id:
            body["data"] = {node_id: data}
        api.post(f"/runs/{a.run_id}/status", body)
        for _ in range(15):  # wait until the platform shows the run as running again
            if api.get(f"/runs/{a.run_id}")["status"] not in WAITING:
                break
            time.sleep(1)
        print(f"run {a.run_id} resumed.")
        return follow(api, a.run_id) if a.follow else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
