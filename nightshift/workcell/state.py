"""Ordered, run-scoped plate observations. A command request never changes plate location."""

import json
from copy import deepcopy
from threading import Lock

from pydantic import TypeAdapter
from shared.steps.robot.routing import (
    BARCODES,
    CLAIMS,
    EMPTY,
    Transfer,
    inventory,
    reject,
    validate_barcodes,
    validate_move,
)

from nightshift.contracts import UTC, ExecutionEvent, LabState

_TIMESTAMP = TypeAdapter(UTC)
Pending = dict[str, tuple[ExecutionEvent, Transfer]]


def validate_transfer(state: LabState, move: Transfer) -> None:
    """Check a proposed move against the same rules used by the bundled step."""
    if not state.evidence_ids:
        reject("evidence_ids", "observed workcell", [])
    validate_move(move, state.connection, state.plate_locations, state.resource_states)


def _check_snapshot(state: LabState) -> None:
    empty = state.resource_states.get(EMPTY, [])
    if not isinstance(empty, list):
        reject(EMPTY, "list of observed empty positions", empty)
    inventory(state.plate_locations.items(), empty)
    validate_barcodes(state.plate_locations, state.resource_states.get(BARCODES, {}))
    if state.resource_states.get(CLAIMS, []) != []:
        reject(CLAIMS, "quiescent checkpoint or replay from earlier checkpoint", state.resource_states[CLAIMS])


def _start(event: ExecutionEvent, state: LabState, pending: Pending) -> None:
    payload = event.payload
    if not all(isinstance(payload.get(k), str) for k in ("from", "to", "mover")):
        reject("transfer payload", "from, to and mover strings", payload)
    if not event.plate_id or not event.action_id:
        reject("transfer identity", "plate_id and action_id", event.event_id)
    move = Transfer(event.plate_id, payload["from"], payload["to"], payload["mover"])
    validate_transfer(state, move)
    pending[event.event_id] = (event.model_copy(deep=True), move)


def _reservation(event: ExecutionEvent, pending: Pending) -> tuple[ExecutionEvent, Transfer]:
    start_id = event.payload.get("start_event_id")
    if not isinstance(start_id, str) or start_id not in pending:
        reject("start_event_id", "outstanding transfer", start_id)
    start, move = pending[start_id]
    if (event.action_id, event.plate_id, event.device_id) != (start.action_id, start.plate_id, start.device_id):
        reject("completion identity", start.event_id, event.event_id)
    return start, move


def _complete(event: ExecutionEvent, pending: Pending, plates: dict, resources: dict) -> dict:
    start, move = _reservation(event, pending)
    history = {"plate": move.plate, "from": move.source, "to": move.destination}
    at = event.timestamp
    if "receipt" in event.payload:
        receipt = event.payload["receipt"]
        if not isinstance(receipt, dict) or any(receipt.get(k) != v for k, v in history.items()):
            reject("receipt", history, receipt)
        at = _TIMESTAMP.validate_json(json.dumps(receipt.get("at")))
        if not start.timestamp <= at <= event.timestamp:
            reject("receipt time", "within observed transfer interval", at.isoformat())
    del pending[start.event_id]
    plates[move.plate] = move.destination
    resources[EMPTY] = sorted((set(resources[EMPTY]) - {move.destination}) | {move.source})
    if move.mover == "robot":
        resources["robot.pose"] = f"SAFE_{move.stations[1]}"
    return history | {"at": at.isoformat()}


def _invalidate(pending: Pending, plates: dict, resources: dict) -> None:
    # Each in-flight move may have affected either endpoint. Keep unaffected plates.
    empty = set(resources.get(EMPTY, []))
    for _, move in pending.values():
        plates[move.plate] = None
        empty.difference_update((move.source, move.destination))
        if move.mover == "robot":
            resources.update({"robot.pose": None, "robot.gripper": None, "robot.homed": None})
    resources[EMPTY] = sorted(empty)
    pending.clear()


