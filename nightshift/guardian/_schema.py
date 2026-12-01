"""Offline v1 boundary and capability validation. No SDK client is created."""

import json
import re

from jsonschema import Draft202012Validator, FormatChecker, SchemaError, ValidationError as JsonSchemaError
from pydantic import BaseModel, ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from ._common import issue


def parse(model, value):
    # Revalidate instances too: v1's nested JSON dictionaries are mutable.
    raw = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    return model.model_validate_json(json.dumps(raw, allow_nan=False))


def wire_issue(name, raw, exc):
    loc = ()
    message = str(exc)
    if isinstance(exc, ValidationError):
        err = exc.errors(include_input=False, include_url=False)[0]
        loc, message = err["loc"], err["msg"]
    action = None
    if isinstance(raw, BaseModel):
        raw = raw.model_dump(mode="json")
    if len(loc) > 1 and loc[0] in ("actions", "intervals", "baseline") and isinstance(loc[1], int):
        rows = raw.get(loc[0], []) if isinstance(raw, dict) else []
        if isinstance(rows, (list, tuple)) and loc[1] < len(rows) and isinstance(rows[loc[1]], dict):
            candidate = rows[loc[1]].get("action_id")
            if isinstance(candidate, str) and candidate.strip():
                action = candidate
    return issue(
        "schema.invalid",
        action,
        name,
        message,
        name + "#" + "/".join(map(str, loc)),
        "Correct the wire document and validate it again.",
    )


def validate_schema(schema, value, action, source, rule):
    try:
        # The contract catalog is local. Never retrieve a remote reference.
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema, registry=Registry(), format_checker=FormatChecker())
        if value is not None:
            for err in validator.iter_errors(value):
                yield issue(
                    rule,
                    action,
                    {str(err.validator): err.validator_value},
                    {"path": list(err.absolute_path), "value": err.instance},
                    source,
                    err.message,
                )
    except (SchemaError, Unresolvable, RecursionError, re.error, TypeError, ValueError) as exc:
        yield issue(
            "schema.unusable",
            action,
            "resolvable local JSON Schema",
            str(exc),
            source,
            "Repair the schema or supply its local definitions.",
            "unknown",
        )


def validate_capability(action, cap):
    schema = cap.parameters_schema
    if schema.get("type") != "object" or not isinstance(schema.get("properties"), dict):
        yield issue(
            "capability.signature",
            action.action_id,
            "object schema with declared parameters",
            schema,
            cap.source_ref,
            "Refresh the command signature from the catalog.",
            "unknown",
        )
        return
    invalid = list(validate_schema(schema, action.parameters, action.action_id, cap.source_ref, "parameter.constraint"))
    yield from invalid
    if invalid:
        return

    # The first wave can validate injected fixtures before A05 is installed.
    # When integrated, the catalog owner additionally enforces SDK numeric
    # representation and command-specific constraints on its published signatures.
    try:
        from nightshift.capabilities import lookup, validate_parameters
    except ModuleNotFoundError as exc:
        if exc.name != "nightshift.capabilities":
            raise
    else:
        try:
            registered = lookup(cap.device_set, cap.device_type, cap.operation)
            if registered.parameters_schema == schema:
                validate_parameters(cap.device_set, cap.device_type, cap.operation, action.parameters)
        except KeyError:
            pass  # Independently supplied fixture signature.
        except (JsonSchemaError, ValueError) as exc:
            yield issue(
                "parameter.catalog",
                action.action_id,
                "A05 catalog constraints",
                str(exc),
                cap.source_ref,
                "Repair the scope or arguments reported by the catalog.",
            )
            return

    # SiLA commands require every declared argument, even when the connector has a default.
    # SDK 0.23 only exposes its offline binding/encoding operation on Action.
    from unitelabs.sdk.core.action.action import Action as SdkAction, Parameter
    from unitelabs.sdk.core.error import ParameterError

    properties = schema["properties"]
    missing = [k for k in properties if action.parameters.get(k) is None]
    extra = sorted(action.parameters.keys() - properties.keys())
    if missing or extra:
        yield issue(
            "parameter.signature",
            action.action_id,
            list(properties),
            {"missing": missing, "extra": extra},
            cap.source_ref,
            "Supply the exact arguments declared by the command.",
        )
        return
    # A JSON number alone cannot distinguish SDK Integer from Real. Use native
    # types only when supplied by discovery. Ordinary schemas still enforce bounds.
    if all(isinstance(p, dict) and isinstance(p.get("x-sila-data-type"), dict) for p in properties.values()):
        parameters = {k: Parameter(k, {"dataType": p["x-sila-data-type"]}) for k, p in properties.items()}
        try:
            SdkAction(client=None, name=cap.operation, parameters=parameters)._parse_parameters(action.parameters)
        except (ParameterError, TypeError, ValueError, AttributeError, KeyError) as exc:
            yield issue(
                "parameter.sdk",
                action.action_id,
                "SDK 0.23 command binding",
                str(exc),
                cap.source_ref,
                "Correct the argument using its native SiLA type.",
            )
