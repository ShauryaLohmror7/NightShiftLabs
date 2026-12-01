import asyncio
import importlib
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from unittest.mock import AsyncMock, Mock

import pytest

from nightshift.compiler import CompiledWorkflow, compile_plan
from nightshift.contracts import Action, ErrorEnvelope, ExperimentSpec, ValidationResult, WorkflowPlan

FIXTURES = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures"
SPEC = ExperimentSpec.model_validate_json((FIXTURES / "ExperimentSpec.json").read_text())
PLAN = WorkflowPlan.model_validate_json((FIXTURES / "WorkflowPlan.json").read_text())
PASS = ValidationResult(plan_version="v1", status="passed", issues=())
OPTICS = dict(wavelength=492, reference_wavelength=0, bandwidth=10, flashes=10, settle_time=0, plate_layout="96")


def action(action_id, operation, *, kind="device", resources=("reader",), params=None, deps=(), **kwargs):
    return Action(
        action_id=action_id,
        operation=operation,
        kind=kind,
        parameters=params or {},
        requirement_ids=("r1",),
        resources=resources,
        depends_on=deps,
        **kwargs,
    )


def input_action(action_id, fields, **kwargs):
    schema = {"type": "object", "properties": fields, "required": list(fields)}
    return action(
        action_id,
        "operator.input",
        kind="operator",
        resources=("operator",),
        form={"prompt": "Record this operator's answer.", "fields_schema": schema},
        **kwargs,
    )


def ref(source, field):
    return {"action_id": source, "field": field}


def compile_actions(dest, actions, outputs, **kw):
    plan = WorkflowPlan(
        experiment_id=SPEC.experiment_id, plan_version="v1", reason="local test", actions=tuple(actions)
    )
    return compile_plan(SPEC.model_copy(update={"output_keys": tuple(outputs)}), plan, PASS, dest, **kw)


def require_package(package):
    assert isinstance(package, CompiledWorkflow), package
    for path in package.files:
        if path.suffix == ".py":
            compile(path.read_text(), str(path), "exec")
    return package


@pytest.fixture
def boundaries(monkeypatch):
    """First-slice public step fixtures on the contracts-only worker base."""
    modules = {}
    for component, names in {
        "reader": ("retract_carrier", "extend_carrier", "read_absorbance"),
        "bioshake": ("secure_clamp", "shake_plate", "release_clamp"),
    }.items():
        module = ModuleType("shared.steps." + component)
        for name in names:
            setattr(module, name, AsyncMock())
        modules[component] = module
        monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setenv("DEVICE_SET", "sim-7")
    return modules


def load(package, monkeypatch):
    """Import the real SDK-decorated deployment entrypoint, then invoke its user functions offline."""
    require_package(package)
    monkeypatch.syspath_prepend(str(package.directory / "src"))
    pkg = package.directory.name.replace("-", "_")
    entry = importlib.import_module(pkg + ".workflow")
    phases = {}
    for loc in package.action_map.values():
        module = importlib.import_module(pkg + "." + Path(loc.path).stem)
        flow = getattr(module, loc.function)
        assert flow.name.startswith("Phase: ")
        phases[loc.function] = module
        monkeypatch.setattr(entry, loc.function, flow.fn.__wrapped__)
    assert entry.compiled_flow.name.startswith("Workflow: ")
    logger = Mock()
    monkeypatch.setattr(entry, "get_logger", lambda: logger)
    return entry.compiled_flow.fn.__wrapped__, phases, logger


def test_canonical_fixture(tmp_path, monkeypatch, boundaries):
    dest = tmp_path / "w44-carrier"
    package = compile_plan(SPEC, PLAN, PASS, dest, display_name='Carrier "QA"')
    run, _, logger = load(package, monkeypatch)
    assert asyncio.run(run()) == {"carrier_retracted": True}
    boundaries["reader"].retract_carrier.assert_awaited_once_with("Infinite 200 Pro - Sim 7")
    assert logger.info.call_args.args == ('RESULT {"carrier_retracted": true}',)
    loc = package.action_map["close-carrier"]
    assert loc.requirement_ids == ("r1",)
    assert "await retract_carrier(" in (dest / loc.path).read_text().splitlines()[loc.line - 1]
    manifest = tomllib.loads((dest / "pyproject.toml").read_text())
    assert manifest["tool"]["unitelabs"]["workflow"]["display_name"] == 'Carrier "QA"'
    assert manifest["project"]["scripts"]["workflow"] == "w44_carrier.__main__:main"
    assert isinstance(compile_plan(SPEC, PLAN, PASS, dest), ErrorEnvelope)
    assert manifest == tomllib.loads((dest / "pyproject.toml").read_text())


