"""Bindings for fault trials, scheduling and checking the local-only compiler product."""

import ast
import asyncio
from dataclasses import asdict
from hashlib import sha256
import importlib.util
import inspect
import sys
import tomllib
from uuid import uuid4

from nightshift.contracts import ErrorEnvelope, Schedule, ValidationResult


def stress(plan, capabilities, state, validation, record):
    from nightshift.chaos import SERVICE_UNAVAILABLE
    from nightshift.recovery import RecoveryPolicy
    from nightshift.resilience import discover_scenarios, run_stress_test

    # These are trial permissions for a synthetic, positively observed pre-dispatch outage.
    # A12 independently checks the operation, exception, observation and attempt bound.
    retry_operations = state.resource_states.get("local_trial_retry_operations", [])
    if not isinstance(retry_operations, list) or not all(isinstance(op, str) for op in retry_operations):
        return ErrorEnvelope(code="chaos.permissions", message="Local trial retry operations must be a list of names.")
    device_actions = [a for a in plan.actions if a.kind == "device"]
    permitted = {a.action_id for a in device_actions if a.operation in retry_operations}
    expected = {
        (a.action_id, SERVICE_UNAVAILABLE): "recover" if a.action_id in permitted else "stop" for a in device_actions
    }
    if not expected:
        return ErrorEnvelope(code="chaos.no_device", message="No device action is available for a local fault trial.")
    cases = discover_scenarios(plan, capabilities, expectations=expected)
    policy = RecoveryPolicy(plan, capabilities, validation, pre_dispatch_actions=permitted)
    decisions = []

    async def handle(trial_plan, action, exc, event):
        decision = policy.decide(trial_plan, action, exc, event)
        decisions.append({"action_id": action.action_id, **decision.model_dump(mode="json")})
        return decision.response

    report = asyncio.run(run_stress_test(plan, cases, handler=handle, seed=0))
    record("fault_trials", report.model_dump(mode="json"), source="injected_fault")
    record("recovery_decisions", {"plan_version": plan.plan_version, "decisions": decisions}, source="injected_fault")
    return report.response.model_dump(mode="json")


def scheduled(plan, state, record):
    from nightshift.scheduling import makespans, schedule

    # A13 accepts per-action estimates. A local fixture may declare estimates by operation so
    # repaired/renamed actions use the same timing assumption as their first revision.
    resources = state.resource_states
    by_operation = resources.get("operation_duration_estimates_s", {})
    by_action = resources.get("duration_estimates_s", {})
    if not isinstance(by_operation, dict) or not isinstance(by_action, dict):
        return ErrorEnvelope(
            code="schedule.estimates", message="Duration estimates must map operation or action IDs to seconds."
        )
    estimates = {
        a.action_id: by_operation[a.operation] for a in plan.actions if a.operation in by_operation
    } | by_action
    projected = state.model_copy(update={"resource_states": resources | {"duration_estimates_s": estimates}})
    candidate = schedule(plan, projected)
    if isinstance(candidate, Schedule):
        record(
            "schedule",
            {
                "schedule": candidate.model_dump(mode="json"),
                "duration_estimates_s": estimates,
                "makespans": makespans(candidate),
            },
            source="estimate",
        )
    return candidate


def compile_local(spec, plan, verdict, output_dir, *, schedule):
    from nightshift.compiler import compile_plan

    parameters = inspect.signature(compile_plan).parameters
    if "local_reader_mock" not in parameters:
        return ErrorEnvelope(
            code="compiler.local_reader_missing", message="Install A06's reviewed local reader guard binding."
        )
    if "schedule" not in parameters:
        return ErrorEnvelope(code="compiler.schedule_missing", message="Install A06's schedule-aware compiler.")
    return compile_plan(spec, plan, verdict, output_dir, local_reader_mock=True, schedule=schedule)


def archive_package(artifact, record):
    root = artifact.directory
    files = {f.relative_to(root).as_posix(): f.read_text(encoding="utf-8") for f in artifact.files}
    record("compiled.workflow", {"slug": root.name, "files": files})
    record(
        "compiled.action_map",
        {
            "plan_version": artifact.plan_version,
            "directory": str(root),
            "binding": "local_reader_mock",
            "actions": {k: asdict(v) for k, v in artifact.action_map.items()},
            "sha256": {k: sha256(v.encode("utf-8")).hexdigest() for k, v in files.items()},
        },
    )


def check_package(spec, plan, schedule, artifact):
    if (artifact.experiment_id, artifact.plan_version, schedule.plan_version) != (
        spec.experiment_id,
        plan.plan_version,
        plan.plan_version,
    ) or set(artifact.action_map) != {a.action_id for a in plan.actions}:
        return ErrorEnvelope(
            code="compiler.mapping", message="Compiled action map differs from the scheduled revision."
        )
    root = artifact.directory
    for location in artifact.action_map.values():
        module = ast.parse((root / location.path).read_text(encoding="utf-8"))
        if not any(
            isinstance(n, ast.AsyncFunctionDef)
            and n.name == location.function
            and n.lineno <= location.line <= n.end_lineno
            for n in module.body
        ):
            return ErrorEnvelope(code="compiler.location", message="An action maps outside its generated phase.")
    manifest = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    entry_file, function = manifest["tool"]["unitelabs"]["workflow"]["entrypoint"].split(":")
    package = root / "src" / manifest["project"]["name"].replace("-", "_")
    # Use a unique package namespace so identical slugs in concurrent local runs cannot cross-import.
    alias = "_nightshift_checked_" + uuid4().hex
    try:
        package_spec = importlib.util.spec_from_file_location(
            alias, package / "__init__.py", submodule_search_locations=[str(package)]
        )
        module = importlib.util.module_from_spec(package_spec)
        sys.modules[alias] = module
        package_spec.loader.exec_module(module)
        entry = importlib.import_module("." + entry_file.removesuffix(".py"), alias)
        if not callable(getattr(entry, function, None)):
            return ErrorEnvelope(code="compiler.entrypoint", message="Generated SDK entrypoint is not callable.")
    finally:
        for name in tuple(sys.modules):
            if name == alias or name.startswith(alias + "."):
                del sys.modules[name]
    return ValidationResult(plan_version=plan.plan_version, status="passed", issues=())
