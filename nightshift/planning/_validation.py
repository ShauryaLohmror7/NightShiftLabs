"""Validate the planning boundary offline against the frozen wire and catalog."""

from collections.abc import Iterable
from enum import StrEnum
from hashlib import sha256
import json
import re

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError as SchemaViolation
from pydantic import ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from nightshift.contracts import (
    Action,
    DeviceCapability,
    ErrorEnvelope,
    ExperimentSpec,
    ValidationIssue,
    WorkflowPlan,
)


class Rule(StrEnum):
    AMBIGUITY = "planning.ambiguity"
    CAPABILITY = "planning.capability"
    CATALOG = "planning.catalog"
    CONDITION = "planning.condition"
    COVERAGE = "planning.coverage"
    FORM = "planning.form"
    GRAPH = "planning.graph"
    INSTRUCTION = "planning.instruction"
    ISSUE = "planning.issue"
    LINEAGE = "planning.lineage"
    NO_CHANGE = "planning.no_change"
    OUTPUTS = "planning.outputs"
    PACKAGE = "planning.reviewed_package"
    REVIEW = "planning.source_review_only"
    PROPOSAL = "planning.proposal"
    QUANTITY = "planning.quantity"
    REFERENCE = "planning.reference"
    SCHEMA = "planning.schema"
    SPAN = "planning.span"
    UNRESOLVED = "planning.unresolved"


class PlanningError(ValueError):
    """Expose the blocking requirement or action in the standard error envelope."""

    def __init__(self, rule, actual, expected, source, message, action_id=None):
        issue = ValidationIssue(
            rule_id=rule,
            severity="error",
            actual=actual,
            expected=expected,
            source_ref=source,
            remediation=message,
            action_id=action_id,
        )
        self.envelope = ErrorEnvelope(code=rule, message=message, issues=(issue,))
        super().__init__(message)


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode()).hexdigest()


def version_id(spec, plan):
    spec_hash = fingerprint(spec.model_dump(mode="json"))
    content = plan.model_dump(mode="json", exclude={"plan_version"})
    return f"p1-{spec_hash}-{fingerprint(content)}"


def checked_schema(schema, value, source, action_id, *, check_value=True):
    try:
        Draft202012Validator.check_schema(schema)
        if check_value:
            Draft202012Validator(schema, registry=Registry()).validate(value)
    except (SchemaError, SchemaViolation, Unresolvable, RecursionError) as exc:
        raise PlanningError(
            Rule.SCHEMA,
            str(exc),
            "valid local schema and matching data",
            source,
            "Check the declared schema and its values.",
            action_id,
        ) from exc


def index_catalog(capabilities: Iterable[DeviceCapability]):
    index = {}
    sets = set()
    for cap in capabilities:
        sets.add(cap.device_set)
        key = (cap.device_type, cap.operation)
        if key in index or len(sets) > 1:
            raise PlanningError(
                Rule.CATALOG,
                list(key),
                "one command per resource in a single device set",
                cap.source_ref,
                "Supply the assigned catalog without ambiguous commands.",
            )
        index[key] = cap
    return index


def check_spec(spec):
    if spec.ambiguities:
        raise PlanningError(
            Rule.AMBIGUITY,
            list(spec.ambiguities),
            "resolved experiment requirements",
            "ExperimentSpec#ambiguities",
            "Resolve the intake questions before planning.",
        )


def quantity_value(quantity, unit):
    if quantity.unit == unit:
        return quantity.value
    seconds = {"s": 1, "ms": 0.001, "min": 60}
    if unit in seconds and quantity.unit in seconds:
        return quantity.value * seconds[quantity.unit] / seconds[unit]
    return None


def parameter_unit(action, parameter, catalog):
    if action.kind == "wait" and parameter == "duration_s":
        return "s"
    if action.kind == "compute" and action.operation == "science.wash_result" and parameter == "threshold":
        return "OD"
    for resource in action.resources:
        cap = catalog.get((resource, action.operation))
        if cap:
            prop = cap.parameters_schema.get("properties", {}).get(parameter, {})
            if isinstance(prop, dict):
                return prop.get("unit", prop.get("x-unit"))
    return None


