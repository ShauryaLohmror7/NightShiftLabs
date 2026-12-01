"""SDK calls for the BioShake 3000-T elm event connector (DEVICES.md)."""

import asyncio
from dataclasses import replace
from inspect import isawaitable
from pathlib import Path
from types import SimpleNamespace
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


SHAKE_TIMEOUT_S = 120


async def shake_with_admission(device: str, directory: str, speed_rpm: int, duration_s: int, acceleration_s: int) -> dict:
    # _connect performs the shared device-set check and emits the same instrument operation events.
    async with asyncio.timeout(SHAKE_TIMEOUT_S), _connect(device, "timed shake") as shaker:
        control = shaker.shaker_controller.start_for_time
        if isawaitable(control):
            control = await control

        def observe_frame(frame):
            if frame[0] == "subscription_created":
                (Path(directory) / "admitted").touch()
            return frame

        async def subscribe(**kwargs):
            stream = await control.client.create_subscription(**kwargs)
            return stream.pipe(observe_frame)

        # Only the run-local copy observes the stream. SDK Control still encodes the command,
        # handles connector errors/unknown outcomes and awaits its real completion response.
        start_for_time = replace(control, client=SimpleNamespace(create_subscription=subscribe))
        started = datetime.now(UTC).isoformat()
        try:
            await start_for_time(speed=speed_rpm, acceleration=acceleration_s, duration=duration_s)
            return {"started_at": started, "ended_at": datetime.now(UTC).isoformat(), "speed_rpm": speed_rpm}
        finally:
            (Path(directory) / "closed").touch()
