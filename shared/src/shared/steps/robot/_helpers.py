"""Resolve both PF400 paths on the assigned device before issuing a transfer."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from math import isfinite
from threading import Lock

from unitelabs.sdk import Client

from shared.devices import DEVICE_SETS, check_device, current_device_set

from .routing import KINDS, STATIONS, reject

# The execution controller owns cross-process exclusivity. This also covers concurrent
# phases on different event loops/threads within its worker.
_ARM_LOCKS = {device_set: Lock() for device_set in DEVICE_SETS}
_LAST_DISPATCH: dict[tuple[str, str], int] = {}
_AXES = ("column", "shoulder", "elbow", "wrist", "rail")


@asynccontextmanager
async def connect_arm(device: str):
    service_id = check_device(device)
    device_set = current_device_set()
    suffix = DEVICE_SETS[device_set]
    expected = f"PF400 750 mm, extended reach, on rail - {suffix}"
    lock = _ARM_LOCKS[device_set]
    if not lock.acquire(blocking=False):
        reject("robot", "exclusive ownership", "busy")
    try:
        async with Client() as client:
            arms = [
                arm
                for arm in await client.list_devices(auto=True)
                if arm.name == expected and service_id in (arm.server_uuids or ())
            ]
            if len(arms) != 1:
                reject("robot device", expected, device)
            arm = await client.get_service(service_id)
            if arm is None:
                reject("robot service", "available", service_id)
            yield arm, client, arms[0].id, suffix.upper()
    finally:
        lock.release()


def resolve_paths(points, device_id: str, suffix: str, stations: tuple[str, str]) -> list[list[dict]]:
    paths = []
    for station in stations:
        path = []
        for kind in KINDS:
            name = f"{kind}_{STATIONS[station].format(suffix=suffix)}"
            matches = [p for p in points if p.name == name]
            if len(matches) != 1 or matches[0].kind != kind or matches[0].device_id not in (None, device_id):
                reject("teach point", f"unique {kind} on assigned arm", name)
            joints = matches[0].joints
            if not isinstance(joints, dict) or not all(
                type(joints.get(axis)) in (int, float) and isfinite(joints[axis]) for axis in _AXES
            ):
                reject("teach point joints", _AXES, name)
            if abs(joints["rail"]) > 500 or abs(joints["shoulder"]) > 93:
                reject("teach point limits", "within documented rail and shoulder travel", name)
            path.append({axis: float(joints[axis]) for axis in _AXES})
        paths.append(path)
    return paths


async def home(device: str) -> None:
    async with connect_arm(device) as (arm, _, _, _):
        await arm.movement_controller.home()


async def carry(device: str, stations: tuple[str, str], profile: int, grip_speed: float, run_id: str, seq: int) -> str:
    if type(profile) is not int or not -5 <= profile <= 20:
        reject("profile", "integer slot -5 through 20", profile)
    if type(grip_speed) is not float or not 1.0 <= grip_speed <= 100.0:
        reject("grip_speed", "decimal percent 1 through 100", grip_speed)
    async with connect_arm(device) as (arm, client, device_id, suffix):
        points = list(await client.list_teach_points(device_id, auto=True))
        pickup, dropoff = resolve_paths(points, device_id, suffix, stations)
        # Consume under the arm lock before the first physical command. A timeout or
        # cancellation can leave the outcome unknown and must never re-enable this ticket.
        key = (device_id, run_id)
        if seq <= _LAST_DISPATCH.get(key, 0):
            reject("reservation sequence", "unused and current", seq)
        _LAST_DISPATCH[key] = seq
        move = arm.joint_movement_controller.move_to_with_rail
        await move(**pickup[0], profile=profile)
        await arm.gripper_controller.release(width=133.0, speed=grip_speed)
        for joints in pickup[1:]:
            await move(**joints, profile=profile)
        await arm.gripper_controller.grab(width=124.0, speed=grip_speed, force=10.0)
        for joints in reversed(pickup[:-1]):
            await move(**joints, profile=profile)
        for joints in dropoff:
            await move(**joints, profile=profile)
        await arm.gripper_controller.release(width=133.0, speed=grip_speed)
        placed_at = datetime.now(UTC).isoformat()
        for joints in reversed(dropoff[:-1]):
            await move(**joints, profile=profile)
        return placed_at
