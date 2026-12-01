"""Reviewed v1 action templates. All protocol values enter generated Python as literals."""

import keyword
import math
import re
from dataclasses import dataclass

from nightshift.contracts import Action


class Rejected(ValueError):
    def __init__(self, message, action_id=None):
        super().__init__(message)
        self.action_id = action_id


@dataclass(frozen=True)
class Template:
    imports: tuple[str, ...]
    body: tuple[str, ...]
    outputs: dict[str, type]
    declarations: tuple[str, ...] = ()


SECURE = "clamp_controller.secure"
SHAKE = "shaker_controller.start_for_time"
RELEASE = "clamp_controller.release"
READER = "Infinite 200 Pro"
SHAKER = "BioShake 3000-T elm"
OPTICS = dict(wavelength=492, reference_wavelength=0, bandwidth=10, flashes=10, settle_time=0, plate_layout="96")
WASH_FIELDS = {
    "protocol": str,
    "plate": str,
    "wavelength_nm": int,
    "readings": dict,
    "mean": float,
    "above_threshold": list,
    "passed": bool,
}


def require(ok, message):
    if not ok:
        raise Rejected(message)


def keys(value, names):
    require(isinstance(value, dict) and set(value) == set(names), f"Expected fields {sorted(names)!r}")


def number(value):
    if type(value) not in (float, int):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def device_template(action, *, local_reader_mock):
    op, params = action.operation, action.parameters
    if op in (SECURE, SHAKE, RELEASE):
        resource, display = "bioshake", SHAKER
        func = {SECURE: "secure_clamp", SHAKE: "shake_plate", RELEASE: "release_clamp"}[op]
    elif op in ("carrier_controller.extend", "carrier_controller.retract", "measurement_controller.read_absorbance"):
        resource, display = "reader", READER
        func = {
            "carrier_controller.extend": "extend_carrier",
            "carrier_controller.retract": "retract_carrier",
            "measurement_controller.read_absorbance": "read_absorbance",
        }[op]
    else:
        msg = f"No reviewed device template for {op!r}"
        raise Rejected(msg)

    require(resource in action.resources, f"{op} requires the {resource!r} resource")
    imports = (
        "from shared.devices import DEVICE_SETS, current_device_set",
        f"from shared.steps.{resource} import {func}",
    )
    method = func
    if local_reader_mock:
        require(resource == "reader", "The local reader binding supports only reader commands")
        imports = (
            "from shared.devices import DEVICE_SETS, current_device_set",
            "from nightshift.compiler.local_reader import checked_reader",
            "from ._mock_plan import SPEC, PLAN",
        )
        method = f"checked_reader(SPEC, PLAN, {action.action_id!r}).{func}"
    device = f"{display + ' - '!r} + DEVICE_SETS[current_device_set()]"
    if op == SHAKE:
        keys(params, ("speed", "duration", "acceleration"))
        rpm, duration, accel = (params[k] for k in ("speed", "duration", "acceleration"))
        require(
            integer(rpm, 100, 2500) and integer(duration, 1, 999999) and integer(accel, 1, 10),
            "Timed shake arguments outside the documented integer ranges",
        )
        line = f"return await shake_plate({device}, speed_rpm={rpm}, duration_s={duration}, acceleration_s={accel})"
        return Template(imports, (line,), {"started_at": str, "ended_at": str, "speed_rpm": int})
    if func == "read_absorbance":
        keys(params, (*OPTICS, "wells"))
        require(
            all(type(params[k]) is type(v) and params[k] == v for k, v in OPTICS.items()),
            "Reader settings do not match the reviewed 492 nm step",
        )
        wells = params["wells"]
        require(
            isinstance(wells, list)
            and wells
            and all(isinstance(w, str) and re.fullmatch(r"[A-H](?:[1-9]|1[0-2])", w) for w in wells)
            and len(set(wells)) == len(wells),
            "Reader requires unique wells A1 through H12",
        )
        return Template(
            imports,
            (
                f"readings = await {method}({device}, wells={wells!r})",
                "return {'readings': readings, 'wavelength_nm': 492}",
            ),
            {"readings": dict, "wavelength_nm": int},
        )
    keys(params, ())
    outputs = {"carrier_retracted": op.endswith(".retract")} if resource == "reader" else {}
    return Template(
        imports,
        (f"await {method}({device})", f"return {outputs!r}"),
        {key: type(value) for key, value in outputs.items()},
    )


