"""Compose common prose instructions. Match whole clauses to preserve qualifiers."""

import json
import re
from collections import defaultdict

from nightshift.contracts import Action, Condition, OperatorForm

from ._markdown import OUTPUT, result_fields, section_roles
from ._validation import PlanningError, Rule, parameter_unit, quantity_value


def object_schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def clean(quote):
    return quote.strip().removesuffix(".")


NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
TIME = rf"({NUMBER})\s*(milliseconds?|ms|seconds?|secs?|s|minutes?|mins?|min)"
STATION = r"(BENCH|OPERATOR|IN_[12]|OUT_[12]|BIOSHAKE|READER)"
WELL = r"[A-H](?:1[0-2]|[1-9])"
WELL_LIST = rf"{WELL}(?:(?:,\s*(?:and\s+)?|\s+and\s+){WELL})*"
FIELD = r"[A-Za-z_]\w*"
EFFECTS = {
    ("reader", "carrier_controller.extend"): ("carrier", "extended", "carrier_retracted"),
    ("reader", "carrier_controller.retract"): ("carrier", "retracted", "carrier_retracted"),
    ("bioshake", "clamp_controller.secure"): ("clamp", "secured", None),
    ("bioshake", "clamp_controller.release"): ("clamp", "released", None),
}


def seconds(number, unit):
    unit = unit.lower()
    scale = 0.001 if unit.startswith(("ms", "millisecond")) else 60 if unit.startswith("min") else 1
    return float(number) * scale


def scalar(value):
    return int(value) if value.is_integer() else value


def clauses(spec):
    """Group quantity/citation spans under their enclosing instruction, independent of ID conventions."""
    groups = []
    for req in sorted(spec.requirements, key=lambda r: (r.source.start, -r.source.end, r.quantity is not None)):
        if groups and groups[-1][0].source.end > req.source.start:
            if req.source.end > groups[-1][0].source.end:
                raise PlanningError(
                    Rule.SPAN,
                    req.requirement_id,
                    "nested or disjoint requirements",
                    spec.experiment_id,
                    "Clarify the partially overlapping instructions.",
                )
            groups[-1].append(req)
        else:
            groups.append([req])
    return groups


