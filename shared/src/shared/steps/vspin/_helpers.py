"""SDK calls for the Microplate Centrifuge event connector (DEVICES.md)."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime

from unitelabs.sdk import Client, get_logger

from shared.devices import DEVICE_SETS, check_device, current_device_set, platform_devices
from shared.utils.evidence import observe_operation


@asynccontextmanager
async def _connect(device: str, action: str):
    service_id = check_device(device)
    expected = f"Microplate Centrifuge - {DEVICE_SETS[current_device_set()]}"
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


async def initialize(device: str) -> None:
    async with _connect(device, "initialize centrifuge and Access2") as centrifuge:
        await centrifuge.device_service.initialize(skip_autoloader=False)


async def load(device: str, bucket_number: int) -> None:
    async with _connect(device, "load bucket from Access2 stage") as centrifuge:
        await centrifuge.autoloader_controller.load(bucket_number=bucket_number)


async def unload(device: str, bucket_number: int) -> None:
    async with _connect(device, "unload bucket onto Access2 stage") as centrifuge:
        await centrifuge.autoloader_controller.unload(bucket_number=bucket_number)


async def home(device: str) -> None:
    async with _connect(device, "home rotor") as centrifuge:
        await centrifuge.centrifuge_controller.home()


async def run(device: str, speed_rpm: int, duration_s: int, acceleration: float, deceleration: float) -> dict:
    async with _connect(device, "spin balanced buckets") as centrifuge:
        started = datetime.now(UTC).isoformat()
        await centrifuge.centrifuge_controller.start(
            speed=speed_rpm,
            duration=duration_s,
            acceleration=acceleration,
            deceleration=deceleration,
        )
        return {
            "started_at": started,
            "ended_at": datetime.now(UTC).isoformat(),
            "speed_rpm": speed_rpm,
            "duration_s": duration_s,
        }
