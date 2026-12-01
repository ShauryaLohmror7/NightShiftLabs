"""Serializable checkpoints for the exclusive workcell run; only shared/ is bundled."""

import json
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from shared.devices import DEVICE_SETS, check_device, current_device_set
from shared.steps.robot.routing import BARCODES, CLAIMS, EMPTY, Transfer, inventory
from unitelabs.sdk import get_logger

DEVICES = {
    "robot": "PF400 750 mm, extended reach, on rail",
    "bioshake": "BioShake 3000-T elm",
    "vspin": "Microplate Centrifuge",
    "reader": "Infinite 200 Pro",
}
LOADER = "VSPIN_LOADER"
BUCKET_1 = "VSPIN_BUCKET_1"
BUCKET_2 = "VSPIN_BUCKET_2"


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def device(role: str) -> str:
    return f"{DEVICES[role]} - {DEVICE_SETS[current_device_set()]}"


class Bench(BaseModel):
    run_id: str
    barcode: str
    service_ids: dict[str, str]
    connection: str = "connected"
    locations: dict[str, str | None]
    resources: dict
    evidence_ids: list[str] = Field(default_factory=list)
    history: list[dict[str, str]] = Field(default_factory=list)

    @classmethod
    def from_setup(cls, run_id: str, barcode: str):
        empty = ["BIOSHAKE", "READER", LOADER, BUCKET_1, BUCKET_2, "OUT_1", "OUT_2"]
        plates = inventory((("P1", "IN_1"), ("CW", "IN_2")), empty)
        return cls(
            run_id=run_id,
            barcode=barcode,
            locations=plates,
            service_ids={role: check_device(device(role)) for role in DEVICES},
            resources={
                EMPTY: empty,
                BARCODES: {"P1": barcode},
                "balanced_pairs": [["P1", "CW"]],
                "robot.pose": "SAFE_IN_1",
                "robot.gripper": "empty",
                "bioshake.idle": True,
            },
        )

    def record(
        self,
        kind: str,
        action: str,
        payload: dict,
        *,
        role: str | None = None,
        plate: str | None = None,
        at: str | None = None,
    ) -> dict:
        record = {
            "event_id": f"{self.run_id}/{action}/{kind}",
            "kind": kind,
            "action_id": action,
            "timestamp": at or utc_now(),
            "payload": payload,
        }
        if role:
            record["device_id"] = self.service_ids[role]
        if plate:
            record["plate_id"] = plate
        get_logger().info("NIGHTSHIFT_EVENT " + json.dumps(record, allow_nan=False))
        self.evidence_ids.append(record["event_id"])
        return record

    def observe(self, action: str, role: str, resources: dict) -> None:
        self.resources.update(resources)
        self.record("workcell.resources.observed", action, {"resources": resources}, role=role)

    def snapshot(self, at: str, claims=()) -> dict:
        return {
            "timestamp": at,
            "source": "platform",
            "connection": self.connection,
            "plate_locations": self.locations.copy(),
            "resource_states": {**self.resources, CLAIMS: sorted(claims)},
            "evidence_ids": list(self.evidence_ids),
        }

    def complete(self, move: Transfer, receipt: dict[str, str]) -> None:
        self.locations[move.plate] = move.destination
        self.resources[EMPTY] = sorted((set(self.resources[EMPTY]) - {move.destination}) | {move.source})
        if move.mover == "robot":
            self.resources["robot.pose"] = f"SAFE_{move.stations[1]}"
        self.history.append(receipt)
