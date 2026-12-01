from shared.steps.hettich import acknowledge_max_cycles, close_door, open_position, spin_plates
from shared.utils.operator_input import operator_confirm
from unitelabs.sdk import get_logger, phase
from unitelabs.sdk.core.error import ExecutionError


def _cycle_limit_refusal(error: ExecutionError) -> bool:
    # SDK 0.23 decodes nested and SSE errors into identifier. A bare SiLA error retains its fields in data.
    identifier = error.identifier or (error.data or {}).get("errorIdentifier")
    return isinstance(identifier, str) and (
        identifier == "MaxCyclesPassedError" or identifier.endswith("/DefinedExecutionError/MaxCyclesPassedError")
    )


@phase(name="03: Load balanced rotor, spin and unload")
async def phase_spin(hettich: str, barcode: str) -> dict:
    occupants = ((1, f"sample plate {barcode}"), (2, "accepted counterweight"))
    for position, plate in occupants:
        await open_position(hettich, position)
        await operator_confirm(
            f"Move the {plate} from the balance to position {position} of {hettich}. "
            "Confirm when the plate is seated and your hands are clear."
        )
        await close_door(hettich)

    settings = dict(
        position_1=f"sample:{barcode}",
        position_2="counterweight",
        balanced=True,
        rcf_mode=True,
        target_rcf=1000,
        target_speed=2930,
        runtime_s=120,
        ramp=9,
        brake=9,
        brake_cutoff_speed=50,
        time_at_speed=True,
    )
    acknowledged = False
    try:
        completed = await spin_plates(hettich, **settings)
    except ExecutionError as error:
        if not _cycle_limit_refusal(error):
            raise
        get_logger().warning("Hettich refused to start at its rotor cycle limit. Acknowledging once before restart.")
        await acknowledge_max_cycles(hettich)
        acknowledged = True
        completed = await spin_plates(hettich, **settings)

    for position, plate in occupants:
        await open_position(hettich, position)
        await operator_confirm(
            f"Remove the {plate} from position {position} of {hettich} and keep it on the operator bench. "
            "Confirm when the position is empty and your hands are clear."
        )
        await close_door(hettich)

    sent = completed["settings"]
    return {
        "rcf": sent["target_rcf"],
        "runtime_s": sent["runtime"],
        "ramp": sent["ramp"],
        "brake": sent["brake"],
        "time_at_speed": sent["time_at_speed"],
        "brake_cutoff_speed": sent["brake_cutoff_speed"],
        "max_cycles_acknowledged": acknowledged,
    }
