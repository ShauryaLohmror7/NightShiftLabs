"""Offline capability fixtures for the event connectors described in DEVICES.md."""

from nightshift.contracts import DeviceCapability


# Keys are the resource names used by the planner. Values match organizer display names.
DEVICES = {
    "reader": ("Infinite 200 Pro", "tecan-infinite-200-pro-plate-reader"),
    "bioshake": ("BioShake 3000-T elm", "qinstruments-bioshake-3000-t-elm-shaker"),
    "hettich": ("SBS 300 Robotic", "hettich-sbs-300-centrifuge"),
    "stx": ("STX110-HCBT", "liconic-stx110-incubator"),
    "vspin": ("Microplate Centrifuge", "agilent-vspin-with-access2-loader-centrifuge"),
    "robot": ("PF400 750 mm, extended reach, on rail", "preciseflex-400-on-a-linear-rail-robot-arm"),
}


def quantity(kind, unit=None, **constraints):
    schema = {"type": kind, **constraints}
    if unit:
        schema["unit"] = unit
    return schema


def parameters(**properties):
    schema = {"type": "object", "properties": properties, "additionalProperties": False}
    if properties:
        schema["required"] = list(properties)
    return schema


def build(device_set):
    records = []

    def add(device, operation, schema=None, errors=(), source=None):
        inputs = parameters() if schema is None else dict(schema)
        if inputs.get("required"):
            inputs["x-sdk-errors"] = ["ParameterError"]
        if device == "vspin":
            # The organizer lists this fault for the connector as a whole.
            inputs["x-device-errors"] = ["BucketPositionNotCalibratedError"]
        records.append(
            DeviceCapability(
                device_set=device_set,
                device_type=device,
                operation=operation,
                parameters_schema=inputs,
                declared_errors=errors,
                source_ref=source or f"DEVICES.md#{DEVICES[device][1]}",
            )
        )

    for action in ("extend", "retract"):
        add("reader", f"carrier_controller.{action}")
    add(
        "reader",
        "measurement_controller.read_absorbance",
        parameters(
            wavelength=quantity("integer", "nm", const=492),
            reference_wavelength=quantity("integer", "nm", const=0),
            bandwidth=quantity("integer", "nm", const=10),
            flashes=quantity("integer", const=10),
            settle_time=quantity("integer", "ms", const=0),
            plate_layout={"type": "string", "const": "96"},
            wells={
                "type": "array",
                "minItems": 1,
                "uniqueItems": True,
                "items": {"enum": [f"{row}{column}" for row in "ABCDEFGH" for column in range(1, 13)]},
            },
        ),
        ("NoAbsorbanceFilterInstalledError",),
    )

    for action in (
        "clamp_controller.secure",
        "clamp_controller.release",
        "shaker_controller.stop",
        "shaker_controller.home",
        "shaker_controller.emergency_stop",
        "configuration_service.leave_eco_mode",
    ):
        add("bioshake", action)
    shake = {
        "speed": quantity("integer", "rpm", minimum=100, maximum=2500),
        "acceleration": quantity("integer", "s", minimum=1, maximum=10),
    }
    start_errors = ("LabwareNotSecured", "DeviceStateException", "EcoModeActive")
    add("bioshake", "shaker_controller.start", parameters(**shake), start_errors)
    add(
        "bioshake",
        "shaker_controller.start_for_time",
        parameters(
            **shake,
            duration=quantity("integer", "s", minimum=1, maximum=999999),
        ),
        start_errors,
    )

    position = quantity("integer", minimum=1, maximum=2)
    for action in (
        "door_controller.open",
        "door_controller.close",
        "centrifuge_controller.stop",
        "centrifuge_controller.get_config",
        "error_controller.acknowledge_max_cycles",
        "temperature_controller.subscribe_current",
    ):
        add("hettich", action)
    add("hettich", "rotor_movement_controller.move_to", parameters(position=position, fast={"type": "boolean"}))
    spin = parameters(
        rcf_mode={"type": "boolean"},
        target_rcf=quantity("integer", "xg", minimum=0, maximum=4615),
        target_speed=quantity("integer", "rpm", minimum=50, maximum=6300),
        radius=quantity("integer", "mm", const=104, description="Read the radius from get_config()."),
        runtime=quantity("integer", "s", minimum=0, maximum=59999, description="Zero selects continuous operation."),
        ramp=quantity("integer", minimum=1, maximum=9),
        brake=quantity("integer", minimum=0, maximum=9),
        brake_cutoff_speed=quantity("integer", "rpm", minimum=50, maximum=6300),
        time_at_speed={"type": "boolean"},
    )
    spin["description"] = "brake_cutoff_speed must be at most target_speed (checked by validate_parameters)."
    add("hettich", "centrifuge_controller.update", spin)
    add(
        "hettich",
        "centrifuge_controller.start",
        errors=(
            "DoorOpenError",
            "RunInProgressError",
            "NoRotorError",
            "MaxCyclesPassedError",
        ),
    )
    add(
        "hettich",
        "temperature_controller.update",
        parameters(
            target=quantity("number", "degC", maximum=40, multipleOf=0.5),
        ),
    )

    slot = parameters(
        cassette=quantity("integer", minimum=1, maximum=5), level=quantity("integer", minimum=1, maximum=22)
    )
    for action in (
        "initialization_controller.initialize",
        "initialization_controller.reset",
        "initialization_controller.soft_reset",
        "plate_storage_controller.get_transfer_occupied",
        "plate_storage_controller.get_handler_occupied",
    ):
        add("stx", action)
    add("stx", "plate_storage_controller.check_plate_present", slot)
    add("stx", "plate_storage_controller.load", slot, ("StateError",))
    add("stx", "plate_storage_controller.unload", slot, ("BarcodeError", "StateError"))
    for action, schema in (("pick_from_transfer", parameters()), ("place", slot)):
        add("stx", f"plate_storage_controller.{action}", schema, source="shared/src/shared/utils/stx_sim.py")
    add("stx", "carbon_dioxide_controller.update", parameters(target=quantity("number", "%", minimum=0, maximum=100)))

    add("vspin", "device_service.initialize", parameters(skip_autoloader={"type": "boolean", "const": False}))
    bucket = parameters(bucket_number=position)
    init_error = ("NotInitializedError",)
    add(
        "vspin",
        "autoloader_controller.load",
        bucket,
        (*init_error, "NoPlateOnStageError"),
    )
    add(
        "vspin",
        "autoloader_controller.unload",
        bucket,
        (*init_error, "NoPlateInCentrifugeError"),
    )
    add("vspin", "centrifuge_controller.open", bucket, init_error)
    for action in ("home", "stop"):
        add("vspin", f"centrifuge_controller.{action}", errors=init_error)
    fraction = quantity("number", exclusiveMinimum=0, maximum=1, description="Zero causes simulator division by zero.")
    add(
        "vspin",
        "centrifuge_controller.start",
        parameters(
            speed=quantity("integer", "rpm", minimum=1, maximum=1875),
            duration=quantity("integer", "s", minimum=0),
            acceleration=fraction,
            deceleration=fraction,
        ),
        (*init_error, "NotInHomeError"),
    )

    movement_errors = ("MotionFaultError",)
    add("robot", "movement_controller.home")
    mm = quantity("number", "mm")
    degrees = quantity("number", "deg")
    shoulder = quantity("number", "deg", minimum=-93, maximum=93)
    rail = quantity("number", "mm", minimum=-500, maximum=500)
    profile = quantity("integer", minimum=-5, maximum=20)
    configuration = {"type": "string", "enum": ["Unchanged", "Righty", "Lefty"]}
    add(
        "robot",
        "movement_controller.move_to_with_rail",
        parameters(
            x=mm,
            y=mm,
            z=mm,
            w=degrees,
            rail=rail,
            configuration=configuration,
            profile=profile,
        ),
        movement_errors,
    )
    add(
        "robot",
        "joint_movement_controller.move_to_with_rail",
        parameters(
            column=mm,
            shoulder=shoulder,
            elbow=degrees,
            wrist=degrees,
            rail=rail,
            profile=profile,
        ),
        movement_errors,
    )
    width = quantity("number", "mm", minimum=73, maximum=133)
    speed = quantity("number", "%", minimum=1, maximum=100, **{"x-python-type": "float"})
    force = quantity("number", "N", minimum=0, maximum=15, **{"x-python-type": "float"})
    add("robot", "gripper_controller.grab", parameters(width=width, speed=speed, force=force))
    add("robot", "gripper_controller.release", parameters(width=width, speed=speed))

    # The official joint transport example sends the capitalized axes of each
    # teach point and uses an ordered list for each entry/exit path.
    joints = parameters(Column=mm, Shoulder=shoulder, Elbow=degrees, Wrist=degrees, Gripper=width, Rail=rail)
    path = {"type": "array", "items": joints}
    transport = {
        "approach_path": path,
        "approach_path_profile": profile,
        "approach": joints,
        "approach_profile": profile,
        "target": joints,
        "target_profile": profile,
        "retract": joints,
        "retract_profile": profile,
        "retract_path": path,
        "retract_path_profile": profile,
        "width": width,
        "grip_speed": speed,
    }
    guide = "https://docs.unitelabs.io/liquid-handling-and-robots/brooks-preciseflex-400/move-a-plate/"
    add(
        "robot",
        "transport_controller.pick_up_joints_with_rail",
        parameters(**transport, force=force),
        movement_errors,
        source=guide,
    )
    add(
        "robot",
        "transport_controller.put_down_joints_with_rail",
        parameters(**transport),
        movement_errors,
        source=guide,
    )

    # DEVICES.md names these three actions without full keyword signatures.
    # "not": {} rejects every instance even in an ordinary JSON Schema validator.
    incomplete = {
        "not": {},
        "description": "Complete parameter signature requires confirmation from the assigned connector.",
    }
    add("robot", "movement_controller.check_reachable", incomplete)
    for verb in ("pick_up", "put_down"):
        add("robot", f"transport_controller.{verb}_cartesian_with_rail", incomplete, movement_errors)
    return tuple(records)
