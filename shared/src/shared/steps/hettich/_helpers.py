"""SDK calls for the SBS 300 Robotic event connector (DEVICES.md)."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from math import isfinite

from unitelabs.sdk import Client, get_logger
from unitelabs.sdk.core.error import ExecutionError

from shared.devices import DEVICE_SETS, check_device, current_device_set, platform_devices
from shared.utils.evidence import observe_operation


@asynccontextmanager
async def _connect(device: str, action: str):
    service_id = check_device(device)
    expected = f"SBS 300 Robotic - {DEVICE_SETS[current_device_set()]}"
    if not any(name == expected and service_id in ids for name, ids in platform_devices()):
        message = f"Expected {expected} for {action}"
        raise ValueError(message)
    logger = get_logger()
    logger.info("Starting %s on %s", action, device)
    async with Client() as client:
        service = await client.get_service(service_id)
        with observe_operation(device, action):
            yield service
    logger.info("Completed %s on %s", action, device)


async def expose(device: str, position: int) -> None:
    async with _connect(device, "expose rotor position") as centrifuge:
        await centrifuge.rotor_movement_controller.move_to(position=position, fast=True)
        await centrifuge.door_controller.open()


async def close(device: str) -> None:
    async with _connect(device, "close rotor door") as centrifuge:
        await centrifuge.door_controller.close()


async def acknowledge(device: str) -> None:
    async with _connect(device, "acknowledge rotor cycle limit") as centrifuge:
        get_logger().warning("Acknowledging rotor maintenance counter on %s", device)
        await centrifuge.error_controller.acknowledge_max_cycles()


async def run(
    device: str,
    rcf_mode: bool,
    target_rcf: int,
    target_speed: int,
    runtime_s: int,
    ramp: int,
    brake: int,
    brake_cutoff_speed: int,
    time_at_speed: bool,
) -> dict:
    async with _connect(device, "configure and spin to standstill") as centrifuge:
        rotor = centrifuge.centrifuge_controller
        config = await rotor.get_config()
        # SDK 0.23 preserves SiLA identifiers inside a structure and uses
        # lower-case response names when an action returns multiple fields.
        radii = [config[key] for key in ("Radius", "radius") if key in config] if isinstance(config, dict) else []
        radius = radii[0] if len(radii) == 1 else None
        if type(radius) not in (int, float) or radius != 104:
            message = "Expected SBS 300 R configuration with a 104 mm Radius"
            raise ValueError(message)
        settings = dict(
            rcf_mode=rcf_mode,
            target_rcf=target_rcf,
            target_speed=target_speed,
            radius=int(radius),
            runtime=runtime_s,
            ramp=ramp,
            brake=brake,
            brake_cutoff_speed=brake_cutoff_speed,
            time_at_speed=time_at_speed,
        )
        await rotor.update(**settings)
        started = datetime.now(UTC).isoformat()
        try:
            await rotor.start()
        except ExecutionError as error:
            # Preserve the SDK exception and identify the specific command that raised it.
            # Configuration, connection and teardown errors never acquire this receipt.
            error.hettich_start_receipt = {
                "started_at": started,
                "ended_at": datetime.now(UTC).isoformat(),
                "settings": settings,
            }
            raise
        return {"started_at": started, "ended_at": datetime.now(UTC).isoformat(), "settings": settings}


def _subscription_header(value: object) -> bool:
    # The live connector opens its temperature subscription with this execution receipt.
    return (
        isinstance(value, dict)
        and set(value) == {"id", "created", "action", "source"}
        and type(value["created"]) is int
        and all(isinstance(value[key], str) and value[key] for key in ("id", "action", "source"))
    )


async def prewarm(device: str, target_celsius: float, minimum_celsius: float, timeout_s: float) -> dict:
    async with _connect(device, "prewarm and observe temperature") as centrifuge:
        temperature = centrifuge.temperature_controller
        started = datetime.now(UTC).isoformat()
        # Bound setup and first value as well as subsequent samples.
        async with asyncio.timeout(timeout_s):
            await temperature.update(target=target_celsius)
            stream = await temperature.subscribe_current()
            samples = []
            first_frame = True
            async with stream as subscription:
                async for value in subscription:
                    if first_frame and _subscription_header(value):
                        first_frame = False
                        continue
                    first_frame = False
                    if type(value) not in (float, int) or not isfinite(value):
                        message = "Invalid reported temperature"
                        raise ValueError(message)
                    at = datetime.now(UTC).isoformat()
                    samples.append({"at": at, "celsius": value})
                    if value >= minimum_celsius:
                        return {"started_at": started, "reached_at": at, "temperatures": samples}
        message = "Temperature stream ended before the required minimum"
        raise RuntimeError(message)
