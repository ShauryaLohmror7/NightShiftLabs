"""SDK calls for the Infinite 200 Pro event connector (DEVICES.md)."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from math import isfinite

from unitelabs.sdk import Client, get_logger

from shared.devices import DEVICE_SETS, check_device, current_device_set, platform_devices
from shared.utils.evidence import emit_event, observe_operation, observed_resources


@asynccontextmanager
async def _connect(device: str, action: str):
    service_id = check_device(device)
    expected = f"Infinite 200 Pro - {DEVICE_SETS[current_device_set()]}"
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


async def extend(device: str) -> None:
    async with _connect(device, "extend carrier") as reader:
        await reader.carrier_controller.extend()
        observed_resources(device, **{"reader.carrier": "extended"})


async def retract(device: str) -> None:
    async with _connect(device, "retract carrier") as reader:
        await reader.carrier_controller.retract()
        observed_resources(device, **{"reader.carrier": "retracted"})


async def measure(device: str, wells: list[str]) -> dict:
    """Return a timestamp and readings paired with their returned SiLA well identifiers."""

    if not wells or len(wells) != len(set(wells)) or any(well not in PLATE_WELLS for well in wells):
        message = "Specify unique 96-well plate identifiers A1 through H12"
        raise ValueError(message)
    async with _connect(device, "read absorbance") as reader:
        at = datetime.now(UTC).isoformat()
        data = await reader.measurement_controller.read_absorbance(
            wavelength=492,
            reference_wavelength=0,
            bandwidth=10,
            flashes=10,
            settle_time=0,
            plate_layout="96",
            wells=wells,
        )
    if not isinstance(data, dict) or data.get("Wavelength") != 492 or data.get("Bandwidth") != 10:
        message = "Reader returned missing or unexpected optical settings"
        raise ValueError(message)
    ids, values = data.get("WellIds"), data.get("Absorbances")
    if not isinstance(ids, list) or not isinstance(values, list) or len(ids) != len(wells) or len(values) != len(ids):
        message = "Reader returned incomplete well identifiers or absorbances"
        raise ValueError(message)
    if any(not isinstance(well, str) for well in ids) or set(ids) != set(wells):
        message = "Reader returned unexpected well identifiers"
        raise ValueError(message)
    if any(type(value) not in (int, float) or not isfinite(value) for value in values):
        message = "Reader returned a non-numeric or non-finite absorbance"
        raise ValueError(message)
    readings = dict(zip(ids, values, strict=True))
    emit_event("instrument.measurement", device_id=device,
               payload={"read_started_at": at, "wavelength_nm": 492, "readings": readings})
    return {"at": at, "readings": readings}


PLATE_WELLS = frozenset(f"{row}{column}" for row in "ABCDEFGH" for column in range(1, 13))
