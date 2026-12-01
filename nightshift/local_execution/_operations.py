"""Reviewed local action semantics. Inputs and reducers use the planner's v1 vocabulary."""

from graphlib import TopologicalSorter
from math import isfinite

from jsonschema import Draft202012Validator
from referencing import Registry
from shared.library.science import plate_mean, wash_result

READ = "measurement_controller.read_absorbance"
SHAKE = "shaker_controller.start_for_time"
WASH = "science.wash_result"
SETTINGS = {
    "carrier_controller.extend": ("reader", "reader.carrier", "extended"),
    "carrier_controller.retract": ("reader", "reader.carrier", "retracted"),
    "clamp_controller.secure": ("bioshake", "bioshake.clamp", "secured"),
    "clamp_controller.release": ("bioshake", "bioshake.clamp", "released"),
}
DEVICES = {op: metadata[0] for op, metadata in SETTINGS.items()} | {READ: "reader", SHAKE: "bioshake"}
OPERATIONS = {
    "device": set(DEVICES),
    "compute": {"plate_mean", "result.project", WASH},
    "wait": {"wait"},
    "operator": {"operator.confirm", "operator.input"},
}


class Blocked(ValueError):
    """The mock cannot establish this action's semantics or its preconditions."""


def require(condition, explanation):
    if not condition:
        raise Blocked(explanation)


def ordered(plan):
    actions = {a.action_id: a for a in plan.actions}
    graph = TopologicalSorter()
    for a in plan.actions:
        graph.add(a.action_id, *a.depends_on, *((a.when.action_id,) if a.when else ()))
    return [actions[key] for key in graph.static_order()]


def preflight(action, by_id):
    op, params = action.operation, action.parameters
    require(op in OPERATIONS[action.kind], f"Unsupported {action.kind} operation {op}")
    require(not action.window, "Anchored time windows need an observed execution clock")
    if action.repeat_until:
        require(
            op == "operator.input" and action.repeat_until.action_id == action.action_id,
            "Only bounded repeats over this operator form's own answer are supported",
        )
    effects = action.expected_effects
    supported_effects = {"outputs_schema", "output_keys", "quantity_bindings", "plate_move"}
    if op in SETTINGS:
        _, resource, value = SETTINGS[op]
        field = resource.split(".")[1]
        supported_effects.add(field)
        require(effects.get(field, value) == value, f"The fixture cannot produce the requested {field} state")
    require(not effects.keys() - supported_effects, f"Unsupported expected effects for {op}")
    if "plate_move" in action.expected_effects:
        move = action.expected_effects["plate_move"]
        require(
            op == "operator.confirm"
            and isinstance(move, dict)
            and set(move) == {"plate", "from", "to"}
            and all(isinstance(v, str) and v for v in move.values()),
            "Unsupported plate move",
        )
        stations = {"BENCH", "OPERATOR", "IN_1", "IN_2", "OUT_1", "OUT_2", "BIOSHAKE", "READER"}
        require(move["from"] in stations and move["to"] in stations, "Unsupported transfer station")
    if action.kind == "operator":
        require(not params, "Operator arguments must be in the form schema")
        schema = action.form.fields_schema
        Draft202012Validator.check_schema(schema)
        require(schema.get("type") == "object", "Expected an object form")
        if op == "operator.confirm":
            require(not schema.get("properties") and not schema.get("required"), "Confirmation must take an empty form")
    elif op == "wait":
        require(
            set(params) == {"duration_s"}
            and type(params["duration_s"]) in (int, float)
            and isfinite(params["duration_s"])
            and params["duration_s"] >= 0,
            "Invalid wait duration",
        )
    elif op == "plate_mean":
        key = params.get("read_action_id")
        require(
            set(params) == {"read_action_id"}
            and isinstance(key, str)
            and key in by_id
            and by_id[key].operation == READ,
            "plate_mean requires an identified absorbance read",
        )
        # A04 allows another action between the read and reduction. The read must still be causal.
        pending, seen = list(action.depends_on), set()
        while pending:
            parent = pending.pop()
            if parent not in seen:
                seen.add(parent)
                pending.extend(by_id[parent].depends_on)
        require(key in seen, "The mean's read must precede it by dependency")
    elif op in {WASH, "result.project"}:
        if op == WASH:
            require(
                set(params) == {"barcode", "threshold", "wavelength_nm", "readings"}
                and type(params["threshold"]) in (float, int)
                and isfinite(params["threshold"]),
                "Wash reduction needs a numeric threshold and observed barcode, wavelength and readings",
            )
            refs = {k: v for k, v in params.items() if k != "threshold"}
        else:
            refs = params.get("fields")
            require(set(params) == {"fields"} and isinstance(refs, dict) and bool(refs), "Missing result field mapping")
        for ref in refs.values():
            require(
                isinstance(ref, dict)
                and set(ref) == {"action_id", "field"}
                and isinstance(ref["field"], str)
                and ref["action_id"] in action.depends_on,
                "Results require direct observed-field dependencies",
            )
        if op == WASH:
            reader = by_id[refs["readings"]["action_id"]]
            require(
                reader.operation == READ
                and refs["readings"]["field"] == "readings"
                and refs["wavelength_nm"] == {"action_id": reader.action_id, "field": "wavelength_nm"}
                and len(reader.parameters.get("wells", ())) == 96
                and by_id[refs["barcode"]["action_id"]].operation == "operator.input",
                "Wash requires an operator barcode and a full plate from one reader observation",
            )


def schema_valid(schema, value):
    return Draft202012Validator(
        schema, registry=Registry(), format_checker=Draft202012Validator.FORMAT_CHECKER
    ).is_valid(value)


def matches(condition, outputs):
    fields = outputs.get(condition.action_id, {})
    require(condition.field in fields, "The condition's source field has no observation")
    actual = fields[condition.field]
    return isinstance(actual, bool) == isinstance(condition.equals, bool) and actual == condition.equals


def reduce_action(action, outputs, by_id):
    p = action.parameters
    if action.operation == "plate_mean":
        source = p["read_action_id"]
        return {"mean": plate_mean(outputs[source]["readings"], by_id[source].parameters["wells"])}
    if action.operation == "result.project":
        return {key: outputs[ref["action_id"]][ref["field"]] for key, ref in p["fields"].items()}
    kwargs = {key: outputs[ref["action_id"]][ref["field"]] for key, ref in p.items() if key != "threshold"}
    return wash_result(threshold=p["threshold"], **kwargs)


def simulate(action):
    """Return a synthetic observation produced by this fixture and the resource changes."""
    op, p = action.operation, action.parameters
    if op in SETTINGS:
        device, key, value = SETTINGS[op]
        return ({"carrier_retracted": value == "retracted"} if device == "reader" else {}), {key: value}
    if op == READ:
        # Inert reference-plate fixture. A well's value is independent of request order or pass thresholds.
        wells = {w: (12 * (ord(w[0]) - ord("A")) + int(w[1:])) / 10000 for w in p["wells"]}
        return {"readings": wells, "wavelength_nm": p["wavelength"]}, {}
    if op == SHAKE:
        return {"speed_rpm": p["speed"], "simulated_duration_s": p["duration"]}, {}
    if op == "wait":
        return {"simulated_duration_s": p["duration_s"]}, {}
    msg = f"Unsupported fixture operation {op}"
    raise Blocked(msg)