class Workcell:
    """Project serialized B03 observations and return enriched v1 events for B09/B10."""

    def __init__(self, run_id: str, plan_version: str, state: LabState, *, after: int = 0):
        _check_snapshot(state)
        self._run = run_id
        self._plan = plan_version
        self._state = state.model_copy(deep=True)
        self._sequence = after
        self._pending: Pending = {}
        self._lock = Lock()

    def snapshot(self) -> LabState:
        """Return a detached v1 LabState suitable for A09 and A13."""
        with self._lock:
            return self._state.model_copy(deep=True)

    def record(self, event: ExecutionEvent) -> ExecutionEvent:
        """Apply one observation atomically and return the event with its complete post-event snapshot."""
        with self._lock:
            state = self._state
            scope = (self._run, self._plan, state.source)
            if (event.run_id, event.plan_version, event.source) != scope:
                reject("event scope", scope, (event.run_id, event.plan_version, event.source))
            if (
                event.sequence <= self._sequence
                or event.timestamp < state.timestamp
                or event.event_id in state.evidence_ids
            ):
                reject("event order", "new chronological observation", event.event_id)
            plates = state.plate_locations.copy()
            resources = deepcopy(state.resource_states)
            connection = state.connection
            evidence = state.evidence_ids
            pending = self._pending.copy()
            payload = dict(event.payload)
            payload.pop("history", None)

            if event.kind == "workcell.transfer.started":
                _start(event, state, pending)
            elif event.kind == "workcell.transfer.completed":
                payload["history"] = _complete(event, pending, plates, resources)
            elif event.kind == "workcell.transfer.uncertain":
                _reservation(event, pending)
                connection = "stale"
            elif event.kind in {"connection.stale", "connection.disconnected"}:
                connection = event.kind.split(".")[1]
            elif event.kind == "workcell.resources.observed":
                updates = payload.get("resources")
                if not isinstance(updates, dict) or not updates or {CLAIMS, EMPTY}.intersection(updates):
                    reject("resources", "observed device fields", updates)
                changed = {
                    key.partition(".")[0]
                    for key, value in updates.items()
                    if type(resources.get(key)) is not type(value) or resources.get(key) != value
                }
                if changed.intersection(resources.get(CLAIMS, [])):
                    connection = "stale"
                resources.update(deepcopy(updates))
            elif event.kind == "workcell.reconciled":
                observed = LabState.model_validate_json(json.dumps(payload.get("state"), allow_nan=False))
                _check_snapshot(observed)
                if (
                    pending
                    or not observed.evidence_ids
                    or observed.timestamp != event.timestamp
                    or observed.connection != "connected"
                    or observed.source != event.source
                    or observed.plate_locations.keys() != plates.keys()
                ):
                    reject("reconciliation", "current observed inventory for this run", event.event_id)
                plates = observed.plate_locations.copy()
                resources = deepcopy(observed.resource_states)
                connection = observed.connection
                evidence = (*evidence, *observed.evidence_ids)
            else:
                reject("event kind", "workcell observation", event.kind)

            if BARCODES in resources:
                validate_barcodes(plates, resources[BARCODES])
            known_codes = state.resource_states.get(BARCODES, {})
            for plate_id, code in known_codes.items():
                if resources.get(BARCODES, {}).get(plate_id) != code:
                    reject(BARCODES, {plate_id: code}, resources.get(BARCODES))
            if connection != "connected" and pending:
                _invalidate(pending, plates, resources)
            resources[CLAIMS] = sorted({key for _, move in pending.values() for key in move.resources})
            next_state = LabState(
                timestamp=event.timestamp,
                source=event.source,
                connection=connection,
                plate_locations=plates,
                resource_states=resources,
                evidence_ids=tuple(dict.fromkeys((*evidence, event.event_id))),
            )
            payload["state"] = next_state.model_dump(mode="json")
            result = event.model_copy(update={"payload": payload}, deep=True)
            self._state, self._pending, self._sequence = next_state, pending, event.sequence
            return result
