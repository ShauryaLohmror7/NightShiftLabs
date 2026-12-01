"""Single-device steps for the controller's exclusive workcell run."""

from prefect.cache_policies import NONE
from unitelabs.sdk import get_logger, step

from shared.utils.evidence import emit_event, observe_operation, observed_resources

from . import _helpers
from .routing import CLAIMS, SAFE_POSES, Transfer, reject, require, validate_move


def _check_snapshot(state: dict) -> None:
    require(state, "source", "platform")
    require(state, "connection", "connected")
    if not state.get("evidence_ids"):
        reject("state evidence", "observed workcell", None)


@step(name="Home PF400", cache_policy=NONE)
async def home_robot(device: str, state: dict) -> dict:
    """Home from a confirmed safe starting condition before the first transfer."""
    _check_snapshot(state)
    resources = state["resource_states"]
    require(resources, "robot.gripper", "empty")
    if resources.get("robot.pose") not in SAFE_POSES:
        reject("robot.pose", "known safe start", resources.get("robot.pose"))
    if "robot" in resources.get(CLAIMS, []):
        reject("robot", "available", "reserved")
    get_logger().info("Homing PF400 on %s", device)
    with observe_operation(device, "home PF400"):
        await _helpers.home(device)
    observed_resources(device, **{"robot.homed": True, "robot.pose": "HOME"})
    get_logger().info("PF400 home completed")
    return {"robot.homed": True, "robot.pose": "HOME"}


@step(name="Transfer plate with PF400", cache_policy=NONE)
async def transfer_plate(device: str, reservation: dict, profile: int, grip_speed: float) -> dict:
    """Consume the start event returned by Workcell.record, serialized as a v1 document."""
    require(reservation, "kind", "workcell.transfer.started")
    require(reservation, "source", "platform")
    for field in ("run_id", "event_id", "action_id", "plate_id"):
        if not isinstance(reservation.get(field), str) or not reservation[field].strip():
            reject(field, "nonblank reservation identity", reservation.get(field))
    seq = reservation.get("sequence")
    if type(seq) is not int or seq < 1:
        reject("sequence", "positive integer", seq)
    payload = reservation["payload"]
    require(payload, "mover", "robot")
    state = payload["state"]
    _check_snapshot(state)
    if state["evidence_ids"][-1] != reservation["event_id"]:
        reject("evidence_ids", "snapshot for this reservation", state["evidence_ids"])
    move = Transfer(reservation["plate_id"], payload["from"], payload["to"])
    resources = state["resource_states"].copy()
    claims = resources.get(CLAIMS)
    if not isinstance(claims, list) or not move.resources.issubset(claims):
        reject(CLAIMS, "robot and both endpoints reserved", claims)
    resources[CLAIMS] = [key for key in claims if key not in move.resources]
    validate_move(move, state["connection"], state["plate_locations"], resources)
    logger = get_logger()
    logger.info("Moving %s from %s to %s", move.plate, move.source, move.destination)
    with observe_operation(device, "transfer plate"):
        try:
            at = await _helpers.carry(device, move.stations, profile, grip_speed, reservation["run_id"], seq)
        except BaseException:
            emit_event("plate.location.uncertain", action_id=reservation["action_id"],
                       device_id=device, plate_id=move.plate,
                       payload={"from": move.source, "to": move.destination})
            raise
    emit_event("plate.location.observed", action_id=reservation["action_id"], device_id=device,
               plate_id=move.plate, timestamp=at,
               payload={"from": move.source, "to": move.destination, "mover": "robot"})
    logger.info("Placed %s at %s and retreated to SAFE", move.plate, move.destination)
    return {"plate": move.plate, "from": move.source, "to": move.destination, "at": at}
