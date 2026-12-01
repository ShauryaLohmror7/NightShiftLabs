from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from nightshift.contracts import (
    DeviceCapability,
    ErrorEnvelope,
    ExecutionEvent,
    ExperimentResult,
    ExperimentSpec,
    LabState,
    Schedule,
    ValidationIssue,
    ValidationResult,
    WorkflowPlan,
)
from nightshift.orchestration import (
    Checkpoint,
    Limits,
    ObservationBatch,
    QueueController,
    Services,
    observe_run,
    orchestrate,
)

FIXTURES = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures"


def fixture(cls):
    return cls.model_validate_json((FIXTURES / f"{cls.__name__}.json").read_bytes())


def passed(plan):
    return ValidationResult(plan_version=plan.plan_version, status="passed", issues=())


def issue(rule="plan.operation", actual="extend", severity="error"):
    return ValidationIssue(
        rule_id=rule,
        severity=severity,
        action_id="close-carrier",
        expected="retract",
        actual=actual,
        source_ref="r1",
        remediation="Revise the named action.",
    )


def rejected(plan, problem, status="failed"):
    return ValidationResult(plan_version=plan.plan_version, status=status, issues=(problem,))


class Bench:
    """Synthetic carrier example with actual local observations and no device imports."""

    def __init__(self, path):
        self.spec = fixture(ExperimentSpec)
        self.plan = fixture(WorkflowPlan)
        self.schedule = fixture(Schedule)
        self.state = fixture(LabState).model_copy(update={"connection": "connected"})
        self.snapshots = []
        self.runner = Mock()
        self.runner.submit.return_value = "local-receipt"
        self.runner.observe.side_effect = self.observe
        self.services = Services(
            extract_spec=lambda *_: self.spec,
            build_plan=lambda *_, **kw: self.plan,
            validate=lambda spec, plan, caps, state, *, schedule=None: passed(plan),
            local_mock=lambda spec, plan, *args: passed(plan),
            chaos=lambda spec, plan, *args: passed(plan),
            schedule=lambda plan, state: self.schedule.model_copy(update={"plan_version": plan.plan_version}),
            compile_plan=lambda spec, plan, validation, out: {"actions": [a.action_id for a in plan.actions]},
            check=lambda spec, plan, schedule, artifact: passed(plan),
            local_executor=self.runner,
            verify=lambda spec, plan, batch: fixture(ExperimentResult).model_copy(
                update={
                    "run_id": batch.run_id,
                    "plan_version": plan.plan_version,
                    "source": batch.source,
                }
            ),
        )
        self.path = path

    def observe(self, receipt, after, *, source="local_mock", version=None, status="stopped"):
        version = version or self.runner.submit.call_args.args[0].plan.plan_version
        event = fixture(ExecutionEvent).model_copy(
            update={
                "run_id": receipt,
                "sequence": after + 1,
                "source": source,
                "plan_version": version,
                "kind": "carrier_observation",
                "payload": {"carrier_retracted": True},
            }
        )
        return ObservationBatch(run_id=receipt, plan_version=version, source=source, status=status, events=(event,))

    def run(self, **kw):
        return orchestrate(
            self.spec.experiment_id,
            self.spec.protocol_text,
            run_id="run-a02",
            output_dir=self.path,
            capabilities=(fixture(DeviceCapability),),
            services=self.services,
            state=self.state,
            **({"checkpoint": self.snapshots.append} | kw),
        )

    def revise(self, previous, operation):
        v = int(previous.plan_version[1:]) + 1 if previous else 1
        action = self.plan.actions[0].model_copy(update={"operation": operation})
        return self.plan.model_copy(
            update={
                "actions": (action,),
                "plan_version": f"v{v}",
                "parent_version": previous.plan_version if previous else None,
                "changed_action_ids": (action.action_id,),
                "reason": "Repair local rejection" if previous else "Initial",
            }
        )


@pytest.fixture
def bench(tmp_path):
    return Bench(tmp_path)