def form_template(action, index):
    form = action.form
    keys(action.parameters, ())
    schema = form.fields_schema
    if action.operation == "operator.confirm":
        require(schema in ({}, {"type": "object", "properties": {}}), "Confirmation takes an empty form")
        return Template(
            ("from shared.utils.operator_input import operator_confirm",),
            (f"await operator_confirm({form.prompt!r})", "return {}"),
            {},
        )
    require(action.operation == "operator.input", "Unknown operator operation")
    require(
        set(schema) <= {"type", "properties", "required", "additionalProperties", "description"}
        and schema.get("type") == "object"
        and schema.get("additionalProperties", False) is False,
        "Expected a closed object form schema",
    )
    props, required = schema.get("properties"), schema.get("required")
    require(
        isinstance(props, dict)
        and props
        and isinstance(required, list)
        and all(isinstance(k, str) for k in required)
        and len(required) == len(props)
        and set(required) == set(props),
        "All form fields must be required",
    )
    desc = schema.get("description", form.prompt)
    require(isinstance(desc, str), "Form description must be text")
    name = f"OperatorInput{index}"
    declarations = [f"class {name}(RunInput):"]
    types = {"boolean": bool, "string": str, "number": float, "integer": int}
    outputs = {}
    for key, field in props.items():
        require(
            isinstance(field, dict) and isinstance(field.get("type"), str) and field["type"] in types,
            f"Unsupported type for form field {key!r}",
        )
        require(set(field) <= {"type", "enum", "description", "title"}, f"Unsupported constraints on {key!r}")
        outputs[key] = types[field["type"]]
        annotation = outputs[key].__name__
        if "enum" in field:
            choices = field["enum"]
            require(
                annotation == "str"
                and isinstance(choices, list)
                and choices
                and all(isinstance(c, str) for c in choices),
                "Only string choices are supported",
            )
            annotation = "Literal[" + ", ".join(map(repr, choices)) + "]"
        require(re.fullmatch(r"[a-z][a-z0-9_]*", key) and not keyword.iskeyword(key), "Invalid form field name")
        # Aliases preserve protocol field names even when they collide with RunInput methods.
        args = [f"alias={key!r}"]
        if "enum" not in field:
            args.append("strict=True")
        for attr in ("description", "title"):
            if attr in field:
                require(isinstance(field[attr], str), f"Expected text for {attr}")
                args.append(f"{attr}={field[attr]!r}")
        declarations.append(f"    answer_{len(declarations)}: {annotation} = Field({', '.join(args)})")
    return Template(
        (
            "from prefect.input import RunInput",
            "from pydantic import Field",
            "from typing import Literal",
            "from shared.utils.operator_input import ask_operator",
        ),
        (
            f"answer = await ask_operator({form.prompt!r}, {name}, description={desc!r})",
            "return answer.model_dump(by_alias=True)",
        ),
        outputs,
        tuple(declarations),
    )


def reference(value, action, producers):
    keys(value, ("action_id", "field"))
    source, field = value["action_id"], value["field"]
    require(
        isinstance(source, str)
        and source in action.depends_on
        and isinstance(field, str)
        and field in producers[source].outputs,
        "Result reference needs a declared dependency and observed field",
    )
    return f"observed[{source!r}][{field!r}]"


def template(action: Action, index, producers, actions, *, local_reader_mock):
    if action.kind == "device":
        return device_template(action, local_reader_mock=local_reader_mock)
    if action.kind == "operator":
        return form_template(action, index)
    params = action.parameters
    if action.kind == "compute" and action.operation == "plate_mean":
        keys(params, ("read_action_id",))
        source_id = params["read_action_id"]
        readings = reference({"action_id": source_id, "field": "readings"}, action, producers)
        source = actions[source_id]
        require(
            source.kind == "device" and source.operation == "measurement_controller.read_absorbance",
            "Plate mean requires an observed absorbance read",
        )
        wells = source.parameters["wells"]
        return Template(
            ("from shared.library.science import plate_mean",),
            (f"return {{'mean': plate_mean({readings}, wells={wells!r})}}",),
            {"mean": float},
        )
    if action.kind == "wait" and action.operation == "wait":
        keys(params, ("duration_s",))
        seconds = params["duration_s"]
        require(number(seconds) and seconds >= 0, "Wait duration must be finite nonnegative seconds")
        return Template(("import asyncio",), (f"await asyncio.sleep({seconds!r})", "return {}"), {})
    if action.kind == "compute" and action.operation == "result.project":
        keys(params, ("fields",))
        fields = params["fields"]
        require(isinstance(fields, dict) and fields, "Result projection requires observed fields")
        pairs = [f"{k!r}: {reference(v, action, producers)}" for k, v in fields.items()]
        return Template(
            (),
            ("return {" + ", ".join(pairs) + "}",),
            {k: producers[v["action_id"]].outputs[v["field"]] for k, v in fields.items()},
        )
    if action.kind == "compute" and action.operation == "science.wash_result":
        keys(params, ("barcode", "readings", "threshold", "wavelength_nm"))
        require(number(params["threshold"]), "Expected a finite OD threshold")
        args = [reference(params[k], action, producers) for k in ("barcode", "readings", "wavelength_nm")]
        read_src = params["readings"]["action_id"]
        require(
            params["readings"]["field"] == "readings"
            and params["wavelength_nm"] == {"action_id": read_src, "field": "wavelength_nm"}
            and actions[read_src].operation == "measurement_controller.read_absorbance",
            "Wash measurements and optical settings must come from the same reader action",
        )
        require(len(actions[read_src].parameters["wells"]) == 96, "Wash computation requires a full plate")
        barcode = params["barcode"]
        require(
            actions[barcode["action_id"]].operation == "operator.input"
            and producers[barcode["action_id"]].outputs[barcode["field"]] is str,
            "Barcode must come from an operator text field",
        )
        return Template(
            ("from shared.library.science import wash_result",),
            (f"return wash_result({args[0]}, {args[1]}, {params['threshold']!r}, {args[2]})",),
            WASH_FIELDS,
        )
    msg = f"No reviewed {action.kind} template for {action.operation!r}"
    raise Rejected(msg)