def _window_quantities(action, requirements):
    """Recognize source time quantities represented directly by v1 Window offsets."""
    if not action.window:
        return set()
    linked = [requirements[rid] for rid in action.requirement_ids]
    covered = set()
    for clause in linked:
        if clause.quantity:
            continue
        match = re.search(r"\b(within|between)\s+([^;\n]+?)\s+after\b", clause.source.quote, re.I)
        if not match:
            continue
        start = clause.source.start + match.start(2)
        end = clause.source.start + match.end(2)
        limits = sorted(
            (r for r in linked if r.quantity and start <= r.source.start and r.source.end <= end),
            key=lambda r: r.source.start,
        )
        values = [quantity_value(r.quantity, "s") for r in limits]
        if match[1].lower() == "within":
            values.insert(0, 0)
        if values == [action.window.earliest_s, action.window.latest_s]:
            covered.update(r.requirement_id for r in limits)
    return covered


def _check_data_edges(action, source):
    """Field references from the reviewed compute templates are causal dependencies too."""
    if action.kind != "compute":
        return
    if action.operation == "result.project":
        mapping = action.parameters.get("fields")
        refs = mapping.values() if isinstance(mapping, dict) and mapping else (None,)
    elif action.operation == "science.wash_result":
        refs = [action.parameters.get(k) for k in ("barcode", "readings", "wavelength_nm")]
    elif action.operation == "plate_mean":
        refs = [{"action_id": action.parameters.get("read_action_id"), "field": "readings"}]
    else:
        return
    for ref in refs:
        if (
            not isinstance(ref, dict)
            or set(ref) != {"action_id", "field"}
            or ref["action_id"] not in action.depends_on
            or not isinstance(ref["field"], str)
            or not ref["field"].strip()
        ):
            raise PlanningError(
                Rule.REFERENCE,
                ref,
                "field reference to a direct dependency",
                source,
                "Connect the result producer to the consuming action.",
                action.action_id,
            )


def _declare_unique_outputs(spec, actions):
    """Import v1 actions whose wire fixture predates explicit RESULT producer declarations."""
    declared = set()
    producers = {}
    for a in actions:
        keys = a.expected_effects.get("output_keys", [])
        if isinstance(keys, list):
            declared.update(k for k in keys if isinstance(k, str))
        if a.form:
            fields = a.form.fields_schema.get("required", [])
        elif a.kind == "device" and "reader" in a.resources:
            fields = {
                "carrier_controller.retract": ["carrier_retracted"],
                "carrier_controller.extend": ["carrier_retracted"],
                "measurement_controller.read_absorbance": ["readings", "wavelength_nm"],
            }.get(a.operation, [])
        else:
            fields = []
        if isinstance(fields, list):
            for field in fields:
                if isinstance(field, str):
                    producers.setdefault(field, []).append(a)
    inferred = {}
    for key in spec.output_keys:
        matches = producers.get(key, [])
        if key not in declared and len(matches) == 1 and not matches[0].when:
            inferred.setdefault(matches[0].action_id, []).append(key)
    for a in actions:
        if a.action_id in inferred and "output_keys" not in a.expected_effects:
            effects = {**a.expected_effects, "output_keys": inferred[a.action_id]}
            yield a.model_copy(update={"expected_effects": effects})
        else:
            yield a


