import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from unitelabs.sdk import Context, RuntimeContext
from unitelabs.sdk.core.teachpoint import TeachPoint

from shared.steps.robot import _helpers, home_robot, transfer_plate
from shared.steps.robot.routing import KINDS, STATIONS, TransferError

# Synthetic axis markers let us compare dispatch to the point returned by the fake service.
# They are test data only. Production routes have no joint defaults.
NESTS = {"IN_1": "PLATE STAND - SIM 8 - IN_1", "READER": "INFINITE 200 PRO - SIM 8 - CARRIER"}
ARM = "PF400 750 mm, extended reach, on rail - Sim 8"


@pytest.fixture
def rig(monkeypatch):
    moves = []
    arm = MagicMock()
    for feature, method, label in [
        ("joint_movement_controller", "move_to_with_rail", "move"),
        ("gripper_controller", "grab", "grab"),
        ("gripper_controller", "release", "release"),
        ("movement_controller", "home", "home"),
    ]:

        async def record(_label=label, **values):
            moves.append((_label, values))

        setattr(getattr(arm, feature), method, AsyncMock(side_effect=record))
    client = MagicMock()
    client.__aenter__.return_value = client
    client.__aexit__.return_value = False
    client.list_devices = AsyncMock(return_value=[SimpleNamespace(id="device-arm", name=ARM, server_uuids=["arm-svc"])])
    client.get_service = AsyncMock(return_value=arm)
    points = []
    for station in NESTS.values():
        for kind in KINDS:
            joints = dict.fromkeys(("shoulder", "elbow", "wrist", "rail", "gripper"), 0.0)
            joints["column"] = float(len(points))
            points.append(
                TeachPoint(
                    client=client,
                    id=str(len(points)),
                    device_id="device-arm",
                    kind=kind,
                    name=f"{kind}_{station}",
                    joints=joints,
                )
            )
    client.list_teach_points = AsyncMock(return_value=points)
    factory = MagicMock(return_value=client)
    check = MagicMock(return_value="arm-svc")
    monkeypatch.setattr(_helpers, "_LAST_DISPATCH", {})
    monkeypatch.setattr(_helpers, "Client", factory)
    monkeypatch.setattr(_helpers, "check_device", check)
    monkeypatch.setenv("DEVICE_SET", "sim-8")
    with Context.provide(RuntimeContext()):
        yield SimpleNamespace(arm=arm, moves=moves, client=client, points=points, check=check, factory=factory)


@pytest.fixture
def snapshot():
    # Simulate controller-supplied platform evidence only at the mocked SDK boundary.
    return {
        "source": "platform",
        "connection": "connected",
        "evidence_ids": ["fake-sdk-observation"],
        "plate_locations": {"sample": "IN_1"},
        "resource_states": {
            "robot.homed": True,
            "robot.gripper": "empty",
            "robot.pose": "SAFE_IN_1",
            "reader.carrier": "extended",
            "workcell.empty_locations": ["READER"],
        },
    }


def reservation(snapshot):
    resources = {"workcell.claims": ["robot", "reader", "IN_1", "READER"]} | snapshot["resource_states"]
    return {
        "kind": "workcell.transfer.started",
        "source": "platform",
        "event_id": "fake-sdk-observation",
        "run_id": "fixture-run",
        "action_id": "carry",
        "plate_id": "sample",
        "sequence": 1,
        "payload": {
            "from": "IN_1",
            "to": "READER",
            "mover": "robot",
            "state": snapshot | {"resource_states": resources},
        },
    }


async def dispatch(snapshot):
    return await transfer_plate.fn(ARM, reservation(snapshot), 2, 50.0)


async def test_exact_taught_joints_and_gripper_path(rig, snapshot):
    receipt = await dispatch(snapshot)
    rig.check.assert_called_once_with(ARM)
    rig.client.get_service.assert_awaited_once_with("arm-svc")
    rig.client.list_teach_points.assert_awaited_once_with("device-arm", auto=True)
    projected = [(kind, values["column"]) if kind == "move" else (kind, values["width"]) for kind, values in rig.moves]
    assert projected == [
        ("move", 0),
        ("release", 133),
        ("move", 1),
        ("move", 2),
        ("move", 3),
        ("grab", 124),
        ("move", 2),
        ("move", 1),
        ("move", 0),
        ("move", 4),
        ("move", 5),
        ("move", 6),
        ("move", 7),
        ("release", 133),
        ("move", 6),
        ("move", 5),
        ("move", 4),
    ]
    for kind, values in rig.moves:
        if kind == "move":
            taught = rig.points[int(values["column"])].joints
            assert values == {key: value for key, value in taught.items() if key != "gripper"} | {"profile": 2}
    rig.arm.gripper_controller.grab.assert_awaited_once_with(width=124.0, speed=50.0, force=10.0)
    assert receipt.keys() == {"plate", "from", "to", "at"}
    assert receipt["to"] == "READER"
    assert receipt["at"].endswith("+00:00")
    rig.client.__aexit__.assert_awaited_once()


