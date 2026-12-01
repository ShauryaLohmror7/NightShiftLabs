"""Integration with B02, B03, B04, A03/A04 and the local scientific verifier."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from datetime import UTC, datetime
from statistics import mean

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("nightshift.api", reason="Combined A/B acceptance requires B02 backend")

from nightshift.api import Services, create_app
from nightshift.capabilities import catalog
from nightshift.contracts import Action, Condition, ExperimentResult, LabState, WorkflowPlan
from nightshift.events import stream_events
from nightshift.intake import extract_spec
from nightshift.local_execution import respond_mock, start_mock
from nightshift.planning import build_plan, plan_from_actions
from nightshift.storage import Conflict, SQLiteStore


PRACTICE = (
    "Collect rack_label (text). Ask the operator to move plate fixture-plate from IN_1 to READER. "
    "Read B3, F7 at 492 nm. Calculate the mean absorbance. RESULT keys: rack_label, readings, mean."
)
BASE = "http://127.0.0.1:8100"


def documents(text=PRACTICE):
    spec = extract_spec("independent", text)
    return spec, build_plan(spec, catalog("sim-1"))


def install(store, spec, plan, *, mode="local_mock"):
    store.create_experiment(spec.experiment_id, spec.protocol_text, mode)
    store.save_spec(spec)
    store.append_plan(plan)
    store.create_run("trial", spec.experiment_id, plan.plan_version, mode)


@pytest.fixture
def store(tmp_path):
    db = SQLiteStore(tmp_path / "bench.sqlite3")
    yield db
    db.close()


def test_independent_http_workflow_survives_reopen_and_recomputes(tmp_path):
    path = tmp_path / "independent.sqlite3"

    def client():
        services = Services(
            extract_spec=extract_spec,
            plan=lambda spec, previous, reason: build_plan(spec, catalog("sim-1")),
            start_mock=start_mock,
            respond_mock=respond_mock,
        )
        return TestClient(create_app(db_path=path, services=services), base_url=BASE)

    def answer(api, form, answers, key):
        return api.post(
            run + "/operator-responses",
            json={"form_id": form["form_id"], "answers": answers},
            headers={"Idempotency-Key": key},
        )

    with client() as api:
        exp = api.post("/api/experiments", json={"protocol_text": PRACTICE, "mode": "local_mock"})
        assert exp.status_code == 201
        exp_path = "/api/experiments/" + exp.json()["experiment_id"]
        response = api.post(exp_path + "/plan", json={})
        assert response.status_code == 201, response.text
        plan = WorkflowPlan.model_validate_json(response.content)
        start = partial(
            api.post,
            exp_path + "/execute",
            headers={"Idempotency-Key": "practice"},
            json={"plan_version": plan.plan_version},
        )
        receipt = start()
        assert receipt.status_code == 202 and start().json() == receipt.json()
        run_id = receipt.json()["run_id"]
        run = "/api/runs/" + run_id
        form = api.get(run).json()["pending_form"]
        assert form == {"form_id": form["form_id"], **plan.actions[0].form.model_dump()}
        assert answer(api, form, {"rack_label": False}, "bad").status_code == 422
        second = answer(api, form, {"rack_label": "rack-E9"}, "label")
        assert second.status_code == 200 and second.json()["status"] == "awaiting_operator"
        transfer = second.json()["pending_form"]
        assert transfer == {"form_id": transfer["form_id"], **plan.actions[2].form.model_dump()}
        assert transfer["form_id"] != form["form_id"]
        assert api.get(run + "/report").status_code == 409

    db = SQLiteStore(path)
    try:
        db.append_plan(
            plan.model_copy(
                update={
                    "plan_version": "later-review",
                    "parent_version": plan.plan_version,
                    "reason": "Second candidate under review",
                }
            )
        )
        cursor = db.latest_sequence(run_id)
        assert not any(e.action_id == plan.actions[4].action_id for e in db.read_events(run_id))
    finally:
        db.close()

    with client() as api:
        assert api.get(run).json()["pending_form"] == transfer
        assert answer(api, form, {"rack_label": "rack-E9"}, "label").json() == second.json()
        assert answer(api, form, {"rack_label": "changed"}, "label").status_code == 409
        final = answer(api, transfer, {}, "confirm-move")
        assert final.status_code == 200 and final.json()["status"] == "completed", final.text
        assert answer(api, transfer, {}, "confirm-move").json() == final.json()
        report = ExperimentResult.model_validate_json(api.get(run + "/report").content)
        assert report.plan_version == plan.plan_version
        assert (report.source, report.verification) == ("local_mock", "passed")

    db = SQLiteStore(path)
    try:
        events = db.read_events(run_id)
        assert [e.sequence for e in events] == list(range(1, len(events) + 1))
        assert all(e.source == "local_mock" and e.timestamp.utcoffset().total_seconds() == 0 for e in events)
        reads = [
            e
            for e in events
            if e.kind == "local.action_observed" and e.device_id == "reader" and "readings" in e.payload["outputs"]
        ]
        (read,) = reads
        assert read.payload["basis"] == "synthetic_fixture" and read.plate_id == "fixture-plate"
        ods = read.payload["outputs"]["readings"]
        assert ods == {"B3": 0.0015, "F7": 0.0067}
        assert report.result == {"rack_label": "rack-E9", "readings": ods, "mean": mean(ods.values())}
        assert all(ids and set(ids) <= {e.event_id for e in events} for ids in report.evidence_by_requirement.values())

        async def reconnect():
            return [frame async for frame in stream_events(db.read_events, run_id, after=cursor, follow=False)]

        frames = asyncio.run(reconnect())
        assert [int(f.splitlines()[0][4:]) for f in frames] == list(range(cursor + 1, len(events) + 1))
        assert db.get_report(run_id) == report
    finally:
        db.close()


@pytest.mark.parametrize(("kind", "op"), [("compute", "unreviewed_curve"), ("device", "washer_controller.clean")])
def test_unsupported_operation_blocks_before_first_form(store, kind, op):
    spec, plan = documents()
    bad = plan.actions[-1].model_copy(update={"operation": op, "kind": kind, "resources": ("reader",)})
    plan = plan.model_copy(update={"actions": (*plan.actions[:-1], bad)})
    install(store, spec, plan)
    start_mock(store, "trial", plan)
    assert store.get_run("trial")["status"] == "blocked" and store.get_report("trial") is None
    blocked = store.read_events("trial")[-1]
    assert blocked.kind == "run.blocked" and blocked.action_id == bad.action_id and op in blocked.payload["reason"]
    assert not any(e.kind == "operator.requested" for e in store.read_events("trial"))


def test_unsupported_repeat_and_missing_fixture_block(store):
    spec, plan = documents()
    action = plan.actions[-1]
    cond = Condition(action_id=action.action_id, field="mean", equals=0.1)
    repeated = action.model_copy(update={"repeat_until": cond, "max_iterations": 2})
    plan = plan.model_copy(update={"actions": (*plan.actions[:-1], repeated)})
    install(store, spec, plan)
    start_mock(store, "trial", plan)
    assert "bounded repeats" in store.read_events("trial")[-1].payload["reason"]


def test_guardian_blocks_empty_reader(store):
    spec, plan = documents("Read B3, F7 at 492 nm. Calculate the mean absorbance. RESULT keys: mean.")
    install(store, spec, plan)
    start_mock(store, "trial", plan)
    blocked = store.read_events("trial")[-1]
    assert blocked.kind == "run.blocked"
    assert any(i["rule_id"] == "location.required" for i in blocked.payload["issues"])


def test_platform_run_refused_without_writes(store):
    spec, plan = documents()
    install(store, spec, plan, mode="platform")
    with pytest.raises(Conflict):
        start_mock(store, "trial", plan)
    with pytest.raises(Conflict):
        respond_mock(store, "trial", "form", {})
    assert store.latest_sequence("trial") == 0


def test_concurrent_callback_resume_once_and_conflict(store, tmp_path):
    spec, plan = documents("Collect lot (text). RESULT keys: lot.")
    install(store, spec, plan)
    start_mock(store, "trial", plan)
    form_id = store.get_run("trial")["pending_form"]["form_id"]

    def consume(_):
        conn = SQLiteStore(tmp_path / "bench.sqlite3")
        try:
            respond_mock(conn, "trial", form_id, {"lot": "actual-entered-text"})
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(consume, range(2)))
    with pytest.raises(Conflict):
        respond_mock(store, "trial", form_id, {"lot": "different"})
    assert sum(e.kind == "operator.answered" for e in store.read_events("trial")) == 1
    assert store.get_report("trial").result == {"lot": "actual-entered-text"}


def test_repeat_until_uses_new_form_ids_and_exhaustion_blocks(store):
    text = "Ask for ready (yes/no) until ready is true, at most 2 times. RESULT keys: ready."
    spec, plan = documents(text)
    install(store, spec, plan)
    start_mock(store, "trial", plan)
    ids = []
    for _ in range(2):
        form = store.get_run("trial")["pending_form"]
        assert form is not None, store.read_events("trial")[-1]
        ids.append(form["form_id"])
        respond_mock(store, "trial", form["form_id"], {"ready": False})
    assert ids[0] != ids[1] and store.get_run("trial")["status"] == "blocked"
    assert store.get_report("trial") is None


@pytest.mark.parametrize("explicit_unit", [False, True])
def test_wash_recomputes_full_plate_or_preserves_guardian_block(store, explicit_unit):
    _, base = documents("Collect lot (text). Read all 96 wells at 492 nm. RESULT keys: lot, readings.")
    spec = extract_spec(
        "independent",
        "Collect lot (text). Read all 96 wells at 492 nm. "
        f"Flag optical densities above 0.0095{' OD' if explicit_unit else ''} in a wash check. "
        "RESULT keys: lot, readings, passed, mean, above_threshold.",
    )
    capture, retract, read = base.actions
    capture = capture.model_copy(update={"requirement_ids": ("r1", "r4")})
    read = read.model_copy(update={"requirement_ids": ("r2", "r2.q1", "r4")})

    def ref(action, field):
        return {"action_id": action.action_id, "field": field}

    wash = Action(
        action_id="wash",
        kind="compute",
        operation="science.wash_result",
        requirement_ids=("r3", "r3.q1", "r4") if explicit_unit else ("r3", "r4"),
        depends_on=(capture.action_id, read.action_id),
        parameters={
            "barcode": ref(capture, "lot"),
            "readings": ref(read, "readings"),
            "wavelength_nm": ref(read, "wavelength_nm"),
            "threshold": 0.0095,
        },
        expected_effects={
            "output_keys": ["passed", "mean", "above_threshold"],
            "quantity_bindings": {"r3.q1": "threshold"} if explicit_unit else {},
        },
    )
    plan = plan_from_actions(spec, catalog("sim-1"), (capture, retract, read, wash))
    state = LabState(
        timestamp=datetime.now(UTC),
        source="local_mock",
        connection="connected",
        resource_states={"reader.carrier": "extended"},
        plate_locations={"inert": "READER"},
        evidence_ids=("fixture/inert",),
    )
    install(store, spec, plan)
    start_mock(store, "trial", plan, state=state)
    if explicit_unit and store.get_run("trial")["status"] == "blocked":
        issues = store.read_events("trial")[-1].payload["issues"]
        assert [(i["rule_id"], i["action_id"]) for i in issues if i["severity"] != "warning"] == [
            ("requirement.quantity", "wash")
        ]
        assert store.get_report("trial") is None
        return
    form = store.get_run("trial")["pending_form"]
    assert form is not None, store.read_events("trial")[-1]
    respond_mock(store, "trial", form["form_id"], {"lot": "Q"})
    report = store.get_report("trial")
    assert report is not None, store.read_events("trial")[-1]
    assert report.run_status == "completed" and report.verification == "failed"
    assert report.result["above_threshold"] == ["H12"] and report.result["passed"] is False
    assert report.result["mean"] == mean(report.result["readings"].values())


def test_storage_failure_at_report_rolls_back_form_evidence_and_receipt(store, monkeypatch):
    spec, plan = documents("Collect lot (text). RESULT keys: lot.")
    install(store, spec, plan)
    start_mock(store, "trial", plan)
    pending = store.get_run("trial")
    events = store.read_events("trial")
    form_id = pending["pending_form"]["form_id"]

    def fail(_report):
        message = "test database write failure"
        raise OSError(message)

    with monkeypatch.context() as patch:
        patch.setattr(store, "save_report", fail)
        with pytest.raises(OSError):
            respond_mock(store, "trial", form_id, {"lot": "resumed"})
    assert store.get_run("trial") == pending and store.read_events("trial") == events
    assert store.get_report("trial") is None
    respond_mock(store, "trial", form_id, {"lot": "resumed"})
    assert store.get_report("trial").result == {"lot": "resumed"}


def test_shaker_wait_and_projection_use_local_observations(store):
    spec = extract_spec(
        "shaker-practice", "Mix the plate on the shaker for 20 s at 680 rpm. Wait for 0.25 minutes. RESULT keys: speed."
    )
    secure = Action(
        action_id="clamp",
        kind="device",
        operation="clamp_controller.secure",
        resources=("bioshake",),
        requirement_ids=("r1",),
    )
    shake = Action(
        action_id="mix",
        kind="device",
        operation="shaker_controller.start_for_time",
        resources=("bioshake",),
        depends_on=("clamp",),
        parameters={"speed": 680, "duration": 20, "acceleration": 5},
        requirement_ids=("r1", "r1.q1", "r1.q2"),
        expected_effects={"quantity_bindings": {"r1.q1": "duration", "r1.q2": "speed"}},
    )
    release = Action(
        action_id="release",
        kind="device",
        operation="clamp_controller.release",
        resources=("bioshake",),
        depends_on=("mix",),
        requirement_ids=("r1",),
    )
    wait = Action(
        action_id="settle",
        kind="wait",
        operation="wait",
        depends_on=("release",),
        parameters={"duration_s": 15},
        requirement_ids=("r2", "r2.q1"),
        expected_effects={"quantity_bindings": {"r2.q1": "duration_s"}},
    )
    project = Action(
        action_id="project",
        kind="compute",
        operation="result.project",
        depends_on=("mix", "settle"),
        parameters={"fields": {"speed": {"action_id": "mix", "field": "speed_rpm"}}},
        expected_effects={"output_keys": ["speed"]},
        requirement_ids=("r3",),
    )
    plan = plan_from_actions(spec, catalog("sim-1"), (secure, shake, release, wait, project))
    install(store, spec, plan)
    state = LabState(
        timestamp=datetime.now(UTC),
        source="local_mock",
        connection="connected",
        resource_states={"bioshake.clamp": "released", "bioshake.idle": True, "bioshake.eco_mode": False},
        plate_locations={"inert": "BIOSHAKE"},
        evidence_ids=("fixture/shaker",),
    )
    start_mock(store, "trial", plan, state=state)
    report = store.get_report("trial")
    assert report is not None, store.read_events("trial")[-1]
    assert report.result == {"speed": 680} and report.verification == "passed"
    (settle,) = [e for e in store.read_events("trial") if e.action_id == wait.action_id]
    assert settle.payload["outputs"] == {"simulated_duration_s": 15}


@pytest.mark.parametrize("ready", [True, False])
def test_equality_branch_uses_submitted_field(store, ready):
    spec = extract_spec(
        "branch",
        "Collect ready (yes/no). Extend the empty carrier if ready is true or retract it "
        "if ready is false. RESULT keys: ready, carrier_retracted.",
    )
    _, form_plan = documents("Collect ready (yes/no). RESULT keys: ready.")
    question = form_plan.actions[0].model_copy(update={"requirement_ids": ("r1", "r3")})
    branches = [
        Action(
            action_id=verb,
            kind="device",
            operation=f"carrier_controller.{verb}",
            resources=("reader",),
            requirement_ids=("r2", "r3"),
            depends_on=(question.action_id,),
            when=Condition(action_id=question.action_id, field="ready", equals=condition),
            expected_effects={"output_keys": ["carrier_retracted"]},
        )
        for verb, condition in [("extend", True), ("retract", False)]
    ]
    plan = plan_from_actions(spec, catalog("sim-1"), (question, *branches))
    install(store, spec, plan)
    start_mock(store, "trial", plan)
    form = store.get_run("trial")["pending_form"]
    assert form is not None, store.read_events("trial")[-1]
    respond_mock(store, "trial", form["form_id"], {"ready": ready})
    events = store.read_events("trial")
    (skipped,) = [e.action_id for e in events if e.kind == "action.skipped"]
    assert skipped == ("retract" if ready else "extend")
    report = store.get_report("trial")
    assert report is not None, events[-1]
    assert report.verification == "passed" and report.result == {"ready": ready, "carrier_retracted": not ready}
