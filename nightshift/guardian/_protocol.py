import re
from collections import defaultdict

from ._common import completion_refs, decimal_number, issue, same_test, source_span
from ._schema import validate_schema

# Native units from DEVICES.md for the documented commands. Prefer discovery's
# annotation for other fields, including commands with device-specific signatures.
UNITS = {
    "shaker_controller.start_for_time": {"speed": "rpm", "duration": "s", "acceleration": "s"},
    "measurement_controller.read_absorbance": {
        "wavelength": "nm",
        "reference_wavelength": "nm",
        "bandwidth": "nm",
        "settle_time": "ms",
    },
    "centrifuge_controller.update": {
        "runtime": "s",
        "target_rcf": "xg",
        "target_speed": "rpm",
        "radius": "mm",
        "brake_cutoff_speed": "rpm",
    },
    "centrifuge_controller.start": {"speed": "rpm", "duration": "s"},
    "temperature_controller.update": {"target": "degC"},
    "carbon_dioxide_controller.update": {"target": "%"},
    "balance.check": {"max_difference_g": "g"},
}
TIME_MS = {"s": 1000, "ms": 1, "min": 60000}


def output_schema(action):
    if action.form:
        return action.form.fields_schema
    return action.expected_effects.get("outputs_schema", {})


def required_fields(schema):
    fields = schema.get("required") if isinstance(schema, dict) else None
    return fields if isinstance(fields, list) else []


def covers_paths(actions, by_id):
    """Accept an unconditional producer or exhaustive cases of one required finite field."""
    cases = defaultdict(list)
    for action in actions:
        if action.when is None:
            return True
        c = action.when
        cases[c.action_id, c.field].append(c.equals)
    for (key, field), values in cases.items():
        producer = by_id[key]
        schema = output_schema(producer)
        if not isinstance(schema, dict) or producer.when or field not in required_fields(schema):
            continue
        props = schema.get("properties")
        prop = props.get(field) if isinstance(props, dict) else None
        if not isinstance(prop, dict):
            continue
        domain = prop.get("enum", [True, False] if prop.get("type") == "boolean" else [])
        if (
            isinstance(domain, list)
            and domain
            and all(any(v == x and isinstance(v, bool) == isinstance(x, bool) for v in values) for x in domain)
        ):
            return True
    return False


def quantity_matches(req, action, cap):
    quantity = req.quantity
    bindings = action.expected_effects.get("quantity_bindings", {})
    name = bindings.get(req.requirement_id) if isinstance(bindings, dict) else None
    units = dict(UNITS.get(action.operation, {}))
    if action.kind == "wait":
        units["duration_s"] = "s"
    if cap:
        props = cap.parameters_schema.get("properties", {})
        if isinstance(props, dict):
            units.update(
                {k: p["unit"] for k, p in props.items() if isinstance(p, dict) and isinstance(p.get("unit"), str)}
            )
    compatible = [
        k
        for k, u in units.items()
        if k in action.parameters and (u == quantity.unit or (u in TIME_MS and quantity.unit in TIME_MS))
    ]
    # If multiple parameters have the same unit, a coincidentally equal value
    # is insufficient: require an explicit link to the intended parameter.
    if name is None and len(compatible) == 1:
        name = compatible[0]
    if not isinstance(name, str) or name not in compatible:
        return None
    actual = decimal_number(action.parameters[name])
    expected = decimal_number(quantity.value)
    unit = units[name]
    return actual is not None and actual * TIME_MS.get(unit, 1) == expected * TIME_MS.get(quantity.unit, 1)


