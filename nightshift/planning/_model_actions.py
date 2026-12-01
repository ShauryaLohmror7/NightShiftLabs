"""Translate a provider's source-linked DAG into the existing, locally validated Action vocabulary."""

import json
import re

from nightshift.contracts import Action

from ._lower import EFFECTS, from_prose, object_schema
from ._validation import PlanningError, Rule, parameter_unit, quantity_value

READ = ("reader", "measurement_controller.read_absorbance")
LOCAL = {
    "plate_mean": "compute",
    "science.wash_result": "compute",
    "result.project": "compute",
    "operator.input": "operator",
    "operator.confirm": "operator",
    "wait": "wait",
}
WELL = r"[A-H](?:1[0-2]|[1-9])"
READ_CLAUSE = re.compile(
    rf"(?:read|measure)(?: the absorbance of)? (?:only )?(?:wells? )?"
    rf"(all 96 wells|{WELL}(?:(?:,\s*(?:and )?| and ){WELL})*) at (\d+(?:\.\d+)?)\s*nm(?: once)?",
    re.I,
)
READER_FIXED = {"reference_wavelength", "bandwidth", "flashes", "settle_time", "plate_layout"}
READ_FIELDS = {"readings": {"type": "object"}, "wavelength_nm": {"type": "number"}}


def fail(rule, actual, expected, message, key=None):
    raise PlanningError(rule, actual, expected, "planner/response", message, key if key and key.strip() else None)


def array(items):
    return {"type": "array", "items": items}


def choice(values):
    values = list(values)
    return {"type": "string", "enum": values} if values else {"type": "string"}


def response_schema(spec, commands):
    node = object_schema(
        {
            "id": {"type": "string"},
            "command": choice(commands),
            "sources": array(choice(r.requirement_id for r in spec.requirements)),
            "after": array({"type": "string"}),
            "emit": array(choice(spec.output_keys)),
            "details_json": {"type": ["string", "null"]},
        }
    )
    return object_schema({"nodes": array(node), "questions": array({"type": "string"})})


def source_calls(spec, catalog):
    """Recognize whole positive instructions only. Context, RESULT data and negative clauses cannot set arguments."""
    hints = {}
    seen = set()
    for r in spec.requirements:
        span = r.source
        location = (span.start, span.end)
        if (
            r.quantity
            or location in seen
            or any(
                other.source.start <= span.start
                and span.end <= other.source.end
                and (other.source.start, other.source.end) != location
                for other in spec.requirements
            )
        ):
            continue
        seen.add(location)
        text = span.quote.strip().removesuffix(".")
        raw = re.fullmatch(r"Run ([\w-]+)\.([\w.]+)(?: with (\{.*\}))?", text, re.I | re.S)
        read = READ_CLAUSE.fullmatch(text)
        if raw:
            pair = raw[1], raw[2]
            try:
                params = unique_json(raw[3] or "{}")
            except (ValueError, RecursionError):
                hints[r.requirement_id] = {"command": ".".join(pair), "review": "invalid literal command arguments"}
                continue
        elif read:
            pair = READ
            nm = float(read[2])
            wells = (
                [f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13)]
                if read[1].lower() == "all 96 wells"
                else re.findall(WELL, read[1].upper())
            )
            params = {"wells": wells, "wavelength": int(nm) if nm.is_integer() else nm}
            props = catalog[pair].parameters_schema.get("properties", {}) if pair in catalog else {}
            params.update({k: v["const"] for k, v in props.items() if k in READER_FIXED and "const" in v})
        elif re.match(r"^(?:collect|ask|enter)\b", text, re.I):
            # Reuse the reviewed grammar for primitive fields and finite operator choices.
            local_span = span.model_copy(update={"start": 0, "end": len(span.quote)})
            clause = r.model_copy(update={"source": local_span})
            form_spec = spec.model_copy(update={"protocol_text": span.quote, "requirements": (clause,)})
            try:
                forms = from_prose(form_spec, catalog)
            except PlanningError:
                continue
            if len(forms) == 1 and forms[0].operation == "operator.input" and not forms[0].repeat_until:
                hints[r.requirement_id] = {"command": "operator.input", "form": forms[0].form.model_dump(mode="json")}
            continue
        elif re.fullmatch(r"(?:calculate|compute|find) (?:the )?mean (?:absorbance|optical density|OD)", text, re.I):
            hints[r.requirement_id] = {"command": "plate_mean"}
            continue
        else:
            continue
        if pair not in catalog:
            hints[r.requirement_id] = {"review": "The requested operation is absent from the supplied scoped catalog."}
        else:
            hints[r.requirement_id] = {"command": ".".join(pair), "parameters": params}
    return hints


