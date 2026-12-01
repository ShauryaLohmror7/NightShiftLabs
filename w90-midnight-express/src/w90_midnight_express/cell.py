"""Single-plate state and acknowledged PF400 handoffs within the exclusive run."""

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel, Field
from shared.steps import reader, robot
from shared.steps.robot.routing import CLAIMS, EMPTY, Transfer, require, validate_move
from shared.utils.evidence import emit_event


class Cell(BaseModel):
    barcode: str
    devices: dict[str, str]
    location: str | None = "IN_1"
    resources: dict
    history: list[dict] = Field(default_factory=list)
    reservation_id: str = Field(default_factory=lambda: uuid4().hex)

    def state(self, ref: str) -> dict:
        return {
            "source": "platform", "timestamp": datetime.now(UTC).isoformat(), "connection": "connected",
            "plate_locations": {"P1": self.location}, "resource_states": dict(self.resources), "evidence_ids": [ref],
        }

    async def carrier(self, extended: bool) -> None:
        command = reader.extend_carrier if extended else reader.retract_carrier
        await command(self.devices["reader"])
        self.resources["reader.carrier"] = "extended" if extended else "retracted"

    async def move(self, destination: str) -> None:
        source = self.location
        if source is None:
            raise RuntimeError("The previous plate transfer requires reconciliation.")
        move = Transfer("P1", source, destination)
        validate_move(move, "connected", {"P1": source}, self.resources)
        seq = len(self.history) + 1
        action = f"transfer-{seq}"
        ref = f"{self.reservation_id}/{action}"
        state = self.state(ref)
        state["resource_states"][CLAIMS] = sorted(move.resources)
        route = {"from": source, "to": destination, "mover": "robot"}
        reservation = {
            "schema_version": "1", "run_id": self.reservation_id, "action_id": action, "event_id": ref,
            "sequence": seq, "source": "platform", "kind": "workcell.transfer.started", "plate_id": "P1",
            "device_id": self.devices["robot"], "timestamp": state["timestamp"],
            "payload": {**route, "state": state},
        }
        envelope = {"action_id": action, "device_id": self.devices["robot"], "plate_id": "P1"}
        emit_event("workcell.transfer.started", **envelope, payload={**route, "reserved": sorted(move.resources)})
        try:
            receipt = await robot.transfer_plate(self.devices["robot"], reservation, profile=5, grip_speed=50.0)
            for key, value in (("plate", "P1"), ("from", source), ("to", destination)):
                require(receipt, key, value)
            when = datetime.fromisoformat(receipt["at"])
            if when.utcoffset() is None:
                raise ValueError("Placement receipt is missing its UTC offset.")
            at = when.astimezone(UTC).isoformat()
        except (Exception, asyncio.CancelledError):
            self.location = None
            emit_event("workcell.transfer.uncertain", **envelope, payload={**route, "requires_reconciliation": True})
            raise
        self.location = destination
        self.resources[EMPTY] = sorted((set(self.resources[EMPTY]) - {destination}) | {source})
        self.resources["robot.pose"] = f"SAFE_{move.stations[1]}"
        entry = {"plate": "P1", "from": source, "to": destination, "at": at}
        self.history.append(entry)
        emit_event("workcell.transfer.completed", **envelope, timestamp=at, payload={
            **route, "receipt": entry, "plate_locations": {"P1": destination},
            "resources": {"robot.pose": self.resources["robot.pose"]},
        })
