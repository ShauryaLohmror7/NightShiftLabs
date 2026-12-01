"""One real controller queue and worker lock, with an in-memory platform fixture."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from uuid import uuid4

import pytest

from nightshift.controller import Conflict, Controller
from nightshift.controller import __main__ as cli


class LocalPlatform:
    source = "local_mock"
    assignment = ("fixture", "sim-1")

    def __init__(self):
        self.calls = []
        self.status = "RUNNING"

    def preflight(self, slug, revision):
        assert revision == "reviewed-" + slug
        self.calls.append(("check", slug))

    def deploy(self, slug):
        self.calls.append(("deploy", slug))

    def start(self, slug, run_id):
        self.calls.append(("start", run_id))
        return "remote-" + run_id

    def observe(self, remote, run_id, slug):
        assert remote == "remote-" + run_id
        self.calls.append(("observe", run_id))
        form = (
            {"form_id": "node/1", "fields_schema": {"type": "object", "properties": {}}}
            if self.status == "PAUSED"
            else None
        )
        return {"status": self.status, "pending_form": form, "evidence": [], "verified_workflow": True}


def approved(experiment, version):
    assert version == "v1"
    return experiment, "reviewed-" + experiment


@pytest.fixture
def queue(tmp_path):
    return Controller(tmp_path / "jobs.db", LocalPlatform(), approved)


def enqueue(queue, experiment, *, after=None):
    return queue.enqueue("fixture-operator", experiment, "v1", "key", after=after)["run_id"]


def test_select_later_job_then_restart_and_resume_fifo(queue):
    first, second, urgent = (enqueue(queue, name) for name in ("first", "second", "urgent"))
    assert queue.tick(run_id=urgent)["run_id"] == urgent
    assert queue.platform.calls == [("check", "urgent"), ("deploy", "urgent"), ("check", "urgent"), ("start", urgent)]
    restarted = Controller(queue.database, queue.platform, approved)
    for target in (urgent, first, second):
        with pytest.raises(Conflict, match="reservation"):
            restarted.tick(run_id=target)
    assert restarted.tick()["run_id"] == urgent
    queue.platform.status = "COMPLETED"
    assert restarted.tick() == restarted.get(urgent)
    assert restarted.get(urgent)["status"] == "completed"
    with pytest.raises(Conflict):
        restarted.tick(run_id=urgent)
    assert restarted.tick()["run_id"] == first
    assert restarted.tick()["status"] == "completed"
    assert restarted.tick()["run_id"] == second
    assert [v for k, v in queue.platform.calls if k == "start"] == [urgent, first, second]


@pytest.mark.parametrize("status", ["PAUSED", "UNRECOGNIZED", "FAILED", "CRASHED", "CANCELLED"])
def test_claimed_job_blocks_selection_until_reconciled(queue, status):
    pending = enqueue(queue, "pending")
    held = enqueue(queue, "held")
    queue.tick(run_id=held)
    queue.platform.status = status
    observed = queue.tick()
    before = list(queue.platform.calls)
    with pytest.raises(Conflict, match="reservation"):
        queue.tick(run_id=pending)
    assert queue.platform.calls == before
    assert queue.tick()["run_id"] == held
    if observed["status"] in ("failed", "stopped"):
        queue.release("operator", held, "fixture instruments reconciled")
        assert queue.tick(run_id=pending)["run_id"] == pending
    else:
        with pytest.raises(Conflict):
            queue.release("operator", held, "cannot release active run")


@pytest.mark.parametrize("command", ["deploy", "start"])
def test_uncertain_mutation_reserves_priority_through_restart(queue, monkeypatch, command):
    first, urgent = enqueue(queue, "first"), enqueue(queue, "urgent")

    def uncertain(*args):
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(queue.platform, command, uncertain)
        with pytest.raises(TimeoutError):
            queue.tick(run_id=urgent)
    resumed = Controller(queue.database, queue.platform, approved)
    before = list(queue.platform.calls)
    with pytest.raises(Conflict):
        resumed.tick(run_id=first)
    assert resumed.tick() == resumed.get(urgent)
    assert resumed.get(urgent)["status"] == "blocked" and queue.platform.calls == before
    if command == "start":
        with pytest.raises(Conflict):
            resumed.release("operator", urgent, "start outcome remains unknown")
        assert resumed.attach_started_run(urgent, "remote-" + urgent)["status"] == "running"
        with pytest.raises(Conflict):
            resumed.tick(run_id=first)
    else:
        resumed.release("operator", urgent, "deployment reconciled before start")
        assert resumed.tick(run_id=first)["run_id"] == first


def test_waiting_dependency_and_changed_digest_leave_job_queued(queue):
    dep = enqueue(queue, "dependency")
    child = enqueue(queue, "child", after=dep)
    with pytest.raises(Conflict, match="prerequisite"):
        queue.tick(run_id=child)
    assert queue.platform.calls == [] and [e.kind for e in queue.events(child)] == ["queued"]
    queue.tick()
    queue.platform.status = "COMPLETED"
    assert queue.tick()["status"] == "completed"
    queue.approved = lambda *_: ("child", "changed")
    before = list(queue.platform.calls)
    with pytest.raises(PermissionError):
        queue.tick(run_id=child)
    assert queue.platform.calls == before and queue.get(child)["status"] == "queued"
    queue.approved = approved
    assert queue.tick(run_id=child)["run_id"] == child


def test_withdrawn_prerequisite_preserves_existing_stop_rule(queue):
    dep = enqueue(queue, "dependency")
    child = enqueue(queue, "child", after=dep)
    queue.release("operator", dep, "withdrawn before start")
    assert queue.tick(run_id=child)["status"] == "stopped"
    assert queue.events(child)[-1].kind == "prerequisite_incomplete"
    with pytest.raises(Conflict):
        queue.tick(run_id=child)
    assert not queue.platform.calls


def test_only_exact_ids_in_this_queue_are_selectable(queue, tmp_path):
    local = enqueue(queue, "local")
    other = Controller(tmp_path / "other.db", LocalPlatform(), approved)
    foreign = enqueue(other, "foreign")
    for run_id in (foreign, str(uuid4()), local[:-1], "", "local"):
        with pytest.raises(Conflict):
            queue.tick(run_id=run_id)
    assert queue.platform.calls == [] and queue.get(local)["status"] == "queued"


def test_competing_selectors_share_one_worker(queue):
    targets = [enqueue(queue, name) for name in ("one", "two")]
    barrier = Barrier(2)

    def advance(target):
        handle = Controller(queue.database, queue.platform, approved)
        barrier.wait(timeout=5)
        try:
            return handle.tick(run_id=target)["run_id"]
        except Conflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [rid for rid in pool.map(advance, targets) if rid]
    assert len(winners) == 1
    assert [value for kind, value in queue.platform.calls if kind == "start"] == winners
    assert queue.tick()["run_id"] == winners[0]


def test_concurrent_default_tick_observes_selected_job_after_lock(queue, monkeypatch):
    earlier, urgent = enqueue(queue, "earlier"), enqueue(queue, "urgent")
    entered_deploy, allow_deploy, tick_called = Event(), Event(), Event()
    original_deploy = queue.platform.deploy

    def hold_deploy(slug):
        entered_deploy.set()
        assert allow_deploy.wait(timeout=5)
        original_deploy(slug)

    def normal_tick():
        handle = Controller(queue.database, queue.platform, approved)
        tick_called.set()
        return handle.tick()

    monkeypatch.setattr(queue.platform, "deploy", hold_deploy)
    with ThreadPoolExecutor(max_workers=2) as pool:
        selected = pool.submit(queue.tick, run_id=urgent)
        assert entered_deploy.wait(timeout=5)
        default = pool.submit(normal_tick)
        try:
            assert tick_called.wait(timeout=5)
        finally:
            allow_deploy.set()
        assert selected.result()["run_id"] == default.result()["run_id"] == urgent
    assert queue.get(earlier)["status"] == "queued"
    assert [v for k, v in queue.platform.calls if k == "start"] == [urgent]


def test_cli_target_conflict_and_default_observation(queue, tmp_path, monkeypatch, capsys):
    config = tmp_path / ".env.controller"
    config.mkdir()
    (config / "approvals.json").write_text(json.dumps({"team": "fixture", "device_set": "sim-1", "approved": {}}))
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "OfficialPlatform", lambda *_: queue.platform)
    monkeypatch.setattr(cli, "Controller", lambda *_: queue)
    first, urgent = enqueue(queue, "first"), enqueue(queue, "urgent")
    monkeypatch.setattr(sys, "argv", ["controller", "tick", "--run-id", urgent])
    assert cli.main() == 0 and json.loads(capsys.readouterr().out)["run_id"] == urgent
    assert cli.main() == 1 and json.loads(capsys.readouterr().err)["error"] == "selection_conflict"
    monkeypatch.setattr(sys, "argv", ["controller", "tick"])
    assert cli.main() == 0 and json.loads(capsys.readouterr().out)["run_id"] == urgent
    assert queue.get(first)["status"] == "queued"
    monkeypatch.setattr(sys, "argv", ["controller", "watch"])
    queue.platform.status = "COMPLETED"
    assert cli.main() == 0 and json.loads(capsys.readouterr().out)["run_id"] == urgent


def test_lost_resume_receipt_keeps_selected_reservation(queue, monkeypatch):
    pending, held = enqueue(queue, "pending"), enqueue(queue, "held")
    queue.tick(run_id=held)
    queue.platform.status = "PAUSED"
    queue.tick()

    def lost_resume(*args):
        raise TimeoutError

    monkeypatch.setattr(queue.platform, "resume", lost_resume, raising=False)
    with pytest.raises(TimeoutError):
        queue.respond("operator", held, "node/1", {}, "answer")
    assert queue.events(held)[-1].kind == "resume_intent"
    with pytest.raises(Conflict, match="reservation"):
        queue.tick(run_id=pending)
    assert queue.tick()["status"] == "blocked"
    assert queue.get(pending)["status"] == "queued"
    assert [v for k, v in queue.platform.calls if k == "start"] == [held]


@pytest.mark.parametrize("field", ["remote", "form"])
def test_queued_label_with_existing_remote_or_form_is_not_untouched(queue, field):
    pending, held = enqueue(queue, "pending"), enqueue(queue, "held")
    # Model a partially reconciled historical row with a queued label but existing run state.
    with queue._db() as db:
        db.execute(
            f"UPDATE controller_jobs SET {field}=? WHERE id=?", ("remote-" + held if field == "remote" else "{}", held)
        )
    for rid in (pending, held):
        with pytest.raises(Conflict, match="reservation"):
            queue.tick(run_id=rid)
    assert queue.tick()["run_id"] == held
    assert all(kind == "observe" for kind, _ in queue.platform.calls)