def test_invalid_plan_repaired_and_history_round_trips(bench):
    expected = issue()
    calls = []

    def build(spec, capabilities, *, previous, issues):
        calls.append((spec, previous, issues))
        return bench.revise(previous, "extend" if not previous else bench.plan.actions[0].operation)

    def validate(spec, plan, capabilities, state, *, schedule=None):
        if plan.actions[0].operation == "extend":
            return rejected(plan, expected)
        if schedule:
            assert schedule.plan_version == plan.plan_version
        return passed(plan)

    bench.services = replace(bench.services, build_plan=build, validate=validate)
    result = bench.run()
    assert result.stage == "REPORT"
    assert result.report.verification == "unverified"
    assert result.report.run_status == "stopped"
    assert result.spec == calls[0][0] == calls[1][0] == bench.spec
    assert calls[1][1:] == (result.versions[0], (expected,))
    assert [(p.plan_version, p.parent_version) for p in result.versions] == [("v1", None), ("v2", "v1")]
    assert result.repairs == 1
    assert [s.stage for s in bench.snapshots] == [
        "INTAKE",
        "PLAN",
        "VALIDATE",
        "PLAN",
        "VALIDATE",
        "LOCAL_MOCK",
        "CHAOS",
        "SCHEDULE",
        "REVALIDATE",
        "COMPILE",
        "CHECK",
        "APPROVAL",
        "EXECUTE",
        "OBSERVE",
        "VERIFY",
        "REPORT",
    ]
    assert [e.sequence for e in result.events] == list(range(1, len(result.events) + 1))
    assert len({e.event_id for e in result.events}) == len(result.events)
    assert {e.source for e in result.events} == {"local_mock"}
    (failure,) = (e for e in result.events if e.kind == "orchestration.rejection")
    assert failure.plan_version == "v1"
    assert failure.payload["error"]["issues"] == [expected.model_dump(mode="json")]
    assert result.events[-1].plan_version == "v2"
    assert Checkpoint.model_validate_json(result.model_dump_json()) == result
    assert next(s for s in bench.snapshots if s.stage == "EXECUTE").execution_key
    assert next(s for s in bench.snapshots if s.stage == "OBSERVE").receipt == "local-receipt"


@pytest.mark.parametrize(
    ("change", "code", "attempts"),
    [
        ("metadata", "repeated_plan", 2),
        ("same_failure", "repeated_failure", 2),
        ("new_failure", "plan_budget", 3),
    ],
)
def test_bounded_bad_plans(bench, change, code, attempts):
    def build(spec, caps, *, previous, issues):
        operation = "bad" if change == "metadata" else f"bad-{len(calls)}"
        calls.append(operation)
        return bench.revise(previous, operation)

    calls = []
    bench.services = replace(
        bench.services,
        build_plan=build,
        validate=lambda spec, plan, *a, **k: rejected(
            plan, issue(actual=plan.plan_version if change == "new_failure" else "bad")
        ),
    )
    out = bench.run()
    assert (out.stage, out.owner, out.error.code) == ("BLOCKED", "planning", code)
    assert len(calls) == attempts == len(out.versions)
    bench.runner.submit.assert_not_called()


def test_immutable_inputs_and_previous_revisions(bench):
    def plan(spec, caps, *, previous, issues):
        object.__setattr__(spec, "requirements", ())
        if previous:
            previous.actions[0].expected_effects.clear()
        caps[0].parameters_schema.clear()
        return bench.revise(previous, "extend" if not previous else "retract")

    def validate(spec, plan, caps, state, **kw):
        assert spec == bench.spec and caps == (fixture(DeviceCapability),)
        state.resource_states.clear()
        return rejected(plan, issue()) if plan.plan_version == "v1" else passed(plan)

    bench.services = replace(bench.services, build_plan=plan, validate=validate)
    out = bench.run()
    assert out.stage == "REPORT"
    assert out.spec == bench.spec == fixture(ExperimentSpec)
    assert out.versions[0].actions[0].expected_effects == {"carrier": "retracted"}
    assert bench.state.resource_states


@pytest.mark.parametrize(
    ("rule", "owner"),
    [
        ("state.carrier.unknown", "workcell"),
        ("capability.missing", "capabilities"),
        ("intake.ambiguity", "intake"),
    ],
)
def test_unresolved_issue_routed_without_retry(bench, rule, owner):
    problem = issue(rule, actual=None, severity="unknown")
    bench.services = replace(bench.services, validate=lambda spec, plan, *a: rejected(plan, problem, "blocked"))
    out = bench.run()
    assert (out.stage, out.owner, out.repairs) == ("BLOCKED", owner, 0)
    assert out.error.issues == (problem,)
    bench.runner.submit.assert_not_called()