@pytest.mark.parametrize(
    "validation",
    [
        ValidationResult.model_validate_json((FIXTURES / "ValidationResult.json").read_text()),
        PASS.model_copy(update={"plan_version": "old"}),
    ],
)
def test_gate(tmp_path, validation):
    dest = tmp_path / "approval"
    assert isinstance(compile_plan(SPEC, PLAN, validation, dest), ErrorEnvelope)
    assert not dest.exists()


@pytest.mark.parametrize(
    "invalid",
    [
        action("x", "__import__('os')"),
        action("x", "carrier_controller.retract", params={"device": "another device"}),
        action("x", "carrier_controller.retract", resources=("bioshake",)),
        action("x", "measurement_controller.read_absorbance", params={**OPTICS, "wavelength": 450, "wells": ["A1"]}),
        action("x", "measurement_controller.read_absorbance", params={**OPTICS, "wells": ["A1", "A1"]}),
        action(
            "x",
            "shaker_controller.start_for_time",
            resources=("bioshake",),
            params={"speed": 400, "duration": 30, "acceleration": 5},
        ),
        action("x", "clamp_controller.secure", resources=("bioshake",)),
        action("x", "result.project", kind="compute", params={"fields": {"passed": True}}),
        input_action("x", {"value": {"type": "string", "pattern": "[A-Z]+"}}),
    ],
)
def test_rejects_without_files(tmp_path, invalid):
    dest = tmp_path / "blocked"
    result = compile_actions(dest, [invalid], [])
    assert isinstance(result, ErrorEnvelope)
    assert result.issues[0].action_id == "x"
    assert not dest.exists()


def test_expected_effect_is_not_evidence(tmp_path):
    result = compile_actions(tmp_path / "missing", PLAN.actions, ["carrier"])
    assert isinstance(result, ErrorEnvelope) and "observation" in result.message


@pytest.mark.parametrize("mode,reads", [("read", 1), ("skip", 0)])
def test_form_branch_projection(tmp_path, monkeypatch, boundaries, mode, reads):
    first = input_action("request", {"mode": {"type": "string", "enum": ["read", "skip"]}})
    cond = {"action_id": "request", "field": "mode", "equals": "read"}
    measure = action("read", "measurement_controller.read_absorbance", when=cond, params={**OPTICS, "wells": ["A2"]})
    project = action(
        "report",
        "result.project",
        kind="compute",
        resources=(),
        deps=("request",),
        params={"fields": {"answer": ref("request", "mode")}},
    )
    package = compile_actions(tmp_path / ("branch-" + mode), [project, measure, first], ["answer"])
    run, phases, _ = load(package, monkeypatch)

    async def answer(prompt, model, **kwargs):
        assert model.model_json_schema()["properties"]["mode"]["enum"] == ["read", "skip"]
        return model.model_validate({"mode": mode})

    monkeypatch.setattr(phases[package.action_map["request"].function], "ask_operator", answer)
    assert asyncio.run(run()) == {"answer": mode}
    assert boundaries["reader"].read_absorbance.await_count == reads


def test_repeat_exhausts_before_result(tmp_path, monkeypatch):
    cond = {"action_id": "inspect", "field": "ready", "equals": True}
    ask = input_action("inspect", {"ready": {"type": "boolean"}}, repeat_until=cond, max_iterations=2)
    package = compile_actions(tmp_path / "repeat-form", [ask], ["ready"])
    run, phases, logger = load(package, monkeypatch)
    prompt = AsyncMock(side_effect=lambda msg, model, **kw: model.model_validate({"ready": False}))
    monkeypatch.setattr(phases["phase_01"], "ask_operator", prompt)
    with pytest.raises(RuntimeError, match="limit exhausted"):
        asyncio.run(run())
    assert prompt.await_count == 2
    assert not any(c.args[0].startswith("RESULT ") for c in logger.info.call_args_list)


