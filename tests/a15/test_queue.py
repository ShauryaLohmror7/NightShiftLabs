import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from jsonschema.exceptions import ValidationError
from nightshift.controller import Conflict, Controller, OfficialPlatform
from nightshift.controller import platform as adapter
from nightshift.controller.observe import observe


class FixturePlatform:
    source = "local_mock"
    assignment = ("fixture-team", "sim-10")

    def __init__(self):
        self.commands = []
        self.observed = {
            "verified_workflow": True,
            "status": "RUNNING",
            "pending_form": None,
            "evidence": [],
            "end_time": None,
        }
        self.platform_id = str(uuid4())

    def preflight(self, slug, revision):
        assert (slug, revision) == ("sample-workflow", "reviewed")

    def deploy(self, slug):
        self.commands.append(("deploy", slug))

    def start(self, slug, run_id):
        self.commands.append(("start", slug, run_id))
        return self.platform_id

    def observe(self, platform_id, run_id, slug):
        assert platform_id == self.platform_id
        return self.observed.copy()

    def resume(self, platform_id, answers):
        self.commands.append(("resume", platform_id, answers))


def approved(experiment, version):
    if version != "v1":
        raise PermissionError("Version requires approval")
    return "sample-workflow", "reviewed"


@pytest.fixture
def queue(tmp_path):
    return Controller(tmp_path / "db.sqlite3", FixturePlatform(), approved)


def enqueue(queue, **kwargs):
    return queue.enqueue("alice", "experiment", "v1", "request", **kwargs)


def wait_for_operator(queue):
    receipt = enqueue(queue)
    queue.tick()
    form = {
        "form_id": "node/prompt",
        "prompt": "Enter barcode",
        "fields_schema": {
            "type": "object",
            "properties": {"barcode": {"type": "string", "pattern": r"\S"}},
            "required": ["barcode"],
        },
    }
    queue.platform.observed.update(status="PAUSED", pending_form=form)
    assert queue.tick()["pending_form"] == form
    return receipt["run_id"]


def test_concurrent_idempotency_and_stable_receipt(queue):
    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(pool.map(lambda _: enqueue(queue), range(8)))
        assert all(r == receipts[0] for r in receipts)
        list(pool.map(lambda _: queue.tick(), range(4)))
    assert [cmd[0] for cmd in queue.platform.commands] == ["deploy", "start"]
    assert enqueue(queue) == receipts[0]
    with pytest.raises(Conflict):
        queue.enqueue("alice", "experiment", "changed", "request")
    with pytest.raises(PermissionError):
        queue.enqueue("alice", "experiment", "changed", "new-key")


def test_paused_reservation_restart_and_response_idempotency(queue):
    rid = wait_for_operator(queue)
    restarted = Controller(queue.database, queue.platform, approved)
    following = restarted.enqueue("bob", "next", "v1", "request", after=rid)
    assert restarted.tick()["run_id"] == rid
    with pytest.raises(Conflict):
        restarted.respond("operator", rid, "some-old-form", {"barcode": "fixture"}, "answer")
    with pytest.raises(ValidationError):
        restarted.respond("operator", rid, "node/prompt", {"barcode": 123}, "answer")
    answer = restarted.respond("operator", rid, "node/prompt", {"barcode": "fixture"}, "answer")
    assert answer == restarted.respond("operator", rid, "node/prompt", {"barcode": "fixture"}, "answer")
    with pytest.raises(Conflict):
        restarted.respond("operator", rid, "node/prompt", {"barcode": "changed"}, "answer")
    assert restarted.tick()["status"] == "blocked"  # platform still shows old pause
    with pytest.raises(Conflict):
        restarted.respond("operator", rid, "node/prompt", {"barcode": "fixture"}, "second-answer")
    assert len(queue.platform.commands) == 3
    queue.platform.observed.update(
        status="COMPLETED", pending_form=None, evidence=[{"id": "log", "message": 'RESULT {"passed":false}'}]
    )
    assert restarted.tick()["status"] == "completed"
    assert restarted.events(rid)[-2].kind == "reported_result"
    assert restarted.events(rid)[-2].payload["result"]["passed"] is False
    size = len(restarted.events(rid))
    restarted.refresh(rid)
    assert len(restarted.events(rid)) == size
    assert [e.sequence for e in restarted.events(rid, after=2)] == list(range(3, len(restarted.events(rid)) + 1))
    queue.platform.platform_id = str(uuid4())
    assert restarted.tick()["run_id"] == following["run_id"]
    assert all(e.source == "local_mock" for e in restarted.events(rid))


def test_unknown_start_is_reconciled_without_restarting(queue, monkeypatch):
    rid = enqueue(queue)["run_id"]

    def lost(*args):
        raise TimeoutError

    monkeypatch.setattr(queue.platform, "start", lost)
    with pytest.raises(TimeoutError):
        queue.tick()
    assert queue.tick()["status"] == "blocked"
    with pytest.raises(AssertionError):
        queue.attach_started_run(rid, str(uuid4()))
    assert queue.attach_started_run(rid, queue.platform.platform_id)["status"] == "running"
    assert [c[0] for c in queue.platform.commands] == ["deploy"]


def test_response_lost_after_dispatch_retains_claim(queue, monkeypatch):
    rid = wait_for_operator(queue)

    def lost(*args):
        raise TimeoutError

    monkeypatch.setattr(queue.platform, "resume", lost)
    with pytest.raises(TimeoutError):
        queue.respond("operator", rid, "node/prompt", {"barcode": "fixture"}, "key")
    assert queue.respond("operator", rid, "node/prompt", {"barcode": "fixture"}, "key")["status"] == "blocked"
    assert queue.tick()["status"] == "blocked"
    queue.platform.observed.update(status="RUNNING", pending_form=None)
    assert queue.tick()["status"] == "running"