def from_prose(spec, catalog):
    actions = []
    producers = defaultdict(list)
    result_reqs = []

    groups = clauses(spec)
    sections = section_roles(spec, groups)

    def lower_clause(group):
        req = group[0]
        rid = req.requirement_id
        text = clean(req.source.quote)
        source = f"ExperimentSpec/{spec.experiment_id}#requirements/{rid}"
        ids = tuple(r.requirement_id for r in group)
        condition = None

        def block(message, expected="supported, unambiguous instruction"):
            raise PlanningError(Rule.INSTRUCTION, req.source.quote, expected, source, message)

        def emit(
            suffix,
            kind,
            op,
            *,
            device=None,
            resources=(),
            parameters=None,
            effects=None,
            fields=None,
            repeat=None,
            limit=1,
            output_names=(),
            inputs=(),
        ):
            action_id = f"{rid}-{suffix}"
            effects = dict(effects or {})
            selected = [key for key in output_names if key in spec.output_keys]
            if selected:
                effects["output_keys"] = selected
            preceding = actions[-1] if actions else None
            if preceding and preceding.when and preceding.when != condition:
                # The wire contract has no implicit join on a skipped predecessor.
                # Two exclusive arms can share their unconditional predecessor.
                if (
                    not condition
                    or condition.action_id != preceding.when.action_id
                    or condition.field != preceding.when.field
                    or condition.equals == preceding.when.equals
                ):
                    block("Specify the join after the conditional action using a structured graph.")
                previous = next((a for a in reversed(actions) if not a.when), None)
            else:
                previous = preceding
            dependencies = [previous.action_id] if previous else []
            dependencies.extend(inputs)
            args = dict(
                action_id=action_id,
                kind=kind,
                operation=op,
                parameters=parameters or {},
                resources=(device,) if device else resources,
                requirement_ids=ids,
                depends_on=tuple(dict.fromkeys(dependencies)),
                when=condition,
                expected_effects=effects,
                form=fields,
                repeat_until=repeat,
                max_iterations=limit,
            )
            action = Action(**args)
            # Link contained quantities only when the scalar and native unit uniquely identify a parameter.
            bindings = {}
            for r in group:
                if r.quantity:
                    keys = [
                        k
                        for k, v in action.parameters.items()
                        if type(v) in (int, float)
                        and quantity_value(r.quantity, parameter_unit(action, k, catalog)) == v
                    ]
                    if set(keys) == {"duration", "acceleration"} and op == "shaker_controller.start_for_time":
                        # A source duration can coincide with the instrument's chosen acceleration.
                        after = req.source.quote[r.source.end - req.source.start :]
                        before = req.source.quote[: r.source.start - req.source.start]
                        if re.match(r"\s+acceleration\b", after, re.I):
                            keys = ["acceleration"]
                        elif re.search(r"\bfor\s*$", before, re.I):
                            keys = ["duration"]
                    if len(keys) == 1:
                        bindings[r.requirement_id] = keys[0]
            if bindings:
                effects["quantity_bindings"] = bindings
                action = Action(**(args | {"expected_effects": effects}))
            actions.append(action)
            schema = fields.fields_schema if fields else effects.get("outputs_schema", {})
            for field in schema.get("required", []):
                producers[field].append(action)

        def device(suffix, resource, op, parameters=None):
            if (resource, op) not in catalog:
                raise PlanningError(
                    Rule.CAPABILITY,
                    [resource, op],
                    "command in supplied catalog",
                    source,
                    "Supply the reviewed capability for this resource.",
                )
            effects = {}
            output_names = ()
            if (resource, op) == ("reader", "measurement_controller.read_absorbance"):
                effects = {
                    "outputs_schema": object_schema(
                        {"readings": {"type": "object"}, "wavelength_nm": {"type": "number"}}
                    )
                }
                output_names = ("readings", "wavelength_nm")
            predicted = EFFECTS.get((resource, op))
            if predicted:
                key, value, output = predicted
                effects = {key: value}
                if output:
                    effects["outputs_schema"] = object_schema({output: {"type": "boolean"}})
                    output_names = (output,)
            emit(
                suffix, "device", op, device=resource, parameters=parameters, effects=effects, output_names=output_names
            )

        if gate := re.fullmatch(rf"If `?({FIELD})`? (?:is|equals) (.+?),\s*(.+)", text, re.I):
            field, literal, text = gate.groups()
            try:
                value = json.loads(literal)
            except ValueError:
                value = literal.strip("`")
            sources = producers[field]
            if len(sources) != 1 or sources[0].when or type(value) not in (str, bool, int, float):
                block("Name a unique unconditional producer and a scalar comparison value.")
            condition = Condition(action_id=sources[0].action_id, field=field, equals=value)

        declaration = re.fullmatch(r"(?:result|output)(?: keys| fields)?\s*:\s*(.+)", text, re.I)
        section, fenced = sections[req.source.start]
        if fenced and not req.source.quote.startswith("{"):
            block("Use a JSON object with null placeholders inside an output keys fence.")
        if section == "operator inputs" and not re.fullmatch(
            r"(?:ask(?: the operator)? for|collect|enter) .+", text, re.I
        ):
            block("Specify a typed operator field in the operator inputs section.")
        if declaration or section in OUTPUT:
            fields = declaration[1] if declaration else text
            names = result_fields(fields, section)
            if condition or not names:
                block("Declare the exact top-level RESULT field names.")
            if len(names) != len(set(names)) or not set(names) <= set(spec.output_keys):
                block("Clarify the RESULT field declaration.")
            result_reqs.append((ids, names))
        elif m := re.fullmatch(r"(extend|retract) (?:the )?(?:empty )?(?:reader(?:'s)? |plate )?carrier", text, re.I):
            verb = m[1].lower()
            device(verb, "reader", f"carrier_controller.{verb}")
        elif m := re.fullmatch(r"(secure|release) (?:the )?(?:shaker |bioshake )?clamp", text, re.I):
            verb = m[1].lower()
            device(verb, "bioshake", f"clamp_controller.{verb}")
        elif m := re.fullmatch(
            rf"(?:ask the operator to|have the operator|operator:) (?:move|transfer) plate ([\w-]+) "
            rf"from {STATION} to {STATION}",
            text,
            re.I,
        ):
            plate, origin, destination = m[1], m[2].upper(), m[3].upper()
            if origin == destination:
                block("Specify distinct stations for the plate transfer.")
            resources = ["operator"]
            for station in (origin, destination):
                if station == "READER":
                    device("extend", "reader", "carrier_controller.extend")
                    resources.append("reader")
                if station == "BIOSHAKE":
                    device("release", "bioshake", "clamp_controller.release")
                    resources.append("bioshake")
            emit(
                "transfer",
                "operator",
                "operator.confirm",
                resources=tuple(resources),
                fields=OperatorForm(
                    prompt=f"Move plate {plate} from {origin} to {destination}, then confirm.",
                    fields_schema={"type": "object", "properties": {}},
                ),
                effects={"plate_move": {"plate": plate, "from": origin, "to": destination}},
            )
        elif m := re.fullmatch(rf"wait (?:for )?{TIME}", text, re.I):
            emit("wait", "wait", "wait", parameters={"duration_s": seconds(*m.groups())})
        elif m := re.fullmatch(
            rf"(?:mix|shake) (?:the )?plate(?: on the shaker)? for {TIME} at ({NUMBER}) rpm"
            rf"(?: with ({NUMBER}) s acceleration)?",
            text,
            re.I,
        ):
            device("secure", "bioshake", "clamp_controller.secure")
            # DEVICES.md gives 5 s in its timed-shake example. It is an instrument setting.
            params = {
                "duration": scalar(seconds(m[1], m[2])),
                "speed": scalar(float(m[3])),
                "acceleration": scalar(float(m[4] or 5)),
            }
            device("mix", "bioshake", "shaker_controller.start_for_time", params)
            device("release", "bioshake", "clamp_controller.release")
        elif m := re.fullmatch(
            rf"(?:read (?:the absorbance of )?|measure absorbance (?:in|of) )(?:wells? )?"
            rf"(all 96 wells|{WELL_LIST}|{WELL}:{WELL}) at ({NUMBER}) nm",
            text,
            re.I,
        ):
            selection = m[1].upper()
            if selection == "ALL 96 WELLS":
                wells = [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13)]
            elif ":" in selection:
                first, last = selection.split(":")
                if first[0] > last[0] or int(first[1:]) > int(last[1:]):
                    block("Specify a rectangular well range from top left to bottom right.")
                wells = [
                    f"{chr(row)}{col}"
                    for row in range(ord(first[0]), ord(last[0]) + 1)
                    for col in range(int(first[1:]), int(last[1:]) + 1)
                ]
            else:
                wells = re.findall(WELL, selection)
            if len(wells) != len(set(wells)):
                block("Specify each measured well once.")
            op = "measurement_controller.read_absorbance"
            cap = catalog.get(("reader", op))
            properties = cap.parameters_schema.get("properties", {}) if cap else {}
            params = {k: v["const"] for k, v in properties.items() if isinstance(v, dict) and "const" in v}
            params.update({"wells": wells, "wavelength": scalar(float(m[2]))})
            device("retract", "reader", "carrier_controller.retract")
            device("read", "reader", op, params)
        elif m := re.fullmatch(
            r"(?:calculate|compute|find) (?:the )?mean (?:optical density|absorbance|OD|of (?:those|the) readings)"
            r"(?: of the plate)?",
            text,
            re.I,
        ):
            reads = producers["readings"]
            if len(reads) != 1 or (reads[0].when and reads[0].when != condition):
                block("Identify a single source read for the mean.")
            emit(
                "mean",
                "compute",
                "plate_mean",
                parameters={"read_action_id": reads[0].action_id},
                effects={"outputs_schema": object_schema({"mean": {"type": "number"}})},
                output_names=("mean",),
                inputs=(reads[0].action_id,),
            )
        elif m := re.fullmatch(
            rf"(?:ask(?: the operator)? for|collect|enter) `?({FIELD})`?\s*\(([^)]+)\)"
            rf"(?: until `?({FIELD})`? is (true|false), at most ([1-9]\d*) times(?: in total)?)?",
            text,
            re.I,
        ):
            name, kind, exit_field, value, limit = m.groups()
            types = {"yes/no": "boolean", "boolean": "boolean", "text": "string", "number": "number"}
            if kind.lower().startswith("choice:"):
                choices = [x.strip(" `") for x in re.split(r"\s+or\s+|,\s*", kind.split(":", 1)[1])]
                if not all(choices) or len(set(choices)) != len(choices):
                    block("Provide distinct nonempty choices for the operator.")
                prop = {"type": "string", "enum": choices}
            elif kind.lower() in types:
                prop = {"type": types[kind.lower()]}
            else:
                block("Specify a supported operator field type.")
            if exit_field and (exit_field != name or prop["type"] != "boolean"):
                block("Use a boolean field from this form for its repeat condition.")
            repeat = (
                Condition(action_id=f"{rid}-ask", field=name, equals=value.lower() == "true") if exit_field else None
            )
            emit(
                "ask",
                "operator",
                "operator.input",
                resources=("operator",),
                repeat=repeat,
                limit=int(limit or 1),
                fields=OperatorForm(prompt=req.source.quote, fields_schema=object_schema({name: prop})),
                output_names=(name,),
            )
        elif m := re.fullmatch(r"run ([\w-]+)\.([\w.]+)(?: with (\{.*\}))?", text, re.I):
            try:
                parameters = json.loads(m[3] or "{}")
            except ValueError:
                block("Use a JSON object for the catalog command's parameters.")
            device("command", m[1], m[2], parameters)
        else:
            block("Provide a reviewed action graph for this clause or clarify the instruction.")

    for group in groups:
        lower_clause(group)

    # Attach each result declaration to its actual producer, never to an arbitrary final action.
    for ids, names in result_reqs:
        for i, action in enumerate(actions):
            if set(action.expected_effects.get("output_keys", ())).intersection(names):
                actions[i] = action.model_copy(
                    update={"requirement_ids": tuple(dict.fromkeys((*action.requirement_ids, *ids)))}
                )
    return actions