@pytest.mark.parametrize("fails", [True, False])
async def test_parallel_devices_and_failure_cleanup(tmp_path, monkeypatch, boundaries, fails):
    shaker = ("bioshake",)
    acquire = action("lock", "clamp_controller.secure", resources=shaker)
    shake = action(
        "mix",
        "shaker_controller.start_for_time",
        resources=shaker,
        deps=("lock",),
        params={"speed": 320, "duration": 9, "acceleration": 2},
    )
    release = action("unlock", "clamp_controller.release", resources=shaker, deps=("mix",))
    reader = action("measure", "measurement_controller.read_absorbance", params={**OPTICS, "wells": ["F4"]})
    package = compile_actions(
        tmp_path / ("failed-pair" if fails else "good-pair"), [release, acquire, shake, reader], ["readings"]
    )
    run, _, logger = load(package, monkeypatch)
    reading, shaking = asyncio.Event(), asyncio.Event()

    async def measured(*args, **kwargs):
        reading.set()
        await shaking.wait()
        return {"F4": 0.617}

    async def mixed(*args, **kwargs):
        assert kwargs == {"speed_rpm": 320, "duration_s": 9, "acceleration_s": 2}
        shaking.set()
        await reading.wait()
        if fails:
            msg = "local shaker fault"
            raise RuntimeError(msg)
        return {"speed_rpm": 320}

    boundaries["reader"].read_absorbance.side_effect = measured
    boundaries["bioshake"].shake_plate.side_effect = mixed
    if fails:
        with pytest.raises(RuntimeError, match="local shaker fault"):
            await asyncio.wait_for(run(), 2)
        assert not any(c.args[0].startswith("RESULT ") for c in logger.info.call_args_list)
    else:
        assert await asyncio.wait_for(run(), 2) == {"readings": {"F4": 0.617}}
    boundaries["bioshake"].release_clamp.assert_awaited_once()
    assert set(package.action_map) == {"mix", "lock", "unlock", "measure"}
    assert len({package.action_map[k].line for k in ("mix", "lock", "unlock")}) == 3


def test_same_resource_is_serial_and_data_is_literal(tmp_path, monkeypatch, boundaries):
    hostile_id = 'x")\nraise Exception("injected")\n#'
    one = action(hostile_id, "carrier_controller.retract")
    two = action("other", "carrier_controller.extend")
    result = action(
        "select",
        "result.project",
        kind="compute",
        resources=(),
        deps=("other",),
        params={"fields": {"selected": ref("other", "carrier_retracted")}},
    )
    package = compile_actions(tmp_path / "literal", [one, two, result], ["selected"])
    run, _, _ = load(package, monkeypatch)
    assert asyncio.run(run()) == {"selected": False}
    assert "asyncio.gather(" not in (package.directory / "src/literal/workflow.py").read_text()


def test_unbound_runtime_guard_returns_original_issue(tmp_path):
    from nightshift.contracts import ValidationIssue

    issue = ValidationIssue(
        rule_id="guard.recheck",
        severity="warning",
        action_id="close-carrier",
        expected="fresh observation",
        actual="preflight",
        source_ref="LabState",
        remediation="Reconcile immediately before dispatch",
    )
    verdict = PASS.model_copy(update={"issues": (issue,)})
    dest = tmp_path / "guarded"
    failure = compile_plan(SPEC, PLAN, verdict, dest)
    assert failure.code == "unbound_runtime_guard"
    assert failure.issues == (issue,)
    assert not dest.exists()


@pytest.mark.parametrize("selected", [True, False])
async def test_declared_results_on_exclusive_branches(tmp_path, monkeypatch, boundaries, selected):
    decide = input_action("decision", {"close": {"type": "boolean"}})
    publisher = {"output_keys": ["carrier_retracted"]}

    def choice(value):
        return {"action_id": "decision", "field": "close", "equals": value}

    extend = action("open", "carrier_controller.extend", when=choice(False), expected_effects=publisher)
    retract = action("close", "carrier_controller.retract", when=choice(True), expected_effects=publisher)
    slug = "choose-retract" if selected else "choose-extend"
    package = compile_actions(tmp_path / slug, [decide, extend, retract], ["carrier_retracted"])
    run, phases, _ = load(package, monkeypatch)
    prompt = AsyncMock(side_effect=lambda msg, model, **kw: model.model_validate({"close": selected}))
    monkeypatch.setattr(phases[package.action_map["decision"].function], "ask_operator", prompt)
    assert await run() == {"carrier_retracted": selected}
    assert boundaries["reader"].retract_carrier.await_count == int(selected)
    assert boundaries["reader"].extend_carrier.await_count == int(not selected)


def test_wrong_reporter_rejected(tmp_path):
    act = action("open", "carrier_controller.extend", expected_effects={"output_keys": ["readings"]})
    error = compile_actions(tmp_path / "bad-source", [act], ["readings"])
    assert error.issues[0].action_id == "open"


def test_incompatible_condition_rejected(tmp_path):
    decide = input_action("decision", {"close": {"type": "boolean"}})
    cond = {"action_id": "decision", "field": "close", "equals": "yes"}
    act = action("open", "carrier_controller.extend", when=cond)
    assert compile_actions(tmp_path / "bad-guard", [decide, act], []).issues[0].action_id == "open"