@pytest.mark.parametrize("defect", ["missing", "foreign", "duplicate", "kind", "joint", "nan", "limit"])
async def test_preflight_validates_destination_before_motion(rig, snapshot, defect):
    last = rig.points[-1]
    if defect == "missing":
        rig.points.pop()
    elif defect == "duplicate":
        rig.points.append(last)
    elif defect == "foreign":
        last.device_id = "other-arm"
    elif defect == "kind":
        last.kind = "SAFE"
    elif defect == "joint":
        del last.joints["rail"]
    elif defect == "nan":
        last.joints["wrist"] = float("nan")
    else:
        last.joints["shoulder"] = -93.1
    with pytest.raises(TransferError):
        await dispatch(snapshot)
    assert rig.moves == []


async def test_only_assigned_pf400_connects(rig, snapshot):
    rig.check.side_effect = ValueError("outside assigned set")
    with pytest.raises(ValueError, match="assigned set"):
        await dispatch(snapshot)
    rig.factory.assert_not_called()
    rig.check.side_effect = None
    rig.client.list_devices.return_value[0].name = "other device"
    with pytest.raises(TransferError, match="robot device"):
        await dispatch(snapshot)
    rig.client.get_service.assert_not_awaited()


async def test_lock_covers_entire_transfer_including_final_retreat(rig, snapshot):
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def pause_on_last_move(**_joints):
        nonlocal calls
        calls += 1
        if calls == 14:
            entered.set()
            await release.wait()

    rig.arm.joint_movement_controller.move_to_with_rail.side_effect = pause_on_last_move
    first = asyncio.create_task(dispatch(snapshot))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        with pytest.raises(TransferError, match="busy"):
            await home_robot.fn(ARM, snapshot)
        with pytest.raises(TransferError, match="busy"):
            await dispatch(snapshot)
    finally:
        release.set()
        await first
    assert (await home_robot.fn(ARM, snapshot))["robot.homed"] is True


async def test_motion_failure_stops_without_an_automatic_release_or_retry(rig, snapshot):
    rig.arm.gripper_controller.grab.side_effect = TimeoutError("synthetic lost acknowledgement")
    with pytest.raises(TimeoutError):
        await dispatch(snapshot)
    assert rig.arm.gripper_controller.grab.await_count == 1
    assert rig.arm.gripper_controller.release.await_count == 1
    assert rig.moves[-1][1]["column"] == 3
    rig.client.__aexit__.assert_awaited_once()


@pytest.mark.parametrize(
    "field,bad", [("source", "local_mock"), ("source", "replay"), ("connection", "stale"), ("evidence_ids", [])]
)
async def test_mock_or_stale_snapshot_never_connects(rig, snapshot, field, bad):
    snapshot[field] = bad
    with pytest.raises(TransferError):
        await dispatch(snapshot)
    rig.factory.assert_not_called()


async def test_interlocks_block_before_client_creation(rig, snapshot):
    snapshot["resource_states"]["reader.carrier"] = "retracted"
    with pytest.raises(TransferError):
        await dispatch(snapshot)
    rig.factory.assert_not_called()


def test_teach_names_match_the_organizers_station_table():
    from pathlib import Path

    reference = Path("DEVICES.md").read_text()
    for name in STATIONS.values():
        assert "NEST_" + name.format(suffix="SIM <N>") in reference


async def test_same_reservation_cannot_dispatch_again(rig, snapshot):
    await dispatch(snapshot)
    first_trace = rig.moves.copy()
    with pytest.raises(TransferError, match="reservation sequence"):
        await dispatch(snapshot)
    assert rig.moves == first_trace


async def test_unreserved_robot_cannot_connect(rig, snapshot):
    snapshot["resource_states"]["workcell.claims"] = ["READER"]
    with pytest.raises(TransferError):
        await dispatch(snapshot)
    rig.factory.assert_not_called()


async def test_projected_reservation_through_sdk_and_back_to_history(rig, snapshot):
    from datetime import UTC, datetime

    from nightshift.contracts import ExecutionEvent, LabState
    from nightshift.workcell import Workcell

    initial = LabState(**(snapshot | {"timestamp": datetime.now(UTC), "evidence_ids": ("test-confirmation",)}))
    cell = Workcell("mocked-transport", "v1", initial)
    base = dict(
        run_id="mocked-transport",
        plan_version="v1",
        action_id="transport",
        plate_id="sample",
        device_id="arm-svc",
        source="platform",
    )
    begun = cell.record(
        ExecutionEvent(
            **base,
            sequence=1,
            event_id="ticket",
            timestamp=datetime.now(UTC),
            kind="workcell.transfer.started",
            payload={"from": "IN_1", "to": "READER", "mover": "robot"},
        )
    )
    receipt = await transfer_plate.fn(ARM, begun.model_dump(mode="json"), 2, 50.0)
    done = cell.record(
        ExecutionEvent(
            **base,
            sequence=2,
            event_id="observation",
            timestamp=datetime.now(UTC),
            kind="workcell.transfer.completed",
            payload={"start_event_id": "ticket", "receipt": receipt},
        )
    )
    assert done.payload["history"] == receipt
    assert cell.snapshot().resource_states["robot.pose"] == "SAFE_READER"
    assert rig.arm.gripper_controller.grab.await_count == 1


async def test_device_scoped_page_can_omit_optional_device_id(rig, snapshot):
    for point in rig.points:
        point.device_id = None
    await dispatch(snapshot)
    rig.client.list_teach_points.assert_awaited_once_with("device-arm", auto=True)
