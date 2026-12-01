import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

from nightshift.capabilities import catalog, lookup, validate_parameters
from nightshift.contracts import DeviceCapability


# Independent inventory of commands in the event device reference and STX sample.
COMMANDS = {
    "reader": {
        "carrier_controller": "extend retract",
        "measurement_controller": "read_absorbance",
    },
    "bioshake": {
        "clamp_controller": "secure release",
        "shaker_controller": "start start_for_time home stop emergency_stop",
        "configuration_service": "leave_eco_mode",
    },
    "hettich": {
        "door_controller": "open close",
        "rotor_movement_controller": "move_to",
        "centrifuge_controller": "start update stop get_config",
        "temperature_controller": "update subscribe_current",
        "error_controller": "acknowledge_max_cycles",
    },
    "stx": {
        "initialization_controller": "initialize reset soft_reset",
        "carbon_dioxide_controller": "update",
        "plate_storage_controller": "load unload check_plate_present get_transfer_occupied get_handler_occupied "
        "pick_from_transfer place",
    },
    "vspin": {
        "device_service": "initialize",
        "autoloader_controller": "load unload",
        "centrifuge_controller": "start open home stop",
    },
    "robot": {
        "movement_controller": "home move_to_with_rail check_reachable",
        "joint_movement_controller": "move_to_with_rail",
        "gripper_controller": "grab release",
        "transport_controller": "pick_up_cartesian_with_rail put_down_cartesian_with_rail "
        "pick_up_joints_with_rail put_down_joints_with_rail",
    },
}

