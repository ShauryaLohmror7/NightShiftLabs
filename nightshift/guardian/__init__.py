"""Pure plan validation and the corresponding pre-dispatch state guard."""

from collections.abc import Iterable

from pydantic import ValidationError

from nightshift.contracts import (
    DeviceCapability,
    ExperimentSpec,
    LabState,
    Schedule,
    ValidationIssue,
    ValidationResult,
    WorkflowPlan,
)

from ._common import ancestors, decimal_number, issue, same_test
from ._protocol import protocol_issues
from ._schedule import schedule_issues
from ._schema import parse, validate_capability, wire_issue
from ._state import balance_limits, is_empty_reader_check, observed_issues, state_issues

__all__ = ["guard_action", "validate"]


def guard_action(
    spec: ExperimentSpec, plan: WorkflowPlan, action_id: str, state: LabState, *, now_s=None, observed_times=None
) -> tuple[ValidationIssue, ...]:
    """Evaluate the approved action's interlocks against observed state immediately before dispatch."""
    if spec.experiment_id != plan.experiment_id:
        return (
            issue(
                "spec.identity",
                action_id,
                spec.experiment_id,
                plan.experiment_id,
                "ExperimentSpec",
                "Load the specification for this plan.",
            ),
        )
    for action in plan.actions:
        if action.action_id == action_id:
            limits = balance_limits(spec, plan, action, ancestors(plan.actions))
            measured = any(a.operation == "balance.check" and a.kind == "compute" for a in plan.actions)
            findings = list(
                observed_issues(
                    action, state, limits, measured_balance=measured, empty_reader=is_empty_reader_check(spec, action)
                )
            )
            if action.window:
                window = action.window
                times = (observed_times or {}).get(window.anchor_action_id)
                anchor = decimal_number(times.get(window.anchor_edge)) if isinstance(times, dict) else None
                now = decimal_number(now_s)
                if anchor is None or now is None or anchor < 0 or now < 0:
                    findings.append(
                        issue(
                            "guard.window",
                            action_id,
                            window.model_dump(),
                            None,
                            plan.plan_version,
                            "Supply the observed anchor and current time on the same run clock.",
                            "unknown",
                        )
                    )
                elif not decimal_number(window.earliest_s) <= now - anchor <= decimal_number(window.latest_s):
                    findings.append(
                        issue(
                            "guard.window",
                            action_id,
                            window.model_dump(),
                            float(now - anchor),
                            plan.plan_version,
                            "Wait until the window opens or stop if it has expired.",
                        )
                    )
            return tuple(findings)
    return (
        issue(
            "guard.action",
            action_id,
            "action in current plan",
            action_id,
            plan.plan_version,
            "Load the approved action from this plan version.",
        ),
    )


def _device_rules(action, cap):
    key, p, source = action.action_id, action.parameters, cap.source_ref
    if action.operation == "measurement_controller.read_absorbance":
        settings = {
            "wavelength": 492,
            "reference_wavelength": 0,
            "bandwidth": 10,
            "flashes": 10,
            "settle_time": 0,
            "plate_layout": "96",
        }
        for field, value in settings.items():
            if p.get(field) != value or isinstance(p.get(field), bool):
                yield issue(
                    "reader.settings",
                    key,
                    {field: value},
                    {field: p.get(field)},
                    "CHALLENGE.md#the-result",
                    "Use the documented optical-density read settings.",
                )
        wells = p.get("wells")
        valid = {f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13)}
        if (
            not isinstance(wells, list)
            or not wells
            or not all(isinstance(w, str) and w in valid for w in wells)
            or len(set(wells)) != len(wells)
        ):
            yield issue(
                "reader.wells",
                key,
                "distinct wells within A1 through H12",
                wells,
                source,
                "Supply the well identifiers required by the protocol.",
            )
    if cap.device_type == "vspin" and action.operation == "centrifuge_controller.start":
        for field in ("acceleration", "deceleration"):
            number = decimal_number(p.get(field))
            if number is None or not 0 < number <= 1:
                yield issue(
                    "spin.ramp", key, {field: "(0, 1]"}, p.get(field), source, "Set a strictly positive ramp fraction."
                )
    if cap.device_type == "hettich" and action.operation == "centrifuge_controller.update":
        speed, cutoff = (decimal_number(p.get(k)) for k in ("target_speed", "brake_cutoff_speed"))
        if speed is not None and cutoff is not None and cutoff > speed:
            yield issue(
                "spin.cutoff",
                key,
                {"maximum_rpm": float(speed)},
                p["brake_cutoff_speed"],
                source,
                "Set brake cutoff at or below target speed.",
            )