def unique_json(text):
    """Reject duplicate keys at every depth instead of silently choosing one proposed value."""

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                msg = "duplicate JSON key"
                raise ValueError(msg)
            result[key] = value
        return result

    def nonfinite(_):
        msg = "non-finite JSON number"
        raise ValueError(msg)

    return json.loads(text, object_pairs_hook=pairs, parse_constant=nonfinite)


def details(node, source_parameters):
    raw = node["details_json"]
    try:
        extra = {} if raw is None else unique_json(raw)
    except (ValueError, RecursionError) as exc:
        raise PlanningError(
            Rule.PROPOSAL,
            "invalid JSON",
            "JSON object or null",
            "planner/response",
            "Correct the optional node details.",
            node["id"],
        ) from exc
    # Providers sometimes echo the literal command arguments without the parameters wrapper.
    # Normalize only an exact, type-preserving match to the independently parsed source.
    if source_parameters is not None and json.dumps(extra, sort_keys=True) == json.dumps(
        source_parameters, sort_keys=True
    ):
        return {"parameters": source_parameters}
    allowed = {
        "parameters",
        "form",
        "window",
        "when",
        "repeat_until",
        "max_iterations",
        "plate_move",
        "quantity_bindings",
    }
    if not isinstance(extra, dict) or extra.keys() - allowed:
        fail(Rule.PROPOSAL, "invalid node details", sorted(allowed), "Use only reviewed Action settings.", node["id"])
    if "parameters" in extra and not isinstance(extra["parameters"], dict):
        fail(
            Rule.SCHEMA, "non-object parameters", "argument object", "Supply the command's named arguments.", node["id"]
        )
    return extra


def cited_ids(node, spec):
    selected = set(node["sources"])
    spans = [r.source for r in spec.requirements if r.requirement_id in selected]
    # Include nested quantity spans and duplicate intake citations of the same clause.
    # A model need not reproduce generated requirement suffixes.
    return [
        r.requirement_id
        for r in spec.requirements
        if any(span.start <= r.source.start and r.source.end <= span.end for span in spans)
    ]


def operation_fields(node, commands, result, extra, effects, params, spec):
    key, command, parents = node["id"], node["command"], node["after"]
    fields = {}
    if command in commands:
        resource, operation = pair = commands[command]
        kind, resources = "device", [resource]
        if pair == READ:
            fields = READ_FIELDS
        if pair in EFFECTS:
            name, value, output = EFFECTS[pair]
            effects[name] = value
            if output:
                fields[output] = {"type": "boolean"}
    else:
        kind, operation = LOCAL[command], command
        resources = ["operator"] if kind == "operator" else []
        if operation == "plate_mean":
            candidates = [
                p
                for p in parents
                if result[p]["kind"] == "device"
                and result[p]["operation"] == READ[1]
                and result[p]["resources"] == ["reader"]
            ]
            if len(candidates) != 1 or (params and params != {"read_action_id": candidates[0]}):
                fail(
                    Rule.REFERENCE,
                    parents,
                    "one direct absorbance read",
                    "Link plate_mean to its source read.",
                    key,
                )
            params = {"read_action_id": candidates[0]}
            fields = {"mean": {"type": "number"}}
        elif operation == "result.project":
            mapping = params.get("fields")
            if not isinstance(mapping, dict) or not mapping:
                fail(Rule.REFERENCE, key, "field references", "Map result fields to earlier observed outputs.", key)
            for name, ref in mapping.items():
                producer = (
                    result.get(ref.get("action_id"))
                    if isinstance(ref, dict) and isinstance(ref.get("action_id"), str)
                    else None
                )
                if not producer or not isinstance(ref.get("field"), str) or ref["action_id"] not in parents:
                    fail(Rule.REFERENCE, key, "direct field reference", "Identify the observed result producer.", key)
                schema = (producer.get("form") or {}).get(
                    "fields_schema", producer["expected_effects"].get("outputs_schema", {})
                )
                if ref["field"] not in schema.get("properties", {}):
                    fail(Rule.OUTPUTS, ref, "declared producer field", "Select an observed producer field.", key)
                fields[name] = schema["properties"][ref["field"]]
        elif operation == "science.wash_result":
            fields = {
                n: {} for n in ("protocol", "plate", "wavelength_nm", "readings", "mean", "above_threshold", "passed")
            }
    if fields:
        effects["outputs_schema"] = object_schema(fields)
    form = extra.get("form") or {}
    if not isinstance(form, dict) or not isinstance(form.get("fields_schema", {}), dict):
        fail(Rule.FORM, key, "operator form schema", "Supply a reviewed operator form.", key)
    produced = form.get("fields_schema", {}).get("required", []) if kind == "operator" else fields
    if not isinstance(produced, (list, dict)) or any(not isinstance(f, str) for f in produced):
        fail(Rule.FORM, key, "required field names", "Identify the form's required fields.", key)
    if not set(node["emit"]) <= set(produced).intersection(spec.output_keys):
        fail(Rule.OUTPUTS, node["emit"], list(produced), "Emit only requested fields that this action produces.", key)
    return kind, operation, resources, params


