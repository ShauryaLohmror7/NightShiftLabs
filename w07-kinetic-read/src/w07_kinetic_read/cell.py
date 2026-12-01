"""Serial checkpoint for the two identified plates in the exclusive Level 6 workcell."""

import asyncio
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from shared.steps import hettich, reader, robot, stx, vspin
from shared.steps.robot.routing import CLAIMS, EMPTY, Transfer, require, validate_move
from shared.utils.evidence import emit_event


def now() -> datetime:
    return datetime.now(UTC)


async def wait_until(target: datetime) -> None:
    remaining = (target - now()).total_seconds()
    if remaining > 0:
        await asyncio.sleep(remaining)


class Cell(BaseModel):
    run_id: str
    devices: dict[str, str]
    barcode: str
    locations: dict[str, str | None]
    resources: dict
    history: list[dict] = Field(default_factory=list)
    sequence: int = 0

    def snapshot(self, evidence_id: str) -> dict:
        return {
            "source": "platform",
            "timestamp": now().isoformat(),
            "connection": "connected",
            "plate_locations": dict(self.locations),
            "resource_states": dict(self.resources),
            "evidence_ids": [evidence_id],
        }

    def observe(self, action: str, device: str, changes: dict) -> None:
        self.resources.update(changes)
        emit_event("workcell.resources.observed", action_id=action, device_id=device, payload={"resources": changes})

    async def carrier(self, extended: bool, action: str) -> None:
        if extended:
            await reader.extend_carrier(self.devices["reader"])
        else:
            await reader.retract_carrier(self.devices["reader"])
        self.observe(action, "reader", {"reader.carrier": "extended" if extended else "retracted"})

    async def expose(self, position: int, action: str) -> None:
        require(self.resources, "hettich.standstill", True)
        require(self.resources, "hettich.door", "closed")
        await hettich.open_position(self.devices["hettich"], position)
        self.observe(action, "hettich", {"hettich.position": position, "hettich.door": "open"})

    async def close_door(self, action: str) -> None:
        await hettich.close_door(self.devices["hettich"])
        self.observe(action, "hettich", {"hettich.door": "closed"})

    def require_balanced_pair(self, first: str, second: str) -> None:
        require(self.locations, "P1", first)
        require(self.locations, "CW", second)
        require(self.resources, "balanced_pairs", [["P1", "CW"]])

    async def move(self, plate: str, destination: str, mover: str = "robot") -> None:
        source = self.locations[plate]
        move = Transfer(plate, source, destination, mover)
        validate_move(move, "connected", self.locations, self.resources)
        self.sequence += 1
        action = f"transfer-{self.sequence}"
        event_id = f"{self.run_id}/{action}"
        state = self.snapshot(event_id)
        state["resource_states"][CLAIMS] = sorted(move.resources)
        reservation = {
            "schema_version": "1",
            "plan_version": "0.1.0",
            "device_id": mover,
            "timestamp": state["timestamp"],
            "kind": "workcell.transfer.started",
            "source": "platform",
            "action_id": action,
            "event_id": event_id,
            "run_id": self.run_id,
            "sequence": self.sequence,
            "plate_id": plate,
            "payload": {"from": source, "to": destination, "mover": mover, "state": state},
        }
        emit_event(
            "workcell.transfer.started",
            action_id=action,
            device_id=mover,
            plate_id=plate,
            payload={"mover": mover, "reserved": sorted(move.resources)},
        )
        try:
            if mover == "robot":
                receipt = await robot.transfer_plate(self.devices[mover], reservation, profile=5, grip_speed=50.0)
                for key, value in (("plate", plate), ("from", source), ("to", destination)):
                    require(receipt, key, value)
                at = receipt["at"]
            else:
                if mover == "stx":
                    loading = source == "STX_TRANSFER"
                    slot = destination if loading else source
                    cassette, level = slot.removeprefix("STX_C").split("_L")
                    operation = stx.load_slot if loading else stx.unload_slot
                    await operation(self.devices[mover], int(cassette), int(level))
                else:
                    loading = source == "VSPIN_LOADER"
                    bucket = int((destination if loading else source).rsplit("_", 1)[1])
                    operation = vspin.load_bucket if loading else vspin.unload_bucket
                    await operation(self.devices[mover], bucket)
                at = now().isoformat()
        except (Exception, asyncio.CancelledError):
            self.locations[plate] = None
            emit_event(
                "workcell.transfer.uncertain",
                action_id=action,
                device_id=mover,
                plate_id=plate,
                payload={"requires_reconciliation": True},
            )
            raise
        self.locations[plate] = destination
        self.resources[EMPTY] = sorted((set(self.resources[EMPTY]) - {destination}) | {source})
        if mover == "robot":
            self.resources["robot.pose"] = f"SAFE_{move.stations[1]}"
        entry = {"plate": plate, "from": source, "to": destination, "at": at}
        self.history.append(entry)
        emit_event(
            "workcell.transfer.completed",
            action_id=action,
            device_id=mover,
            plate_id=plate,
            timestamp=at,
            payload={
                "from": source,
                "to": destination,
                "mover": mover,
                "plate_locations": dict(self.locations),
                "resources": {"robot.pose": self.resources["robot.pose"]} if mover == "robot" else {},
            },
        )

    async def store_sample(self, action: str) -> None:
        await self.carrier(True, action + "-extend")
        await self.move("P1", "STX_TRANSFER")
        await self.move("P1", "STX_C1_L1", "stx")
        await self.carrier(False, action + "-retract")
