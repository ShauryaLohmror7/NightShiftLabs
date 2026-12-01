"""SDK calls for the BioShake 3000-T elm event connector (DEVICES.md)."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime

from unitelabs.sdk import Client, get_logger

from shared.devices import DEVICE_SETS, check_device, current_device_set, platform_devices
from shared.utils.evidence import observe_operation, observed_resources


@asynccontextmanager
async def _connect(device: str, action: str):
    service_id = check_device(device)
    expected = f"BioShake 3000-T elm - {DEVICE_SETS[current_device_set()]}"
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


async def secure(device: str) -> None:
    async with _connect(device, "secure clamp") as shaker:
        await shaker.clamp_controller.secure()
        observed_resources(device, **{"bioshake.clamp": "secured"})


async def shake(device: str, speed_rpm: int, duration_s: int, acceleration_s: int) -> dict:

    async with _connect(device, "timed shake") as shaker:
        started = datetime.now(UTC).isoformat()
        await shaker.shaker_controller.start_for_time(speed=speed_rpm, acceleration=acceleration_s, duration=duration_s)
        return {"started_at": started, "ended_at": datetime.now(UTC).isoformat(), "speed_rpm": speed_rpm}


async def release(device: str) -> None:
    async with _connect(device, "release clamp") as shaker:
        await shaker.clamp_controller.release()
        observed_resources(device, **{"bioshake.clamp": "released"})