SCOPE = "sim-7"  # Synthetic fixture value.
SHAKE = {"speed": 500, "acceleration": 5, "duration": 60}
READ = {
    "wavelength": 492,
    "reference_wavelength": 0,
    "bandwidth": 10,
    "flashes": 10,
    "settle_time": 0,
    "plate_layout": "96",
    "wells": ["A1", "H12"],
}
SPIN = {
    "rcf_mode": True,
    "target_rcf": 300,
    "target_speed": 1600,
    "radius": 104,
    "runtime": 60,
    "ramp": 9,
    "brake": 9,
    "brake_cutoff_speed": 50,
    "time_at_speed": True,
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.delenv("DEVICE_SET", raising=False)


def test_inventory_contract_and_wire_roundtrip():
    entries = catalog(SCOPE)
    expected = {
        (device, f"{feature}.{command}")
        for device, features in COMMANDS.items()
        for feature, names in features.items()
        for command in names.split()
    }
    assert {(c.device_type, c.operation) for c in entries} == expected
    assert len(entries) == len(expected)
    for entry in entries:
        assert entry.device_set == SCOPE
        assert DeviceCapability.model_validate_json(entry.model_dump_json()) == entry
        Draft202012Validator.check_schema(entry.parameters_schema)
        schema = entry.parameters_schema
        if "not" not in schema:
            assert schema["additionalProperties"] is False
            assert set(schema.get("required", [])) == set(schema["properties"])
    fixture = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures/DeviceCapability.json"
    reference = json.loads(fixture.read_text())
    actual = lookup(reference["device_set"], reference["device_type"], reference["operation"])
    assert actual.model_dump(mode="json") == reference


def test_cache_isolation_and_scope_on_every_lookup(monkeypatch):
    entry = lookup(SCOPE, "bioshake", "shaker_controller.start_for_time")
    entry.parameters_schema["properties"]["speed"]["maximum"] = 9000
    assert (
        next(c for c in catalog(SCOPE) if c.operation == entry.operation).parameters_schema["properties"]["speed"][
            "maximum"
        ]
        == 2500
    )
    monkeypatch.setenv("DEVICE_SET", "sim-10")
    with pytest.raises(ValueError):
        catalog(SCOPE)
    with pytest.raises(ValueError):
        lookup(SCOPE, entry.device_type, entry.operation)
    assert all(c.device_set == "sim-10" for c in catalog("sim-10"))
    for name in ("sim-0", "sim-11", "", "*", "Sim 10"):
        with pytest.raises(ValueError):
            catalog(name)


@pytest.mark.parametrize(
    ("device", "operation"),
    [
        ("stx", "temperature_controller.update"),
        ("vspin", "door_controller.open"),
        ("reader", "carrier_controller.Retract"),
        ("bioshake", "start_for_time"),
        ("robot", "create_teach_point"),
        ("foreign-service-id", "carrier_controller.extend"),
    ],
)
def test_unknown_commands_fail_closed(device, operation):
    with pytest.raises(KeyError):
        lookup(SCOPE, device, operation)


@pytest.mark.parametrize(
    ("device", "operation", "arguments"),
    [
        ("bioshake", "shaker_controller.start_for_time", dict(SHAKE, speed=100, acceleration=1, duration=1)),
        ("bioshake", "shaker_controller.start_for_time", dict(SHAKE, speed=2500, acceleration=10, duration=999999)),
        ("reader", "measurement_controller.read_absorbance", READ),
        ("reader", "carrier_controller.extend", {}),
        ("hettich", "centrifuge_controller.update", dict(SPIN, brake_cutoff_speed=1600, runtime=0)),
        ("hettich", "temperature_controller.update", {"target": 36.5}),
        ("stx", "plate_storage_controller.unload", {"cassette": 5, "level": 22}),
        (
            "vspin",
            "centrifuge_controller.start",
            {"speed": 1875, "duration": 60, "acceleration": 0.5, "deceleration": 1},
        ),
        ("robot", "gripper_controller.grab", {"width": 124.0, "speed": 100.0, "force": 15.0}),
    ],
)
def test_supported_arguments(device, operation, arguments):
    validate_parameters(SCOPE, device, operation, arguments)


@pytest.mark.parametrize(
    ("device", "operation", "arguments"),
    [
        ("bioshake", "shaker_controller.start_for_time", dict(SHAKE, duration=0)),
        ("bioshake", "shaker_controller.start_for_time", dict(SHAKE, speed=2501)),
        ("bioshake", "shaker_controller.start_for_time", dict(SHAKE, speed=500.0)),
        ("bioshake", "shaker_controller.start_for_time", {"speed": 500, "duration": 60}),
        ("bioshake", "shaker_controller.start", {"speed": 500, "acceleration": 11}),
        ("reader", "carrier_controller.retract", {"device": "another-device"}),
        ("reader", "measurement_controller.read_absorbance", dict(READ, wells=["A1", "A1"])),
        ("reader", "measurement_controller.read_absorbance", dict(READ, wells=["I1"])),
        ("reader", "measurement_controller.read_absorbance", dict(READ, wavelength=600)),
        ("hettich", "centrifuge_controller.update", dict(SPIN, brake_cutoff_speed=1601)),
        ("hettich", "centrifuge_controller.update", dict(SPIN, target_speed=True)),
        ("hettich", "temperature_controller.update", {"target": 37.25}),
        ("hettich", "temperature_controller.update", {"target": float("nan")}),
        ("stx", "plate_storage_controller.load", {"cassette": 6, "level": 1}),
        ("vspin", "device_service.initialize", {"skip_autoloader": True}),
        ("vspin", "autoloader_controller.unload", {"bucket_number": 0}),
        ("vspin", "centrifuge_controller.start", {"speed": 1, "duration": 30, "acceleration": 0, "deceleration": 1}),
        ("robot", "gripper_controller.grab", {"width": 124, "speed": 50, "force": 10.0}),
        ("robot", "gripper_controller.release", {"width": 134, "speed": 50.0}),
    ],
)
def test_rejected_arguments(device, operation, arguments):
    with pytest.raises((ValidationError, ValueError)):
        validate_parameters(SCOPE, device, operation, arguments)


def test_error_identifiers_and_units():
    start = lookup(SCOPE, "hettich", "centrifuge_controller.start")
    assert set(start.declared_errors) == {"DoorOpenError", "NoRotorError", "RunInProgressError", "MaxCyclesPassedError"}
    expected = {
        ("stx", "plate_storage_controller.unload"): {"BarcodeError", "StateError"},
        ("bioshake", "shaker_controller.start_for_time"): {
            "LabwareNotSecured",
            "EcoModeActive",
            "DeviceStateException",
        },
        ("reader", "measurement_controller.read_absorbance"): {"NoAbsorbanceFilterInstalledError"},
        ("robot", "joint_movement_controller.move_to_with_rail"): {"MotionFaultError"},
        ("vspin", "centrifuge_controller.start"): {"NotInitializedError", "NotInHomeError"},
    }
    for (device, operation), errors in expected.items():
        assert set(lookup(SCOPE, device, operation).declared_errors) == errors
    assert (
        lookup(SCOPE, "reader", "measurement_controller.read_absorbance").parameters_schema["properties"][
            "settle_time"
        ]["unit"]
        == "ms"
    )
    assert (
        lookup(SCOPE, "hettich", "centrifuge_controller.update").parameters_schema["properties"]["target_rcf"]["unit"]
        == "xg"
    )


@pytest.mark.parametrize(
    "operation",
    [
        "movement_controller.check_reachable",
        "transport_controller.pick_up_cartesian_with_rail",
        "transport_controller.put_down_cartesian_with_rail",
    ],
)
def test_incomplete_signatures_reject_even_empty_arguments(operation):
    for arguments in ({}, {"pose": {}}):
        with pytest.raises(ValidationError):
            validate_parameters(SCOPE, "robot", operation, arguments)


def test_joint_transport_structure_and_nested_bounds():
    pose = dict(Column=150.0, Shoulder=0.0, Elbow=180.0, Wrist=0.0, Rail=-500.0, Gripper=124.0)
    args = dict(
        approach_path=[pose],
        approach=pose,
        target=pose,
        retract=pose,
        retract_path=[pose],
        approach_path_profile=-4,
        approach_profile=0,
        target_profile=0,
        retract_profile=0,
        retract_path_profile=-4,
        width=124.0,
        grip_speed=50.0,
    )
    validate_parameters(SCOPE, "robot", "transport_controller.pick_up_joints_with_rail", dict(args, force=10.0))
    validate_parameters(SCOPE, "robot", "transport_controller.put_down_joints_with_rail", args)
    with pytest.raises(ValidationError):
        validate_parameters(
            SCOPE,
            "robot",
            "transport_controller.put_down_joints_with_rail",
            dict(args, approach_path=[dict(pose, Rail=-501)]),
        )
    with pytest.raises(ValidationError):
        validate_parameters(SCOPE, "robot", "transport_controller.pick_up_joints_with_rail", args)


def test_errors_preserve_scope():
    entry = lookup(SCOPE, "vspin", "autoloader_controller.load")
    assert set(entry.declared_errors) == {"NotInitializedError", "NoPlateOnStageError"}
    assert entry.parameters_schema["x-device-errors"] == ["BucketPositionNotCalibratedError"]
    assert entry.parameters_schema["x-sdk-errors"] == ["ParameterError"]