def make_plan(
    spec: ExperimentSpec,
    actions: Iterable[Action],
    catalog,
    *,
    parent=None,
    changed=(),
    evidence=(),
    reason="Built from source requirements and the supplied capability catalog.",
):
    """Build fresh models even when a caller has mutated a nested wire dictionary."""
    raw = [a.model_dump(mode="json") if isinstance(a, Action) else a for a in actions]
    try:
        plan = WorkflowPlan.model_validate_json(
            json.dumps(
                {
                    "experiment_id": spec.experiment_id,
                    "plan_version": "draft" if parent != "draft" else "new-draft",
                    "actions": raw,
                    "parent_version": parent,
                    "reason": reason,
                    "changed_action_ids": changed,
                    "evidence_ids": evidence,
                },
                allow_nan=False,
            )
        )
    except (ValueError, TypeError) as exc:
        detail = (
            exc.errors(include_input=False, include_context=False)[0]["msg"]
            if isinstance(exc, ValidationError)
            else str(exc)
        )
        raise PlanningError(
            Rule.GRAPH,
            detail,
            "valid v1 action graph",
            "WorkflowPlan#actions",
            "Correct the malformed action, reference, time window or iteration bound.",
        ) from exc

    if parent is None:
        plan = plan.model_copy(update={"actions": tuple(_declare_unique_outputs(spec, plan.actions))})
    by_id = {a.action_id: a for a in plan.actions}
    requirements = {r.requirement_id: r for r in spec.requirements}
    covered, bound, outputs = set(), set(), set()
    for a in plan.actions:
        source = f"WorkflowPlan#actions/{a.action_id}"
        ids = set(a.requirement_ids)
        if not ids or not ids <= requirements.keys():
            raise PlanningError(
                Rule.REFERENCE,
                list(a.requirement_ids),
                "original requirement IDs",
                source,
                "Bind the action to the original experiment.",
                a.action_id,
            )
        covered.update(ids)
        _check_data_edges(a, source)
        bound.update(_window_quantities(a, requirements))
        if a.kind == "device":
            matches = [catalog[r, a.operation] for r in a.resources if (r, a.operation) in catalog]
            if len(matches) != 1:
                raise PlanningError(
                    Rule.CAPABILITY,
                    [*a.resources, a.operation],
                    "one scoped capability",
                    source,
                    "Select a command and its device from the supplied catalog.",
                    a.action_id,
                )
            cap = matches[0]
            checked_schema(cap.parameters_schema, a.parameters, cap.source_ref, a.action_id)
        if a.kind == "wait":
            checked_schema({"type": "number", "minimum": 0}, a.parameters.get("duration_s"), source, a.action_id)
        output_schema = a.form.fields_schema if a.form else a.expected_effects.get("outputs_schema")
        if a.form or "outputs_schema" in a.expected_effects:
            if not isinstance(output_schema, dict) or output_schema.get("type") != "object":
                raise PlanningError(
                    Rule.FORM,
                    output_schema,
                    "object schema",
                    source,
                    "Declare action outputs with an object schema.",
                    a.action_id,
                )
            checked_schema(output_schema, None, source, a.action_id, check_value=False)
        for cond in (a.when, a.repeat_until):
            if cond is None:
                continue
            producer = by_id[cond.action_id]
            schema = producer.form.fields_schema if producer.form else producer.expected_effects.get("outputs_schema")
            fields = schema.get("properties") if isinstance(schema, dict) else None
            if (
                not isinstance(fields, dict)
                or cond.field not in fields
                or not isinstance(schema.get("required"), list)
                or cond.field not in schema["required"]
            ):
                raise PlanningError(
                    Rule.CONDITION,
                    cond.field,
                    "required producer field",
                    source,
                    "Bind the condition to a guaranteed action output.",
                    a.action_id,
                )
            checked_schema(fields[cond.field], cond.equals, source, a.action_id)

        bindings = a.expected_effects.get("quantity_bindings", {})
        if not isinstance(bindings, dict):
            raise PlanningError(
                Rule.QUANTITY,
                bindings,
                "requirement-to-parameter mapping",
                source,
                "Name the parameter implementing each bound quantity.",
                a.action_id,
            )
        for rid, key in bindings.items():
            req = requirements.get(rid)
            value = a.parameters.get(key) if isinstance(key, str) else None
            if (
                rid not in ids
                or not req.quantity
                or type(value) not in (int, float)
                or (quantity_value(req.quantity, parameter_unit(a, key, catalog)) != value)
            ):
                raise PlanningError(
                    Rule.QUANTITY,
                    value,
                    rid,
                    source,
                    "Use the original quantity in the parameter's declared unit.",
                    a.action_id,
                )
            bound.add(rid)
        keys = a.expected_effects.get("output_keys", [])
        if not isinstance(keys, list) or not all(isinstance(k, str) and k.strip() for k in keys):
            raise PlanningError(
                Rule.OUTPUTS,
                keys,
                "list of result field names",
                source,
                "Declare the result fields produced by the action.",
                a.action_id,
            )
        outputs.update(keys)

    missing = sorted(requirements.keys() - covered)
    unbound = sorted(r.requirement_id for r in spec.requirements if r.quantity and r.requirement_id not in bound)
    missing_outputs = sorted(set(spec.output_keys) - outputs)
    if missing or unbound or missing_outputs:
        raise PlanningError(
            Rule.COVERAGE,
            {"requirements": missing, "quantities": unbound, "output_keys": missing_outputs},
            "source-linked actions and result producers",
            "ExperimentSpec",
            "Bind each outstanding requirement and result field before review.",
        )
    return plan.model_copy(update={"plan_version": version_id(spec, plan)})