def test_ambiguity_goes_back_to_intake_with_original_spec(bench):
    spec = bench.spec.model_copy(update={"ambiguities": ("Which carrier?",)})
    plan = Mock()
    bench.services = replace(bench.services, extract_spec=lambda *args: spec, build_plan=plan)
    out = bench.run()
    assert (out.stage, out.error.code, out.owner, out.spec) == ("BLOCKED", "ambiguity", "intake", spec)
    plan.assert_not_called()
    assert not out.events  # No wire event can name an as-yet nonexistent version.


@pytest.mark.parametrize("kind", ["schedule", "compiler"])
def test_scoped_repair_and_recheck(bench, kind):
    problem = issue(f"{kind}.conflict")
    if kind == "schedule":

        def validate(spec, plan, caps, state, *, schedule=None):
            if schedule and schedule.intervals[0].end_s == 1:
                return rejected(plan, problem)
            return passed(plan)

        def fix(plan, state, previous, error):
            assert error.issues == (problem,)
            interval = previous.intervals[0].model_copy(update={"end_s": 2.0})
            return previous.model_copy(update={"intervals": (interval,)})

        bench.services = replace(bench.services, validate=validate, repair_schedule=fix)
    else:

        def check(spec, plan, schedule, artifact):
            return passed(plan) if artifact.get("repaired") else rejected(plan, problem)

        def fix(spec, plan, validation, output_dir, error):
            assert error.issues == (problem,)
            return {"repaired": True}

        bench.services = replace(bench.services, check=check, repair_compilation=fix)
    out = bench.run()
    assert (out.stage, out.repairs, len(out.versions)) == ("REPORT", 1, 1)
    stages = [s.stage for s in bench.snapshots]
    assert stages.count("REVALIDATE" if kind == "schedule" else "CHECK") == 2
    assert stages.count("CHAOS") == 1
    bench.runner.submit.assert_called_once()


@pytest.mark.parametrize("gate", ["validate", "local_mock", "chaos", "check"])
def test_stale_gate_version(bench, gate):
    old = passed(bench.plan).model_copy(update={"plan_version": "old"})
    bench.services = replace(bench.services, **{gate: lambda *a, **kw: old})
    out = bench.run()
    assert out.stage == "BLOCKED" and out.error.code == "version_mismatch"
    bench.runner.submit.assert_not_called()


def test_structured_compiler_error_preserved(bench):
    error = ErrorEnvelope(
        code="unsupported_operation", message="Compiler needs a reviewed template.", issues=(issue(),)
    )
    bench.services = replace(bench.services, compile_plan=lambda *args: error)
    out = bench.run()
    assert (out.stage, out.owner, out.error) == ("BLOCKED", "compiler", error)
    bench.runner.submit.assert_not_called()


@pytest.mark.parametrize(
    ("options", "code"),
    [
        ({"tokens_used": None, "limits": Limits(max_tokens=10)}, "usage_unavailable"),
        ({"tokens_used": iter([0, 0, 11]).__next__, "limits": Limits(max_tokens=10)}, "token_budget"),
        ({"clock": iter([0.0, 0.0, 121.0]).__next__}, "time_budget"),
        ({"tokens_used": iter([2, 1]).__next__}, "usage_unavailable"),
    ],
)
def test_budget_blocks_future_calls(bench, options, code):
    out = bench.run(**options)
    assert (out.stage, out.error.code) == ("BLOCKED", code)
    bench.runner.submit.assert_not_called()


def test_platform_requires_controller_and_bound_permission(bench):
    out = bench.run(mode="platform")
    assert out.error.code == "unauthorized"
    bench.runner.submit.assert_not_called()
    controller = Mock()
    bench.services = replace(bench.services, controller=controller)
    assert bench.run(mode="platform").error.code == "state_unknown"
    controller.authorize.assert_not_called()
    bench.state = bench.state.model_copy(update={"source": "platform"})
    controller.authorize.return_value = False
    out = bench.run(mode="platform")
    (request,) = controller.authorize.call_args.args
    assert request.plan == out.versions[-1] and request.idempotency_key == out.execution_key
    assert out.error.code == "unauthorized"
    controller.submit.assert_not_called()
    bench.runner.submit.assert_not_called()