def _follows(other, action, operation, parents):
    return (
        other.kind == "device"
        and other.operation == operation
        and action.action_id in parents[other.action_id]
        and (not other.when or same_test(other.when, action.when))
        and set(other.resources).intersection(action.resources)
    )


def _validate(spec, plan, capabilities, state, schedule):
    issues = []
    matched = {}
    sets = sorted({c.device_set for c in capabilities})
    if len(sets) > 1:
        issues.append(
            issue(
                "capability.scope",
                None,
                "one assigned device set",
                sets,
                "DeviceCapability#device_set",
                "Supply the catalog of the controller's assigned set.",
            )
        )
    for action in plan.actions:
        if action.kind != "device":
            if any(c.operation == action.operation for c in capabilities):
                issues.append(
                    issue(
                        "capability.kind",
                        action.action_id,
                        "device action",
                        action.kind,
                        "DeviceCapability",
                        "Declare the catalog command as a device action.",
                    )
                )
            continue
        hits = [c for c in capabilities if c.operation == action.operation and c.device_type in action.resources]
        if len(hits) != 1:
            issues.append(
                issue(
                    "capability.match",
                    action.action_id,
                    "one scoped command matching resource and operation",
                    {"operation": action.operation, "resources": list(action.resources), "matches": len(hits)},
                    "DeviceCapability",
                    "Resolve the command against the assigned catalog.",
                    "unknown" if not hits else "error",
                )
            )
            continue
        matched[action.action_id] = cap = hits[0]
        issues.extend(validate_capability(action, cap))
        issues.extend(_device_rules(action, cap))
    issues.extend(protocol_issues(spec, plan, matched))
    issues.extend(state_issues(spec, plan, state, schedule))
    parents = ancestors(plan.actions)
    for action in plan.actions:
        if action.kind == "device" and action.operation in {
            "shaker_controller.start_for_time",
            "shaker_controller.start",
        }:
            if not any(_follows(a, action, "clamp_controller.release", parents) for a in plan.actions):
                issues.append(
                    issue(
                        "shaker.cleanup",
                        action.action_id,
                        "release after shake",
                        None,
                        "DEVICES.md",
                        "Add a clamp release on the shake completion path.",
                    )
                )
            if action.operation == "shaker_controller.start" and not any(
                _follows(a, action, "shaker_controller.stop", parents) for a in plan.actions
            ):
                issues.append(
                    issue(
                        "shaker.stop",
                        action.action_id,
                        "bounded stop after continuous start",
                        None,
                        "DEVICES.md",
                        "Use a timed shake or schedule a bounded stop.",
                    )
                )
    issues.extend(
        issue(
            "guard.time",
            a.action_id,
            a.window.model_dump(),
            None,
            f"WorkflowPlan/{plan.plan_version}",
            "Check observed anchor time before dispatch.",
            "warning",
        )
        for a in plan.actions
        if a.window
    )
    if schedule is not None:
        issues.extend(schedule_issues(plan, schedule, state))
    return issues


def validate(
    spec: ExperimentSpec,
    plan: WorkflowPlan,
    capabilities: Iterable[DeviceCapability],
    state: LabState,
    *,
    schedule: Schedule | None = None,
) -> ValidationResult:
    """Return all cross-document findings after validating the canonical v1 wire models."""
    version = getattr(plan, "plan_version", None)
    if isinstance(plan, dict):
        version = plan.get("plan_version")
    if not isinstance(version, str) or not version.strip():
        version = "unknown"
    issues = []
    parsed = {}
    documents = [(ExperimentSpec, spec), (WorkflowPlan, plan), (LabState, state)]
    if schedule is not None:
        documents.append((Schedule, schedule))
    for model, raw in documents:
        try:
            parsed[model] = parse(model, raw)
        except (ValidationError, TypeError, ValueError) as exc:
            issues.append(wire_issue(model.__name__, raw, exc))
    catalog = []
    if not isinstance(capabilities, Iterable) or isinstance(capabilities, (str, bytes, dict)):
        issues.append(
            issue(
                "schema.catalog",
                None,
                "sequence of DeviceCapability documents",
                None,
                "DeviceCapability",
                "Load the assigned catalog.",
            )
        )
    else:
        for i, raw in enumerate(capabilities):
            try:
                catalog.append(parse(DeviceCapability, raw))
            except (ValidationError, TypeError, ValueError) as exc:
                issues.append(wire_issue(f"DeviceCapability[{i}]", raw, exc))
    if not issues:
        issues = _validate(
            parsed[ExperimentSpec], parsed[WorkflowPlan], catalog, parsed[LabState], parsed.get(Schedule)
        )
    severities = {i.severity for i in issues}
    status = "blocked" if "unknown" in severities else "failed" if "error" in severities else "passed"
    return ValidationResult(plan_version=version, status=status, issues=tuple(issues))
