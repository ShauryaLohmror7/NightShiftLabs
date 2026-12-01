"""Exercise the practice oracle through the v1 HTTP interface with synthetic replies."""

import httpx
import pytest

from practice_request import REQUEST, probe


def fixture_api(change):
    tag = {"action_id": "input", "kind": "operator", "operation": "ask_operator",
           "requirement_ids": ["r"], "form": {"prompt": "Enter the asset tag from the plate on the bench.",
           "fields_schema": {"type": "object", "required": ["asset_tag"], "properties": {"asset_tag": {"type": "string"}}}}}
    extend = {"action_id": "open", "kind": "device", "operation": "carrier_controller.extend", "resources": ["reader"],
              "depends_on": ["input"], "requirement_ids": ["r"]}
    retract = dict(extend, action_id="close", operation="carrier_controller.retract", depends_on=["open"])
    plan = {"experiment_id": "practice", "plan_version": "trial", "reason": "Synthetic contract test",
            "actions": [tag, extend, retract]}
    spec = {"experiment_id": "practice", "protocol_text": REQUEST, "output_keys": ["asset_tag"],
            "requirements": [{"requirement_id": "r", "source": {"start": 0, "end": len(REQUEST), "quote": REQUEST}}]}
    validation = {"plan_version": "trial", "status": "passed", "issues": []}
    change(plan, spec, validation)

    def serve(request):
        import json

        path = "/api/experiments"
        if request.method == "POST" and request.url.path == path:
            assert json.loads(request.content) == {"mode": "local_mock", "protocol_text": REQUEST}
            return httpx.Response(201, json={"experiment_id": "practice", "mode": "local_mock", "protocol_text": REQUEST})
        path += "/practice"
        if request.method == "GET" and request.url.path == path:
            return httpx.Response(200, json={"spec": spec})
        if request.method == "POST" and request.url.path == path + "/plan":
            return httpx.Response(201, json=plan)
        if request.method == "POST" and request.url.path == path + "/validate":
            assert json.loads(request.content) == {"plan_version": "trial"}
            return httpx.Response(200, json=validation)
        raise AssertionError(f"unexpected call {request.method} {request.url.path}")

    return httpx.Client(transport=httpx.MockTransport(serve), base_url="http://fixture")


def test_fixture_practice_request():
    with fixture_api(lambda *_: None) as client:
        assert probe(client) == "trial"


@pytest.mark.parametrize("change", [
    lambda p, s, v: s.update(output_keys=["barcode"]),
    lambda p, s, v: p["actions"][-1].update(depends_on=["input"]),
    lambda p, s, v: p["actions"][-1].update(operation="read_absorbance"),
    lambda p, s, v: p["actions"][-1].update(resources=["centrifuge"]),
    lambda p, s, v: p["actions"][0].update(expected_effects={"plate_move": {"from": "bench", "to": "reader"}}),
    lambda p, s, v: p["actions"].append({"action_id": "result", "kind": "compute", "operation": "result.project",
                                         "parameters": {"fields": {"asset_tag": "constant"}}, "requirement_ids": ["r"]}),
    lambda p, s, v: p["actions"][0]["form"]["fields_schema"].update(required=[]),
    lambda p, s, v: v.update(plan_version="stale"),
])
def test_practice_rejects_regressions(change):
    with fixture_api(change) as client, pytest.raises(ValueError):
        probe(client)