def test_authorized_controller_stub_only_receives_platform_dispatch(bench):
    controller = Mock()
    controller.authorize.return_value = True
    controller.submit.return_value = "stub-receipt"
    controller.observe.side_effect = lambda receipt, after: bench.observe(
        receipt, after, source="platform", version="v1"
    )
    bench.state = bench.state.model_copy(update={"source": "platform"})
    bench.services = replace(bench.services, controller=controller)
    out = bench.run(mode="platform")
    assert out.stage == "REPORT" and out.receipt == "stub-receipt"
    (observed,) = out.observations
    assert (observed.source, observed.sequence, observed.run_id) == ("platform", 1, out.receipt)
    assert all(e.source == "local_mock" and e.run_id == out.run_id for e in out.events)
    assert controller.submit.call_args == controller.authorize.call_args
    bench.runner.submit.assert_not_called()
    bench.run()
    controller.submit.assert_called_once()
    bench.runner.submit.assert_called_once()


@pytest.mark.parametrize("point", ["submit", "observe", "verify"])
def test_uncertain_execution_never_redispatched(bench, point):
    error = RuntimeError("sensitive exception detail")
    if point == "verify":
        bench.services = replace(bench.services, verify=Mock(side_effect=error))
    else:
        getattr(bench.runner, point).side_effect = error
    out = bench.run()
    assert out.stage == "BLOCKED"
    assert out.report is None and out.error.code == "adapter_error"
    assert "sensitive exception detail" not in out.model_dump_json()
    assert out.execution_key
    if point != "submit":
        assert out.receipt == "local-receipt"
    bench.runner.submit.assert_called_once()


def test_checkpoint_failure_before_dispatch_stops_all_work(bench):
    def save(snapshot):
        if snapshot.stage == "EXECUTE":
            msg = "storage unavailable"
            raise OSError(msg)

    with pytest.raises(OSError, match="storage unavailable"):
        bench.run(checkpoint=save)
    bench.runner.submit.assert_not_called()


@pytest.mark.parametrize("invalid", [{"source": "platform"}, {"run_id": "unrelated"}, {"sequence": 900}])
def test_rejects_misattributed_evidence(bench, invalid):
    def malformed(*args):
        batch = bench.observe(*args)
        return batch.model_copy(update={"events": (batch.events[0].model_copy(update=invalid),)})

    bench.runner.observe.side_effect = malformed
    out = bench.run()
    assert out.error.code == "invalid_observation" and out.report is None
    bench.runner.submit.assert_called_once()


@pytest.mark.parametrize(
    ("keys", "refs", "expected"),
    [
        ({"carrier_retracted": True}, {"r1": ("fixture-event-1",)}, "REPORT"),
        ({"carrier_retracted": True}, {"unrelated-requirement": ("fixture-event-1",)}, "BLOCKED"),
        ({"carrier_retracted": True}, {"r1": ("unrelated",)}, "BLOCKED"),
    ],
)
def test_verification_binds_to_original_requirements_and_evidence(bench, keys, refs, expected):
    bench.runner.observe.side_effect = lambda *a: bench.observe(*a, status="completed")

    def verify(spec, plan, batch):
        return ExperimentResult(
            experiment_id=spec.experiment_id,
            plan_version=plan.plan_version,
            run_id=batch.run_id,
            source=batch.source,
            run_status="completed",
            verification="passed",
            result=keys,
            evidence_by_requirement=refs,
        )

    bench.services = replace(bench.services, verify=verify)
    out = bench.run()
    assert out.stage == expected
    if expected == "BLOCKED":
        assert out.error.code == "missing_evidence"


def test_schema_error_returns_to_planner_with_field_location(bench):
    def build(spec, caps, *, previous, issues):
        if not issues:
            return bench.plan.model_copy(update={"actions": ()})
        assert previous is None
        assert issues[0].actual["path"] == ["actions"]
        return bench.plan

    bench.services = replace(bench.services, build_plan=build)
    out = bench.run()
    assert out.stage == "REPORT" and out.repairs == 1
    assert out.versions == (bench.plan,)


def test_frozen_stress_response_drives_repair_and_keeps_evidence(bench):
    from nightshift.contracts import FaultScenario

    def build(spec, caps, *, previous, issues):
        if previous is not None:
            assert issues[0].actual["evidence_ids"] == ["local-fault-v1"]
            assert issues[0].action_id == bench.plan.actions[0].action_id
        return bench.revise(previous, "extend" if previous is None else "retract")

    def chaos(spec, plan, caps, state):
        row = {
            "scenario": fixture(FaultScenario).model_dump(mode="json"),
            "outcome": "failed" if plan.plan_version == "v1" else "passed",
            "evidence_ids": [f"local-fault-{plan.plan_version}"],
        }
        return {"source": "local_mock", "plan_version": plan.plan_version, "scenarios": [row]}

    bench.services = replace(bench.services, build_plan=build, chaos=chaos)
    out = bench.run()
    assert out.stage == "REPORT"
    attempts = [e.payload["scenarios"][0] for e in out.events if e.kind == "orchestration.stress_test"]
    assert attempts[0]["scenario"] == attempts[1]["scenario"]
    assert [row["outcome"] for row in attempts] == ["failed", "passed"]
    assert [row["evidence_ids"] for row in attempts] == [["local-fault-v1"], ["local-fault-v2"]]