def bind_quantities(action, spec, catalog, bindings, source_parameters):
    key = action["action_id"]
    ids, params = action["requirement_ids"], action["parameters"]
    # Native units come from the supplied capability. A unique parameter match is sufficient;
    # ambiguous matches need an explicit, validated quantity binding.
    if not isinstance(bindings, dict):
        fail(Rule.QUANTITY, key, "requirement-to-parameter mapping", "Supply named quantity bindings.", key)
    try:
        wire = Action.model_validate_json(json.dumps(action, allow_nan=False))
    except (ValueError, TypeError) as exc:
        raise PlanningError(
            Rule.GRAPH, key, "canonical action", "planner/response", "Review node settings.", key
        ) from exc
    for req in spec.requirements:
        if req.quantity and req.requirement_id in ids and req.requirement_id not in bindings:
            matching = [
                p
                for p, v in params.items()
                if type(v) in (float, int) and quantity_value(req.quantity, parameter_unit(wire, p, catalog)) == v
            ]
            if len(matching) == 1:
                bindings[req.requirement_id] = matching[0]
    if not source_parameters:
        for name, value in params.items():
            unit = parameter_unit(wire, name, catalog)
            if type(value) not in (int, float) or not unit or name in bindings.values():
                continue
            if (
                wire.resources == ("reader",)
                and wire.operation == READ[1]
                and name in READER_FIXED
                and catalog[READ].parameters_schema.get("properties", {}).get(name, {}).get("const") == value
            ):
                continue
            fail(
                Rule.QUANTITY,
                name,
                "cited source quantity or literal command setting",
                "Ground the dimensional argument in a source requirement before review.",
                key,
            )
    if bindings:
        action["expected_effects"]["quantity_bindings"] = bindings


def has_separate_instruction(spec, ids, hints):
    """Known command spans, settings and RESULT declarations cannot authorize another physical operation."""
    bound_spans = [r.source for r in spec.requirements if r.requirement_id in hints]
    for r in spec.requirements:
        text = r.source.quote.strip()
        if (
            r.requirement_id not in ids
            or r.quantity
            or any(s.start <= r.source.start and r.source.end <= s.end for s in bound_spans)
        ):
            continue
        if re.match(r"(?:RESULT|OUTPUT)\s*(?:(?:keys|fields)\s*)?:|report\b|use\s+\w+\s*=", text, re.I):
            continue
        if re.fullmatch(r"[^;.!?]+\bis already loaded[^;.!?]*[.]?", text, re.I) or re.fullmatch(
            r"Leave (?:the )?plate in (?:the )?[\w -]+[.]?", text, re.I
        ):
            continue
        return True
    return False


