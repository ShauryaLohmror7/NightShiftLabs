"""SDK calls for the STX110-HCBT event connector (DEVICES.md)."""

from contextlib import asynccontextmanager

from unitelabs.sdk import Client, get_logger

from shared.devices import DEVICE_SETS, check_device, current_device_set, platform_devices
from shared.utils.evidence import observe_operation
from shared.utils.stx_sim import sync_for


@asynccontextmanager
async def _connect(device: str, action: str):
    service_id = check_device(device)
    expected = f"STX110-HCBT - {DEVICE_SETS[current_device_set()]}"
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
    async with _connect(device, "initialize incubator") as incubator:
        await incubator.initialization_controller.initialize()


async def set_co2(device: str, target_percent: float) -> None:
    async with _connect(device, "set CO2") as incubator:
        await incubator.carbon_dioxide_controller.update(target=target_percent)


async def load(device: str, cassette: int, level: int) -> None:
    async with _connect(device, "load incubator slot") as incubator:
        await sync_for(incubator, "load", (cassette, level), get_logger())
        await incubator.plate_storage_controller.load(cassette=cassette, level=level)


async def unload(device: str, cassette: int, level: int) -> None:
    async with _connect(device, "unload incubator slot") as incubator:
        await sync_for(incubator, "unload", (cassette, level), get_logger())
        await incubator.plate_storage_controller.unload(cassette=cassette, level=level)