def test_empty_stress_results_block_execution(bench):
    bench.services = replace(
        bench.services,
        chaos=lambda spec, plan, *args: {"plan_version": plan.plan_version, "source": "local_mock", "scenarios": []},
    )
    out = bench.run()
    assert out.stage == "BLOCKED" and out.error.issues[0].rule_id == "chaos.coverage"
    bench.runner.submit.assert_not_called()


def test_repair_budget_prevents_changed_schedule_loop(bench):
    def validate(spec, plan, caps, state, *, schedule=None):
        return rejected(plan, issue("schedule.conflict")) if schedule else passed(plan)

    fix = Mock()
    bench.services = replace(bench.services, validate=validate, repair_schedule=fix)
    out = bench.run(limits=Limits(max_repairs=0))
    assert (out.stage, out.error.code, out.owner) == ("BLOCKED", "repair_budget", "scheduling")
    fix.assert_not_called()
    bench.runner.submit.assert_not_called()


def test_controller_cannot_mutate_the_approved_request(bench):
    def authorize(request):
        request.artifact.clear()
        request.plan.actions[0].expected_effects.clear()
        return True

    controller = Mock()
    controller.authorize.side_effect = authorize
    controller.submit.return_value = "stub-receipt"
    controller.observe.side_effect = lambda receipt, after: bench.observe(
        receipt, after, source="platform", version="v1"
    )
    bench.services = replace(bench.services, controller=controller)
    bench.state = bench.state.model_copy(update={"source": "platform"})
    out = bench.run(mode="platform")
    assert out.stage == "REPORT"
    (submitted,) = controller.submit.call_args.args
    assert submitted.plan == bench.plan and submitted.artifact == {"actions": ["close-carrier"]}


def test_a15_queue_receipt_resumes_read_only_from_checkpoint(bench):
    queue = Mock(spec=["platform", "enqueue", "get", "events"])
    queue.platform.source = "platform"
    receipt = {"run_id": "queue-run", "plan_version": "v1", "source": "platform", "status": "queued"}
    queue.enqueue.return_value = receipt
    queue.get.side_effect = [receipt | {"status": "awaiting_operator"}, receipt | {"status": "stopped"}]

    def events(run_id, after):
        (event,) = bench.observe(run_id, after, source="platform", version="v1").events
        return [event.model_copy(update={"event_id": f"queue-{after + 1}"})]

    queue.events.side_effect = events
    authorization = Mock(return_value=True)
    adapter = QueueController(queue, "authenticated-actor", authorization)
    bench.state = bench.state.model_copy(update={"source": "platform"})
    bench.services = replace(bench.services, controller=adapter)
    pending = bench.run(mode="platform")
    assert pending.stage == "OBSERVE" and pending.execution_status == "awaiting_operator"
    assert pending.report is None
    restored = Checkpoint.model_validate_json(pending.model_dump_json())
    out = observe_run(restored, services=bench.services, checkpoint=bench.snapshots.append)
    assert (out.stage, out.execution_status, out.report.run_id) == ("REPORT", "stopped", "queue-run")
    assert [e.sequence for e in out.observations] == [1, 2]
    assert [c.kwargs["after"] for c in queue.events.call_args_list] == [0, 1]
    queue.enqueue.assert_called_once_with("authenticated-actor", bench.spec.experiment_id, "v1", out.execution_key)
    assert authorization.call_count == 2  # Approval gate and the queue mutation boundary.
    bench.runner.submit.assert_not_called()
    with pytest.raises(ValueError, match="pending execution"):
        observe_run(out, services=bench.services)


def test_adapter_can_apply_remaining_allowance_to_its_own_model_request(bench):
    from nightshift.orchestration import current_budget

    def build(*args, **kwargs):
        available = current_budget()
        assert 0 < available.timeout_s <= 120
        assert available.tokens_remaining == 7
        return bench.plan

    def submit(request):
        assert current_budget() is None
        return "bounded-local"

    bench.services = replace(bench.services, build_plan=build)
    bench.runner.submit.side_effect = submit
    done = bench.run(limits=Limits(max_tokens=10), tokens_used=lambda: 3)
    assert done.stage == "REPORT" and done.tokens_used == 3
    assert current_budget() is None


