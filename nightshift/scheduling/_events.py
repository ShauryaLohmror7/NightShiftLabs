"""Bind a safe scheduling checkpoint to a contiguous single-run history."""

from decimal import Decimal

from ._constraints import move_of, reject

TRANSFER_START = "workcell.transfer.started"
TRANSFER_END = "workcell.transfer.completed"


def snapshot_of(event):
    if event.kind == "lab_state.observed":
        return event.payload
    if event.kind in {TRANSFER_END, "workcell.resources.observed"}:
        return event.payload.get("state")
    return None


def checkpoint(plan, state, events):
    if not events or snapshot_of(events[-1]) != state.model_dump(mode="json"):
        reject(
            "checkpoint",
            None,
            "matching final observed workcell state",
            None,
            "Supply the run history through its current workcell observation.",
            unknown=True,
        )
    origin = None
    run = events[0].run_id
    seen = set()
    started = {}
    fixed = {}
    locations = {}
    actions = {a.action_id: a for a in plan.actions}
    previous_time = events[0].timestamp
    for seq, event in enumerate(events, 1):
        key = event.action_id
        if (
            event.run_id != run
            or event.plan_version != plan.plan_version
            or event.source != state.source
            or event.sequence != seq
            or event.event_id in seen
            or event.timestamp < previous_time
        ):
            reject(
                "history",
                key,
                "ordered uninterrupted history of one run, version and source",
                event.event_id,
                "Reconcile the event stream before replanning.",
            )
        seen.add(event.event_id)
        previous_time = event.timestamp
        snapshot = snapshot_of(event)
        if isinstance(snapshot, dict) and snapshot.get("connection") != "connected":
            reject(
                "unsafe_event",
                key,
                "continuous connected observations",
                event.event_id,
                "Reconcile the history across the loss of observation.",
                unknown=True,
            )
        if event.kind in {"run.log", "lab_state.observed", "workcell.resources.observed", "result.logged"}:
            continue
        if event.kind == "run.status" and event.payload.get("status") in {"queued", "running", "completed"}:
            if event.payload["status"] == "completed" and len(fixed) != len(actions):
                reject(
                    "history",
                    key,
                    "completion evidence for every action",
                    event.event_id,
                    "Reconcile terminal run status with individual action observations.",
                )
            continue
        if key not in actions or event.kind not in {"action.started", "action.completed", TRANSFER_START, TRANSFER_END}:
            reject(
                "unsafe_event",
                key,
                "observed successful action boundaries",
                event.kind,
                "Resolve the control, fault or unknown outcome before scheduling further work.",
                unknown=True,
            )
        if (
            event.payload.get("outcome", "completed") not in ("completed", "succeeded", "success")
            or event.payload.get("error") is not None
        ) and event.kind in {"action.completed", TRANSFER_END}:
            reject(
                "unsafe_event",
                key,
                "confirmed successful completion",
                event.event_id,
                "Resolve the recorded error or inconclusive outcome.",
                unknown=True,
            )
        if origin is None:
            origin = event.timestamp
        at = Decimal(str((event.timestamp - origin).total_seconds()))
        move = move_of(actions[key])
        if event.kind == TRANSFER_START:
            endpoints = (event.plate_id, event.payload.get("from"), event.payload.get("to"))
            if endpoints != move or event.payload.get("mover") not in actions[key].resources:
                reject(
                    "transfer",
                    key,
                    list(move or ()),
                    list(endpoints),
                    "Reconcile the observed transfer with its assigned plate, endpoints and mover.",
                )
        if event.kind in {"action.started", TRANSFER_START} and key not in started and key not in fixed:
            started[key] = (at, event)
        elif event.kind in {"action.completed", TRANSFER_END} and key in started:
            start, first = started.pop(key)
            if (first.kind == TRANSFER_START) != (event.kind == TRANSFER_END) or (
                event.kind == TRANSFER_END
                and (
                    event.payload.get("start_event_id") != first.event_id
                    or event.plate_id != first.plate_id
                    or event.device_id != first.device_id
                )
            ):
                reject("transfer", key, first.event_id, event.event_id, "Match the completion to its reservation.")
            fixed[key] = (start, at)
            if move:
                locations[move[0]] = move[2]
        else:
            reject(
                "history",
                key,
                "one start followed by one completion",
                event.kind,
                "Reconcile missing or repeated observations without replaying the action.",
            )
    if state.timestamp != previous_time or started or origin is None:
        reject(
            "checkpoint",
            None,
            "current timestamp and completed action boundaries",
            sorted(started),
            "Wait for confirmed completion and a matching new snapshot.",
            unknown=True,
        )
    for plate, dest in locations.items():
        if state.plate_locations.get(plate) != dest:
            reject(
                "checkpoint_location",
                None,
                {plate: dest},
                state.plate_locations.get(plate),
                "Reconcile the physical observation with the completed transfer.",
            )
    return fixed, Decimal(str((state.timestamp - origin).total_seconds()))
