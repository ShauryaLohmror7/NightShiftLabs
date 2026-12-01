"""Read-only, offline event catalog and an explicit controller metadata reader."""

import json
import os
from functools import lru_cache

from jsonschema import Draft202012Validator, validators
from shared.devices import DEVICE_SETS, current_device_set

from nightshift.contracts import DeviceCapability

from ._fixtures import build

# JSON Schema accepts 5.0 as an integer. The SDK's SiLA Integer encoder
# requires a Python int, so reject floats (and booleans) before compilation.
_ArgumentsValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", lambda _, value: type(value) is int),
)


def _check_scope(device_set: str) -> None:
    if device_set not in DEVICE_SETS:
        msg = f"Unknown device set {device_set!r}"
        raise ValueError(msg)
    # Without a controller assignment the caller supplies the synthetic fixture
    # scope. If an assignment exists it wins, including in a deployed bundle.
    try:
        from shared._event import DEVICE_SET as assignment
    except ImportError:
        assignment = os.environ.get("DEVICE_SET")
    if assignment is not None and current_device_set() != device_set:
        msg = "Requested catalog is outside the configured device set"
        raise ValueError(msg)


@lru_cache(maxsize=len(DEVICE_SETS))
def _index(device_set: str) -> dict[tuple[str, str], DeviceCapability]:
    return {(entry.device_type, entry.operation): entry for entry in build(device_set)}


def catalog(device_set: str) -> tuple[DeviceCapability, ...]:
    """Documented event commands for one set. This function performs no device I/O."""
    _check_scope(device_set)
    # Pydantic's frozen=True does not freeze nested JSON objects.
    return tuple(entry.model_copy(deep=True) for entry in _index(device_set).values())


def lookup(device_set: str, device_type: str, operation: str) -> DeviceCapability:
    """Resolve an exact qualified command for one device; unknown commands raise KeyError."""
    _check_scope(device_set)
    return _index(device_set)[device_type, operation].model_copy(deep=True)


def validate_parameters(device_set: str, device_type: str, operation: str, arguments: dict) -> None:
    """Check the planner's JSON arguments, including constraints across fields.

    Raises KeyError for unknown commands, jsonschema.ValidationError for parameter
    schema violations and ValueError for cross-field or SDK representation errors.
    Device state and protocol-dependent interlocks are the Guardian's responsibility.
    """
    schema = lookup(device_set, device_type, operation).parameters_schema
    json.dumps(arguments, allow_nan=False)  # Reject non-finite numbers before JSON Schema comparisons.
    _ArgumentsValidator(schema).validate(arguments)
    if (device_type, operation) == ("hettich", "centrifuge_controller.update") and (
        arguments["brake_cutoff_speed"] > arguments["target_speed"]
    ):
        msg = "brake_cutoff_speed exceeds target_speed"
        raise ValueError(msg)
    for field, definition in schema["properties"].items():
        if definition.get("x-python-type") == "float" and type(arguments[field]) is not float:
            msg = f"{field} requires a decimal value for the SDK"
            raise ValueError(msg)