@pytest.mark.parametrize("source_id", ["unrelated", "unknown", {"read_id": "read"}])
def test_plate_mean_requires_direct_reader_reference(tmp_path, source_id):
    read = action("read", "measurement_controller.read_absorbance", params={**OPTICS, "wells": ["D5"]})
    unrelated = input_action("unrelated", {"readings": {"type": "string"}})
    mean = action(
        "mean",
        "plate_mean",
        kind="compute",
        resources=(),
        deps=("read", "unrelated"),
        params={"read_action_id": source_id},
    )
    result = compile_actions(tmp_path / "misbound", [read, unrelated, mean], ["mean"])
    assert isinstance(result, ErrorEnvelope)
    assert result.issues[0].action_id == "mean"
    assert not (tmp_path / "misbound").exists()


def test_plate_mean_cannot_reference_unordered_read(tmp_path):
    read = action("read", "measurement_controller.read_absorbance", params={**OPTICS, "wells": ["D5"]})
    mean = action("mean", "plate_mean", kind="compute", resources=(), params={"read_action_id": "read"})
    result = compile_actions(tmp_path / "unordered", [read, mean], ["mean"])
    assert isinstance(result, ErrorEnvelope)
    assert result.issues[0].action_id == "mean"


@pytest.mark.parametrize(
    "rule,scope", [("guard.recheck", "platform"), ("guard.recheck", "replay"), ("guard.time", "local_mock")]
)
def test_local_mock_rejects_other_guard_obligations(tmp_path, rule, scope):
    from nightshift.contracts import ValidationIssue

    issue = ValidationIssue(
        rule_id=rule,
        action_id=PLAN.actions[0].action_id,
        severity="warning",
        expected="dispatch observation",
        actual={"source": scope},
        source_ref="LabState",
        remediation="Reconcile the observed state.",
    )
    verdict = PASS.model_copy(update={"issues": (issue,)})
    result = compile_plan(SPEC, PLAN, verdict, tmp_path / "unsupported", local_reader_mock=True)
    assert result.code == "unbound_runtime_guard"
    assert result.issues == (issue,)
    assert not (tmp_path / "unsupported").exists()


def test_local_reader_requires_bound_fixture_and_local_snapshot():
    from nightshift.compiler.local_reader import LocalReader, bind_local_reader, checked_reader
    from nightshift.contracts import LabState

    read = AsyncMock()
    snapshot = LabState.model_validate_json((FIXTURES / "LabState.json").read_text())
    local = LocalReader(lambda: snapshot.model_copy(update={"source": "platform"}), read, read, read)
    with pytest.raises(RuntimeError, match="explicitly bound fixture"):
        checked_reader(SPEC, PLAN, "close-carrier")
    with bind_local_reader(local), pytest.raises(RuntimeError, match="local_mock observation"):
        checked_reader(SPEC, PLAN, "close-carrier")
    read.assert_not_awaited()


def test_bundle_rejects_lazy_self_absolute_import(tmp_path, monkeypatch):
    from nightshift.compiler.check_bundle import check_bundle

    dest = tmp_path / "reader-recheck"
    package = require_package(compile_plan(SPEC, PLAN, PASS, dest))
    loc = package.action_map["close-carrier"]
    workflow = dest / "src/reader_recheck/workflow.py"
    source = workflow.read_text()
    sibling = f"from .{Path(loc.path).stem} import {loc.function}"
    # Reproduce the deployed failure shape with a function-local import.
    nested = source.replace(sibling + "\n", "").replace(
        "async def compiled_flow() -> dict:", "async def compiled_flow() -> dict:\n    " + sibling
    )
    assert nested != source
    workflow.write_text(nested)
    assert check_bundle(dest).startswith("PASS ")
    workflow.write_text(nested.replace(sibling, sibling.replace("from .", "from reader_recheck.")))
    monkeypatch.setenv("PYTHONPATH", str(dest / "src"))
    with pytest.raises(ValueError, match="self-absolute import of reader_recheck"):
        check_bundle(dest)
    workflow.write_text(nested.replace(sibling, "from .lost_phase import " + loc.function))
    with pytest.raises(ValueError, match=r"unresolved sibling import \.lost_phase"):
        check_bundle(dest)


def test_bundle_rejects_missing_import_instead_of_placeholder(tmp_path, monkeypatch):
    from nightshift.compiler.check_bundle import check_bundle

    dest = tmp_path / "dependency-check"
    require_package(compile_plan(SPEC, PLAN, PASS, dest))
    workflow = dest / "src/dependency_check/workflow.py"
    # This file is in the ZIP, but src/ is not an import root on the worker.
    (dest / "src/missing_bundle_dependency.py").write_text("value = 1\n")
    monkeypatch.setenv("PYTHONPATH", str(dest / "src"))
    workflow.write_text("import missing_bundle_dependency\n" + workflow.read_text())
    with pytest.raises(ValueError, match="No module named 'missing_bundle_dependency'"):
        check_bundle(dest)
