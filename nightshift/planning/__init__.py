"""Plan offline using the canonical ExperimentSpec, Action and WorkflowPlan models."""

from collections.abc import Iterable

from nightshift.contracts import Action, DeviceCapability, ExperimentSpec, ValidationIssue, WorkflowPlan

from ._lower import from_prose
from ._proposal import event_planner
from ._reviewed import is_package_plan, package_plan, plan_checkpoint, reviewed_manifest, reviewed_plan_verdict
from ._validation import (
    PlanningError,
    Rule,
    check_spec,
    version_id,
    index_catalog,
    make_plan,
    parameter_unit,
    quantity_value,
)

__all__ = [
    "PlanningError",
    "build_plan",
    "event_planner",
    "plan_checkpoint",
    "plan_from_actions",
    "reviewed_manifest",
    "reviewed_plan_verdict",
]


def plan_from_actions(
    spec: ExperimentSpec, capabilities: Iterable[DeviceCapability], actions: Iterable[Action | dict]
) -> WorkflowPlan:
    """Check a structured proposal using the same scoped catalog and wire checks as prose planning.

    This entry point accepts arbitrary DAGs, including explicit parallel arms, typed branches,
    bounded iterations and anchored windows. Guardian reviews feasibility and scientific semantics.
    """
    check_spec(spec)
    return make_plan(spec, actions, index_catalog(capabilities))


def _restore_parameters(action, requirements, catalog, issue):
    # Reconstruct the scalar only from the immutable spec. Never execute remediation
    # text or use an issue's expected/actual value as a replacement device setting.
    parameters = dict(action.parameters)
    bindings = action.expected_effects.get("quantity_bindings", {})
    if not isinstance(bindings, dict):
        raise PlanningError(
            Rule.QUANTITY,
            bindings,
            "original quantity bindings",
            issue.source_ref,
            "Review the parent's quantity bindings.",
            action.action_id,
        )
    for rid, key in bindings.items():
        req = requirements.get(rid)
        if req is None or rid not in action.requirement_ids or not req.quantity or not isinstance(key, str):
            raise PlanningError(
                Rule.QUANTITY,
                rid,
                "original quantity binding",
                issue.source_ref,
                "Review the parent's quantity bindings.",
                action.action_id,
            )
        value = quantity_value(req.quantity, parameter_unit(action, key, catalog))
        if value is not None:
            parameters[key] = int(value) if value.is_integer() else value
    return action.model_copy(update={"parameters": parameters})


def _revision(spec, catalog, previous, issues):
    # Storage supplies the immutable experiment for imported v1 versions with opaque IDs.
    if previous.experiment_id != spec.experiment_id or (
        previous.plan_version.startswith("p1-") and previous.plan_version != version_id(spec, previous)
    ):
        raise PlanningError(
            Rule.LINEAGE,
            previous.plan_version,
            spec.experiment_id,
            "ExperimentSpec",
            "Supply the original immutable spec for the parent experiment.",
        )
    by_id = {a.action_id: a for a in previous.actions}
    requirements = {r.requirement_id: r for r in spec.requirements}
    changes = {}
    insert_before = {}
    evidence = []
    reasons = []
    for issue in issues:
        if issue.severity == "warning":
            continue
        a = by_id.get(issue.action_id)
        if a is None:
            raise PlanningError(
                Rule.ISSUE,
                issue.action_id,
                "an action in the parent plan",
                issue.source_ref,
                "Locate the affected action before attempting a revision.",
            )
        target = changes.get(a.action_id, a)
        if issue.rule_id in {"requirement.quantity", "timing.duration", "parameter.constraint"}:
            updated = _restore_parameters(target, requirements, catalog, issue)
            if updated.parameters == a.parameters:
                raise PlanningError(
                    Rule.UNRESOLVED,
                    issue.rule_id,
                    "a distinct source-grounded correction",
                    issue.source_ref,
                    issue.remediation,
                    a.action_id,
                )
        elif (
            issue.rule_id == "state.interlock"
            and issue.severity == "error"
            and a.kind == "device"
            and a.operation == "measurement_controller.read_absorbance"
            and "reader" in a.resources
            and issue.expected == {"reader.carrier": ["retracted"]}
            and issue.actual == {"reader.carrier": "extended"}
        ):
            guard_id = f"{a.action_id}-retract-carrier"
            if guard_id in by_id:
                raise PlanningError(
                    Rule.UNRESOLVED,
                    guard_id,
                    "a new interlock correction",
                    issue.source_ref,
                    "Reconcile the observed carrier state.",
                    a.action_id,
                )
            guard = Action(
                action_id=guard_id,
                kind="device",
                operation="carrier_controller.retract",
                resources=("reader",),
                depends_on=a.depends_on,
                when=a.when,
                requirement_ids=a.requirement_ids,
                expected_effects={"carrier": "retracted"},
            )
            insert_before[a.action_id] = guard
            updated = target.model_copy(update={"depends_on": (*a.depends_on, guard_id)})
        else:
            raise PlanningError(
                Rule.UNRESOLVED,
                issue.rule_id,
                "a reviewed repair for this observation",
                issue.source_ref,
                issue.remediation,
                a.action_id,
            )
        changes[a.action_id] = updated
        reasons.append(f"{issue.rule_id} on {a.action_id}")
        evidence.append(issue.source_ref)

    if not changes:
        raise PlanningError(
            Rule.NO_CHANGE,
            previous.plan_version,
            "actionable validation issues",
            "WorkflowPlan#plan_version",
            "Retain the current version until a change is required.",
        )
    actions = []
    changed_ids = []
    for a in previous.actions:
        if a.action_id in insert_before:
            guard = insert_before[a.action_id]
            actions.append(guard)
            changed_ids.append(guard.action_id)
        if a.action_id in changes:
            changed_ids.append(a.action_id)
        actions.append(changes.get(a.action_id, a))
    return make_plan(
        spec,
        actions,
        catalog,
        parent=previous.plan_version,
        changed=tuple(changed_ids),
        evidence=tuple(dict.fromkeys(evidence)),
        reason="Address " + ", ".join(dict.fromkeys(reasons)) + ".",
    )


def build_plan(
    spec: ExperimentSpec,
    capabilities: Iterable[DeviceCapability],
    *,
    previous: WorkflowPlan | None = None,
    issues: Iterable[ValidationIssue] = (),
) -> WorkflowPlan:
    """Build a review candidate or apply a bounded, evidence-linked source correction."""
    check_spec(spec)
    catalog = index_catalog(capabilities)
    if previous is not None:
        if is_package_plan(previous):
            raise PlanningError(
                Rule.REVIEW,
                previous.plan_version,
                "reviewed package source",
                "WorkflowPlan",
                "Review the package change and publish a new source checkpoint.",
            )
        return _revision(spec, catalog, previous, issues)
    if tuple(issues):
        raise PlanningError(
            Rule.LINEAGE,
            None,
            "a parent plan",
            "WorkflowPlan#parent_version",
            "Supply the version to which the validation issues refer.",
        )
    manifest = reviewed_manifest(spec)
    if manifest is not None:
        return package_plan(spec, manifest)
    return make_plan(spec, from_prose(spec, catalog), catalog)
