"""Serializable run state for the controller's exclusive workcell allocation."""

from contextlib import contextmanager
from copy import deepcopy
from uuid import uuid4

from pydantic import BaseModel, Field
from shared.devices import DEVICE_SETS, current_device_set
from shared.steps import hettich, reader, robot, stx, vspin
from shared.steps.robot.routing import (
    BARCODES,
    CLAIMS,
    EMPTY,
    Transfer,
    inventory,
    require,
    validate_barcodes,
    validate_move,
)
from shared.utils.evidence import emit_event

from . import clock

SLOTS = {f"P{i}": f"STX_C1_L{i}" for i in range(1, 6)}
STAGE = "VSPIN_LOADER"
PORT = "STX_TRANSFER"
MODELS = {
    "robot": "PF400 750 mm, extended reach, on rail",
    "stx": "STX110-HCBT",
    "hettich": "SBS 300 Robotic",
    "vspin": "Microplate Centrifuge",
    "reader": "Infinite 200 Pro",
}


class Cell(BaseModel):
    run_id: str = Field(default_factory=lambda: uuid4().hex)
    devices: dict[str, str]
    locations: dict[str, str | None]
    resources: dict
    plates: dict[str, dict]
    connection: str = "connected"
    sequence: int = 0
    history: list[dict[str, str]] = Field(default_factory=list)
    started_at: str = ""
    arm_seconds: float = 0.0

    @classmethod
    def from_barcodes(cls, barcodes: dict[str, str]):
        empty = [PORT, STAGE, "READER", "HETTICH_POSITION_1", "HETTICH_POSITION_2", "VSPIN_BUCKET_1", "VSPIN_BUCKET_2"]
        locations = inventory([*SLOTS.items(), ("CW", "IN_1")], empty)
        validate_barcodes(locations, barcodes)
        suffix = DEVICE_SETS[current_device_set()]
        return cls(
            devices={role: f"{model} - {suffix}" for role, model in MODELS.items()},
            locations=locations,
            resources={
                EMPTY: empty,
                CLAIMS: [],
                BARCODES: barcodes,
                "robot.pose": "SAFE_IN_1",
                "robot.gripper": "empty",
                "reader.carrier": "retracted",
                "hettich.door": "closed",
                "hettich.standstill": True,
            },
            plates={p: {"plate": p, "slot": slot, "barcode": barcodes[p]} for p, slot in SLOTS.items()},
        )

    def snapshot(self, evidence_id: str) -> dict:
        return {
            "schema_version": "1",
            "source": "platform",
            "timestamp": clock.now().isoformat(),
            "connection": self.connection,
            "plate_locations": dict(self.locations),
            "resource_states": deepcopy(self.resources),
            "evidence_ids": [evidence_id],
        }

    @contextmanager
    def claim(self, *resources: str):
        """Reserve synchronously before dispatch. All calls are awaited within this exclusive run."""
        held = set(self.resources[CLAIMS])
        if self.connection != "connected" or held.intersection(resources):
            msg = f"Unavailable workcell resources {resources} (connection {self.connection}, held {sorted(held)})"
            raise RuntimeError(msg)
        self.resources[CLAIMS] = sorted(held.union(resources))
        try:
            yield
        except BaseException:
            self.connection = "stale"
            emit_event("connection.stale", payload={"requires_reconciliation": True, "resources": list(resources)})
            raise
        finally:
            self.resources[CLAIMS] = sorted(set(self.resources[CLAIMS]).difference(resources))

    def observe(self, role: str, changes: dict) -> None:
        self.resources.update(changes)
        emit_event("workcell.resources.observed", device_id=self.devices[role], payload={"resources": changes})

    async def warm(self) -> dict:
        with self.claim("hettich"):
            receipt = await hettich.prewarm(
                self.devices["hettich"], target_celsius=37.0, minimum_celsius=36.5, timeout_s=240.0
            )
            last = receipt["temperatures"][-1]
            if not last["celsius"] >= 36.5 or last["at"] != receipt["reached_at"]:
                msg = "Temperature evidence does not establish a warm rotor"
                raise RuntimeError(msg)
            self.observe(
                "hettich", {"hettich.temperature_celsius": last["celsius"], "hettich.temperature_at": last["at"]}
            )
            emit_event("instrument.temperature.observed", device_id=self.devices["hettich"], payload=receipt)
            return receipt

    async def door(self, position: int | None):
        with self.claim("hettich"):
            require(self.resources, "hettich.standstill", True)
            if position is None:
                require(self.resources, "hettich.door", "open")
                await hettich.close_door(self.devices["hettich"])
                self.observe("hettich", {"hettich.door": "closed"})
            else:
                require(self.resources, "hettich.door", "closed")
                await hettich.open_position(self.devices["hettich"], position)
                self.observe("hettich", {"hettich.door": "open", "hettich.position": position})

    async def carrier(self, extended: bool):
        with self.claim("reader"):
            require(self.resources, "reader.carrier", "retracted" if extended else "extended")
            command = reader.extend_carrier if extended else reader.retract_carrier
            await command(self.devices["reader"])
            self.observe("reader", {"reader.carrier": "extended" if extended else "retracted"})

    async def move(self, plate: str, destination: str, mover: str = "robot"):
        source = self.locations[plate]
        move = Transfer(plate, source, destination, mover)
        validate_move(move, self.connection, self.locations, self.resources)
        with self.claim(*sorted(move.resources)):
            self.sequence += 1
            action = f"move-{self.sequence}"
            event_id = f"{self.run_id}/{action}"
            device = self.devices[mover]
            route = {"from": source, "to": destination, "mover": mover}
            reservation = {
                "schema_version": "1",
                "timestamp": clock.now().isoformat(),
                "plan_version": "1",
                "kind": "workcell.transfer.started",
                "source": "platform",
                "action_id": action,
                "event_id": event_id,
                "run_id": self.run_id,
                "sequence": self.sequence,
                "plate_id": plate,
                "device_id": device,
                "payload": {**route, "state": self.snapshot(event_id)},
            }
            emit_event(
                "workcell.transfer.started",
                action_id=action,
                device_id=device,
                plate_id=plate,
                payload={**route, "reservation_id": event_id, "reserved": sorted(move.resources)},
            )
            try:
                if mover == "robot":
                    dispatched = clock.now()
                    receipt = await robot.transfer_plate(device, reservation, profile=5, grip_speed=50.0)
                    for key, expected in (("plate", plate), ("from", source), ("to", destination)):
                        require(receipt, key, expected)
                    at = receipt["at"]
                    self.arm_seconds = max(self.arm_seconds, (clock.now() - dispatched).total_seconds())
                elif mover == "stx":
                    storing = source == PORT
                    cassette, level = (destination if storing else source).removeprefix("STX_C").split("_L")
                    command = stx.load_slot if storing else stx.unload_slot
                    await command(device, int(cassette), int(level))
                    at = clock.now().isoformat()
                else:
                    loading = source == STAGE
                    bucket = int((destination if loading else source).rsplit("_", 1)[1])
                    command = vspin.load_bucket if loading else vspin.unload_bucket
                    await command(device, bucket)
                    at = clock.now().isoformat()
                clock.utc(at)
            except BaseException:
                self.locations[plate] = None
                self.resources[EMPTY] = sorted(set(self.resources[EMPTY]) - {source, destination})
                emit_event(
                    "workcell.transfer.uncertain",
                    action_id=action,
                    device_id=device,
                    plate_id=plate,
                    payload={**route, "start_event_id": event_id, "plate_locations": dict(self.locations)},
                )
                raise
            self.locations[plate] = destination
            self.resources[EMPTY] = sorted((set(self.resources[EMPTY]) - {destination}) | {source})
            if mover == "robot":
                self.resources["robot.pose"] = f"SAFE_{move.stations[1]}"
            entry = {"plate": plate, "from": source, "to": destination, "at": at}
            self.history.append(entry)
            if mover != "robot":
                # A08 already publishes this observation for completed arm transfers.
                emit_event(
                    "plate.location.observed",
                    action_id=action,
                    device_id=device,
                    plate_id=plate,
                    timestamp=at,
                    payload=route,
                )
            emit_event(
                "workcell.transfer.completed",
                action_id=action,
                device_id=device,
                plate_id=plate,
                timestamp=clock.now().isoformat(),
                payload={
                    **route,
                    "start_event_id": event_id,
                    "receipt": entry,
                    "plate_locations": dict(self.locations),
                },
            )

    def verify_pair(self, pair: tuple[str, str], prefix: str):
        if pair[0] == pair[1] or set(pair) - (SLOTS.keys() | {"CW"}):
            msg = f"Unknown or duplicate spin partner in {pair}"
            raise ValueError(msg)
        for i, plate in enumerate(pair, 1):
            require(self.locations, plate, f"{prefix}_{i}")