def protocol_issues(spec, plan, matched):
    by_id = {a.action_id: a for a in plan.actions}
    by_req = defaultdict(list)
    producers = defaultdict(list)
    requirements = {r.requirement_id: r for r in spec.requirements}
    if plan.experiment_id != spec.experiment_id:
        yield issue(
            "spec.identity",
            None,
            spec.experiment_id,
            plan.experiment_id,
            "ExperimentSpec#experiment_id",
            "Build the plan for this experiment.",
        )
    if spec.ambiguities:
        yield issue(
            "spec.ambiguity",
            None,
            "resolved requirements",
            list(spec.ambiguities),
            "ExperimentSpec#ambiguities",
            "Resolve the questions with the protocol owner.",
            "unknown",
        )

    for action in plan.actions:
        key = action.action_id
        source = f"WorkflowPlan/{plan.plan_version}#actions/{key}"
        for req_id in action.requirement_ids:
            if req_id not in requirements:
                yield issue(
                    "requirement.reference",
                    key,
                    sorted(requirements),
                    req_id,
                    source,
                    "Link the action to the original requirement.",
                )
            by_req[req_id].append(action)
        schema = output_schema(action)
        if action.form or "outputs_schema" in action.expected_effects:
            if not isinstance(schema, dict) or schema.get("type") != "object":
                yield issue(
                    "branch.schema", key, "object schema", schema, source, "Declare the fields returned by this action."
                )
            else:
                yield from validate_schema(schema, None, key, source, "branch.schema")
        outputs = action.expected_effects.get("output_keys", [])
        if not isinstance(outputs, list) or not all(isinstance(k, str) and k.strip() for k in outputs):
            yield issue(
                "result.declaration",
                key,
                "list of result field names",
                outputs,
                source,
                "Declare the fields emitted into RESULT.",
            )
        else:
            for field in outputs:
                producers[field].append(action)
        if action.kind == "wait":
            duration = decimal_number(action.parameters.get("duration_s"))
            if duration is None or duration < 0:
                yield issue(
                    "timing.duration",
                    key,
                    "nonnegative duration_s",
                    action.parameters,
                    source,
                    "Specify the mandatory wait in seconds.",
                )
        for cond in (action.when, action.repeat_until):
            if not cond:
                continue
            parent = by_id[cond.action_id]
            fields = output_schema(parent)
            props = fields.get("properties", {}) if isinstance(fields, dict) else {}
            if not isinstance(props, dict) or cond.field not in props:
                yield issue(
                    "branch.field",
                    key,
                    {"producer": parent.action_id, "field": cond.field},
                    fields,
                    source,
                    "Bind the condition to a declared operator or action output.",
                )
            else:
                yield from validate_schema(props[cond.field], cond.equals, key, source, "branch.value")
                if cond.field not in required_fields(fields):
                    yield issue(
                        "branch.optional",
                        key,
                        "condition field guaranteed present",
                        cond.field,
                        source,
                        "Require the field or add an explicit missing-value branch.",
                        "unknown",
                    )
        refs = completion_refs(action)
        if action.window:
            refs.add(action.window.anchor_action_id)
        for ref in sorted(refs):
            if by_id[ref].when and not same_test(by_id[ref].when, action.when):
                yield issue(
                    "branch.dependency",
                    key,
                    "dependency runs on every consumer path",
                    ref,
                    source,
                    "Give the consumer a compatible condition or supply an unconditional dependency.",
                )

    for req_id, req in requirements.items():
        actions = by_req[req_id]
        source = source_span(spec, req)
        if not actions:
            yield issue("requirement.missing", None, req_id, [], source, "Map the requirement to a plan action.")
        elif not covers_paths(actions, by_id):
            yield issue(
                "requirement.branch",
                actions[0].action_id,
                req_id,
                [a.action_id for a in actions],
                source,
                "Establish that the protocol permits this requirement to be skipped on the other paths.",
                "unknown",
            )
        # Exact positive imperative in the published wash/read protocols. Do not
        # infer a well set from a number elsewhere in free text or from a level ID.
        if re.match(r"^read (?:the absorbance of )?all 96 wells\b", req.source.quote.strip(), re.IGNORECASE):
            reads = [
                a for a in actions if a.kind == "device" and a.operation == "measurement_controller.read_absorbance"
            ]
            expected = {f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13)}
            if not reads:
                yield issue(
                    "requirement.read",
                    actions[0].action_id if actions else None,
                    "full-plate absorbance read",
                    [a.operation for a in actions],
                    source,
                    "Link the requirement to the measurement action.",
                )
            for read in reads:
                wells = read.parameters.get("wells")
                if not isinstance(wells, list) or not all(isinstance(w, str) for w in wells) or set(wells) != expected:
                    yield issue(
                        "requirement.wells",
                        read.action_id,
                        "A1 through H12",
                        wells,
                        source,
                        "Select all 96 wells for this read.",
                    )
        if req.quantity and actions:
            matches = [quantity_matches(req, a, matched.get(a.action_id)) for a in actions]
            if True not in matches:
                known = False in matches
                yield issue(
                    "requirement.quantity",
                    actions[matches.index(False) if known else 0].action_id,
                    req.quantity.model_dump(),
                    [a.parameters for a in actions],
                    source,
                    "Bind the requirement to the implementing parameter and verify its value and unit.",
                    "error" if known else "unknown",
                )
    for a in plan.actions:
        if a.kind == "compute" and a.operation == "balance.check":
            limit = decimal_number(a.parameters.get("max_difference_g"))
            reqs = [requirements[r] for r in a.requirement_ids if r in requirements]
            if (
                limit is None
                or limit < 0
                or not any(
                    r.quantity and r.quantity.unit == "g" and decimal_number(r.quantity.value) == limit for r in reqs
                )
            ):
                yield issue(
                    "balance.limit",
                    a.action_id,
                    "nonnegative measured mass tolerance linked to source",
                    a.parameters,
                    "ExperimentSpec#requirements",
                    "Bind max_difference_g to its gram requirement.",
                )
    for field in spec.output_keys:
        if not covers_paths(producers[field], by_id):
            yield issue(
                "result.missing",
                producers[field][0].action_id if producers[field] else None,
                field,
                [a.action_id for a in producers[field]],
                "ExperimentSpec#output_keys",
                "Declare a RESULT producer for this field on every applicable exit path.",
            )