def test_revalidate_live_form_and_reject_guessed_boolean(queue):
    rid = wait_for_operator(queue)
    props = {"confirmed": {"type": "boolean", "default": True}}
    queue.platform.observed["pending_form"] = {
        "form_id": "node/other",
        "prompt": "Remove plate",
        "fields_schema": {"type": "object", "properties": props},
    }
    with pytest.raises(Conflict):
        queue.respond("operator", rid, "node/prompt", {"barcode": "fixture"}, "key")
    for answers in ({}, {"confirmed": False}, {"confirmed": True, "completed": True}):
        with pytest.raises(ValueError):
            queue.respond("operator", rid, "node/other", answers, "key")
    assert queue.respond("operator", rid, "node/other", {"confirmed": True}, "key")["status"] == "running"


def test_assignment_and_unapproved_revision(queue):
    enqueue(queue)
    queue.approved = lambda *_: ("sample-workflow", "changed")
    with pytest.raises(PermissionError):
        queue.tick()
    assert not queue.platform.commands
    with pytest.raises(PermissionError):
        Controller(queue.database, OfficialPlatform("test", "sim-2"), approved)


def test_read_adapter_keeps_selected_evidence_and_schema():
    platform_id, rid = str(uuid4()), str(uuid4())

    class Api:
        def get(self, path, **params):
            assert path.startswith(f"/runs/{platform_id}")
            if path.endswith("/logs"):
                return {
                    "data": [
                        {"id": "l", "loggedAt": "2026-12-01T10:00:00Z", "message": "OPERATOR ACTION REQUIRED: Load"},
                        {"id": "x", "loggedAt": "2026-12-01T10:00:01Z", "message": "unrelated log"},
                    ]
                }
            if path.endswith("/status"):
                return {"input": {"node": {"schema": {"properties": {"confirmed": {"type": "boolean"}}}}}}
            return {"id": platform_id, "name": rid, "status": "PAUSED"}

    observed = observe(Api(), platform_id, rid, "sample-workflow")
    assert observed["pending_form"]["form_id"] == "node/l"
    assert "unrelated" not in json.dumps(observed)
    with pytest.raises(ValueError):
        observe(Api(), platform_id, "another-job", "sample-workflow")


def test_official_adapter_checks_configuration_before_any_subprocess(tmp_path, monkeypatch):
    monkeypatch.setattr(adapter, "ROOT", tmp_path)
    monkeypatch.setenv("TEAM_NAME", "other-team")
    with pytest.raises(PermissionError, match="assignment|team"):
        OfficialPlatform("team", "sim-1").observe(str(uuid4()), str(uuid4()), "sample")


def test_failed_run_keeps_devices_until_reconciled(queue):
    first = enqueue(queue)["run_id"]
    following = queue.enqueue("alice", "next", "v1", "request", after=first)["run_id"]
    assert queue.tick()["status"] == "running"
    with pytest.raises(Conflict):
        queue.release("operator", first, "still running")
    queue.platform.observed["status"] = "CRASHED"
    assert queue.tick()["status"] == "failed"
    assert queue.tick()["run_id"] == first
    with pytest.raises(ValueError):
        queue.release("operator", first, "")
    queue.release("operator", first, "Fixture plate returned and reader retracted")
    assert queue.tick() == queue.get(following)
    assert queue.get(following)["status"] == "stopped"
    assert queue.tick() is None
    assert [cmd[0] for cmd in queue.platform.commands] == ["deploy", "start"]


def test_official_commands_use_single_slug_and_explicit_operator_input(monkeypatch):
    p = OfficialPlatform("test", "sim-3")
    called = []

    def run(argv, *, mutate=False):
        assert mutate
        called.append(argv)
        return "run fixture-id started (PENDING). A run waits about 1 to 2 min before it starts."

    monkeypatch.setattr(p, "_run", run)
    p.deploy("w01-hello-world")
    assert p.start("w01-hello-world", "unique-job") == "fixture-id"
    p.resume("fixture-id", {"barcode": "operator value"})
    assert called == [
        ["uv", "run", "scripts/deploy.py", "w01-hello-world"],
        ["uv", "run", "scripts/run.py", "start", "w01-hello-world", "--name", "unique-job"],
        ["uv", "run", "scripts/run.py", "resume", "fixture-id", "--data", '{"barcode": "operator value"}'],
    ]


def test_reviewed_revision_covers_bundle_inputs(tmp_path):
    for name in [
        "scripts/run.py",
        "scripts/deploy.py",
        "shared/pyproject.toml",
        "shared/src/shared/steps.py",
        "w09-example/pyproject.toml",
        "w09-example/src/workflow.py",
    ]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("reviewed")
    expected = adapter.reviewed_revision(tmp_path, "w09-example")
    (tmp_path / "w09-example/context.json").write_text("runtime")
    assert adapter.reviewed_revision(tmp_path, "w09-example") == expected
    (tmp_path / "shared/src/shared/steps.py").write_text("changed")
    assert adapter.reviewed_revision(tmp_path, "w09-example") != expected
    with pytest.raises(ValueError):
        adapter.reviewed_revision(tmp_path, "--all")


def test_revoked_authorization_and_scoring_cutoff(monkeypatch):
    p = OfficialPlatform("test", "sim-4")
    monkeypatch.setattr(adapter, "EVENT_CLOSE", adapter.datetime(2000, 1, 1, tzinfo=adapter.ZoneInfo("Europe/Berlin")))
    with pytest.raises(PermissionError, match="scoring"):
        p.deploy("w01-hello-world")