def test_platform_permission_revoked_at_enqueue(bench):
    queue = Mock(spec=["platform", "enqueue"])
    queue.platform.source = "platform"
    adapter = QueueController(queue, "fixture-actor", Mock(side_effect=[True, False]))
    bench.state = bench.state.model_copy(update={"source": "platform"})
    bench.services = replace(bench.services, controller=adapter)
    out = bench.run(mode="platform")
    assert out.blocked_at == "EXECUTE" and out.error.code == "unauthorized"
    queue.enqueue.assert_not_called()
    bench.runner.submit.assert_not_called()


def test_compiler_and_compile_repair_use_revalidated_schedule_then_resume(bench):
    validated = []
    compiled = []

    def validate(spec, plan, caps, state, *, schedule=None):
        if schedule:
            if schedule.intervals[0].end_s == 1:
                return rejected(plan, issue("schedule.conflict"))
            validated.append(schedule)
        return passed(plan)

    def revise_schedule(plan, state, previous, error):
        interval = previous.intervals[0].model_copy(update={"end_s": 7.0})
        return previous.model_copy(update={"intervals": (interval,)})

    def compile_plan(spec, plan, verdict, directory, *, schedule):
        compiled.append(schedule)
        return ErrorEnvelope(code="compiler.fixture", message="Compiler fixture requests one repair.")

    def repair_compilation(spec, plan, verdict, directory, error, *, schedule):
        assert error.code == "compiler.fixture"
        compiled.append(schedule)
        return {"repaired": True}

    bench.services = replace(
        bench.services,
        validate=validate,
        repair_schedule=revise_schedule,
        compile_plan=compile_plan,
        repair_compilation=repair_compilation,
    )
    bench.runner.observe.side_effect = None
    bench.runner.observe.return_value = ObservationBatch(
        run_id="local-receipt", plan_version=bench.plan.plan_version, source="local_mock", status="running", events=()
    )
    pending = bench.run()
    assert pending.stage == "OBSERVE" and pending.repairs == 2, pending.error
    schedule = pending.schedule
    assert schedule.intervals[0].end_s == 7.0
    assert validated == [schedule] and compiled == [schedule, schedule]
    assert compiled[0] is not compiled[1] and compiled[0] is not schedule
    assert [s.schedule.intervals[0].end_s for s in bench.snapshots if s.stage == "REVALIDATE"] == [1, 7]
    assert bench.runner.submit.call_args.args[0].schedule == schedule

    restored = Checkpoint.model_validate_json(pending.model_dump_json())
    bench.runner.observe.side_effect = bench.observe
    done = observe_run(restored, services=bench.services)
    assert done.stage == "REPORT" and done.schedule == restored.schedule == schedule
    assert compiled == [schedule, schedule] and restored.stage == "OBSERVE"
    bench.runner.submit.assert_called_once()


@pytest.mark.parametrize("repair", [False, True])
def test_stale_schedule_blocks_before_compiler(bench, repair):
    def stale(*_):
        return bench.schedule.model_copy(update={"plan_version": "prior-version"})

    def compile_plan(spec, plan, verdict, directory, *, schedule):
        pytest.fail("A stale schedule reached compilation")

    if repair:

        def reject_schedule(spec, plan, caps, state, *, schedule=None):
            return rejected(plan, issue("schedule.conflict")) if schedule else passed(plan)

        bench.services = replace(bench.services, validate=reject_schedule, repair_schedule=stale)
    else:
        bench.services = replace(bench.services, schedule=stale)
    bench.services = replace(bench.services, compile_plan=compile_plan)
    result = bench.run()
    assert (result.stage, result.blocked_at, result.error.code) == ("BLOCKED", "SCHEDULE", "version_mismatch")
    assert result.validation is None and all(s.stage != "COMPILE" for s in bench.snapshots)
    bench.runner.submit.assert_not_called()


def test_legacy_compiler_with_positional_name_keeps_its_call_shape(bench):
    received = []

    def legacy(spec, plan, verdict, schedule, **kwargs):
        received.append((schedule, kwargs))
        return {"actions": [a.action_id for a in plan.actions]}

    bench.services = replace(bench.services, compile_plan=legacy)
    assert bench.run().stage == "REPORT"
    assert received == [(bench.path, {})]
