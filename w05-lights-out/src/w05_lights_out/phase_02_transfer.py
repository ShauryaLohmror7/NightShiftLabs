from asyncio import CancelledError
from datetime import datetime, timedelta

from shared.steps.robot import transfer_plate
from shared.steps.robot.routing import Transfer, validate_move
from shared.steps.vspin import load_bucket, unload_bucket
from unitelabs.sdk import phase

from .workcell import BUCKET_1, BUCKET_2, LOADER, Bench, utc_now


@phase(name="02: Transfer identified plate", phase_run_name="{plate} from {origin} to {destination}")
async def phase_transfer(bench: Bench, plate: str, origin: str, destination: str) -> Bench:
    buckets = {BUCKET_1: 1, BUCKET_2: 2}
    mover = "vspin" if origin in buckets or destination in buckets else "robot"
    move = Transfer(plate, origin, destination, mover)
    validate_move(move, bench.connection, bench.locations, bench.resources)
    action = f"{plate}-{origin}-{destination}"
    route = {"plate": plate, "from": origin, "to": destination}
    started = bench.record("workcell.transfer.started", action, {**route, "mover": mover}, role=mover, plate=plate)
    link = {"start_event_id": started["event_id"], **route, "mover": mover}
    try:
        if mover == "robot":
            # A08 consumes a per-run reservation ordinal. A15 owns global log sequencing.
            ticket = {
                **started,
                "source": "platform",
                "run_id": bench.run_id,
                "sequence": len(bench.history) + 1,
                "payload": {**started["payload"], "state": bench.snapshot(started["timestamp"], move.resources)},
            }
            receipt = await transfer_plate(bench.service_ids[mover], ticket, profile=5, grip_speed=50.0)
        else:
            if origin == LOADER:
                await load_bucket(bench.service_ids[mover], buckets[destination])
            else:
                await unload_bucket(bench.service_ids[mover], buckets[origin])
            receipt = {**route, "at": utc_now()}
        ended = utc_now()
        placed_at = datetime.fromisoformat(receipt["at"])
        if (
            any(receipt[k] != v for k, v in route.items())
            or placed_at.utcoffset() != timedelta(0)
            or not (datetime.fromisoformat(started["timestamp"]) <= placed_at <= datetime.fromisoformat(ended))
        ):
            msg = "Transfer receipt does not match the reserved plate, route and time interval"
            raise ValueError(msg)
    except (Exception, CancelledError) as error:
        bench.connection = "stale"
        bench.locations[plate] = None
        bench.record(
            "workcell.transfer.uncertain", action, {**link, "error_type": type(error).__name__}, role=mover, plate=plate
        )
        raise
    bench.record("workcell.transfer.completed", action, {**link, "receipt": receipt}, role=mover, plate=plate, at=ended)
    bench.complete(move, receipt)
    return bench