def lower_nodes(spec, nodes, commands, catalog, hints):
    result = {}
    covered_calls = set()
    for rid, hint in hints.items():
        if "command" not in hint:
            fail(Rule.CAPABILITY, rid, "available scoped command", hint["review"])
    for node in nodes:
        key, command, parents = node["id"], node["command"], node["after"]
        if not key.strip() or key in result or len(set(parents)) != len(parents) or not set(parents) <= result.keys():
            fail(
                Rule.GRAPH,
                parents,
                "unique ID and earlier prerequisites",
                "Order each producer before its consumer.",
                key,
            )
        ids = cited_ids(node, spec)
        matches = [rid for rid in ids if rid in hints and hints[rid].get("command") == command]
        source_parameters = hints[matches[0]].get("parameters") if len(matches) == 1 else None
        extra = details(node, source_parameters)
        params = extra.pop("parameters", {})
        bindings = extra.pop("quantity_bindings", {})
        effects = {}
        if "plate_move" in extra:
            effects["plate_move"] = extra.pop("plate_move")
        if not ids:
            fail(
                Rule.REFERENCE,
                node["sources"],
                "cited source requirements",
                "Identify the instruction for this node.",
                key,
            )
        if len(matches) > 1 or covered_calls.intersection(matches):
            fail(
                Rule.COVERAGE,
                matches,
                "one node per cited explicit instruction",
                "Represent separate instructions separately and a single instruction once.",
                key,
            )
        if command in commands and not matches and not has_separate_instruction(spec, ids, hints):
            fail(
                Rule.INSTRUCTION,
                command,
                "cited instruction for this device action",
                "Identify a source instruction justifying this additional device operation.",
                key,
            )
        if matches:
            hint = hints[matches[0]]
            source = next(r.source for r in spec.requirements if r.requirement_id == matches[0])
            if re.search(r"\bonce[.]?$", source.quote.strip(), re.I) and (
                extra.get("max_iterations", 1) != 1 or extra.get("repeat_until") is not None
            ):
                fail(Rule.INSTRUCTION, key, "one measurement", "Preserve the specified measurement count.", key)
            if "review" in hint:
                fail(Rule.SCHEMA, matches[0], "valid literal arguments", "Review the original command arguments.", key)
            if "form" in hint:
                supplied = extra.get("form", hint["form"])
                if not isinstance(supplied, dict) or supplied.get("fields_schema") != hint["form"]["fields_schema"]:
                    fail(Rule.FORM, key, matches[0], "Keep the requested operator fields and finite choices.", key)
                extra["form"] = supplied
            if "parameters" in hint:
                if params and json.dumps(params, sort_keys=True) != json.dumps(hint["parameters"], sort_keys=True):
                    fail(
                        Rule.QUANTITY,
                        key,
                        "literal source arguments",
                        "Keep the cited command arguments unchanged.",
                        key,
                    )
                params = dict(hint["parameters"])
            covered_calls.update(matches)
        if command in commands:
            for r in spec.requirements:
                if r.requirement_id not in ids or not re.match(r"^Use\s+\w+\s*=", r.source.quote, re.I):
                    continue
                assignments = re.findall(
                    r'\b(\w+)\s*=\s*("(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?|true|false)(?![\w.])', r.source.quote.rstrip(".")
                )
                for name, literal in assignments:
                    if name in params and params[name] != json.loads(literal):
                        fail(
                            Rule.QUANTITY, name, r.requirement_id, "Preserve the explicit named protocol setting.", key
                        )
        kind, operation, resources, params = operation_fields(node, commands, result, extra, effects, params, spec)
        effects["output_keys"] = node["emit"]
        action = dict(
            action_id=key,
            kind=kind,
            operation=operation,
            resources=resources,
            depends_on=parents,
            requirement_ids=ids,
            parameters=params,
            expected_effects=effects,
            **extra,
        )
        bind_quantities(action, spec, catalog, bindings, any("parameters" in hints[rid] for rid in matches))
        result[key] = action

    missing = set(hints) - covered_calls
    if missing:
        fail(
            Rule.COVERAGE,
            sorted(missing),
            "requested operation linked to its instruction",
            "Implement each explicit command and computation using its cited source.",
        )
    return list(result.values())
