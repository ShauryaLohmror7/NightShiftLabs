"""Workcell transfer rules from DEVICES.md, shared by Guardian and the deployed robot step."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Never

STATIONS = {
    "IN_1": "PLATE STAND - {suffix} - IN_1",
    "IN_2": "PLATE STAND - {suffix} - IN_2",
    "OUT_1": "PLATE STAND - {suffix} - OUT_1",
    "OUT_2": "PLATE STAND - {suffix} - OUT_2",
    "BIOSHAKE": "BIOSHAKE 3000-T ELM - {suffix}",
    "READER": "INFINITE 200 PRO - {suffix} - CARRIER",
    "VSPIN_LOADER": "MICROPLATE CENTRIFUGE - {suffix} - ACCESS2 STAGE",
    "HETTICH": "SBS 300 ROBOTIC - {suffix} - ROTOR DOOR",
    "STX_TRANSFER": "STX110-HCBT - {suffix} - TRANSFER STATION",
}
KINDS = ("SAFE", "TRANSITION", "APPROACH", "NEST")
HETTICH = {"HETTICH_POSITION_1": 1, "HETTICH_POSITION_2": 2}
BUCKETS = {"VSPIN_BUCKET_1", "VSPIN_BUCKET_2"}
SLOTS = {f"STX_C{cassette}_L{level}" for cassette in range(1, 6) for level in range(1, 23)}
LOCATIONS = (STATIONS.keys() - {"HETTICH"}) | HETTICH.keys() | BUCKETS | SLOTS
EMPTY = "workcell.empty_locations"
CLAIMS = "workcell.claims"
BARCODES = "plate_barcodes"
SAFE_POSES = {"HOME", *(f"SAFE_{station}" for station in STATIONS)}


class TransferError(ValueError):
    """Provide the failed guard to the planner and Guardian."""

    def __init__(self, field: str, expected: object, actual: object):
        self.field, self.expected, self.actual = field, expected, actual
        super().__init__(f"{field} requires {expected!r}, observed {actual!r}")


def reject(field: str, expected: object, actual: object) -> Never:
    raise TransferError(field, expected, actual)


def inventory(placements: Iterable[tuple[str, str | None]], empty: Iterable[str]) -> dict[str, str | None]:
    """Build a plate map from observations, checking duplicates before conversion to a dict."""
    plates = {}
    seen = set()
    for plate, location in placements:
        if not isinstance(plate, str) or not plate.strip() or plate in plates:
            reject("plate identity", "unique nonblank identifier", plate)
        if location is not None:
            if not isinstance(location, str) or location not in LOCATIONS or location in seen:
                reject("occupancy", "unique documented position", location)
            seen.add(location)
        plates[plate] = location
    for location in empty:
        if not isinstance(location, str) or location not in LOCATIONS or location in seen:
            reject(EMPTY, "unique documented, unoccupied position", location)
        seen.add(location)
    return plates


def validate_barcodes(plates: Mapping, codes: object) -> None:
    """Bind optional operator-scanned barcodes one-to-one to known plate identities."""
    if not isinstance(codes, dict):
        reject(BARCODES, "plate ID to barcode mapping", codes)
    seen = set()
    for plate, code in codes.items():
        if plate not in plates or not isinstance(code, str) or not code.strip() or code in seen:
            reject(BARCODES, "unique barcode for a known plate", {plate: code})
        seen.add(code)


@dataclass(frozen=True)
class Transfer:
    plate: str
    source: str
    destination: str
    mover: str = "robot"

    @property
    def stations(self) -> tuple[str, str]:
        def station(location: str) -> str:
            return "HETTICH" if location in HETTICH else location

        return station(self.source), station(self.destination)

    @property
    def resources(self) -> set[str]:
        ports = {
            "HETTICH": "hettich",
            "STX_TRANSFER": "stx",
            "VSPIN_LOADER": "vspin",
            "BIOSHAKE": "bioshake",
            "READER": "reader",
        }
        return {self.mover, self.source, self.destination} | {ports[s] for s in self.stations if s in ports}


def require(states: Mapping, field: str, expected: object) -> None:
    actual = states.get(field)
    if type(actual) is not type(expected) or actual != expected:
        reject(field, expected, actual)


def validate_move(move: Transfer, connection: str, plates: Mapping, states: Mapping) -> None:
    """Fail closed on stale evidence, absent clearance, impossible routes or active claims."""
    if connection != "connected":
        reject("connection", "connected", connection)
    empty = states.get(EMPTY)
    if not isinstance(empty, (list, tuple)):
        reject(EMPTY, "observed empty locations", empty)
    inventory(plates.items(), empty)
    validate_barcodes(plates, states.get(BARCODES, {}))
    if move.source not in LOCATIONS or move.destination not in LOCATIONS or move.source == move.destination:
        reject("route", "distinct documented positions", [move.source, move.destination])
    require(plates, move.plate, move.source)
    if move.destination not in empty:
        reject("destination", "observed empty", move.destination)
    claims = states.get(CLAIMS, [])
    if not isinstance(claims, list) or not all(isinstance(item, str) for item in claims):
        reject(CLAIMS, "list of reserved resources", claims)
    conflict = move.resources.intersection(claims)
    if conflict:
        reject(CLAIMS, "available resources", sorted(conflict))
    endpoints = {move.source, move.destination}
    if move.mover == "robot":
        if not all(s in STATIONS for s in move.stations) or len(set(move.stations)) != 2:
            reject("robot route", "two distinct accessible nests", sorted(endpoints))
        require(states, "robot.homed", True)
        require(states, "robot.gripper", "empty")
        pose = states.get("robot.pose")
        if not isinstance(pose, str) or pose not in SAFE_POSES:
            reject("robot.pose", "HOME or observed SAFE station", pose)
    elif move.mover == "vspin" and "VSPIN_LOADER" in endpoints and endpoints & BUCKETS:
        require(states, "vspin.initialized", True)
    elif move.mover == "stx" and "STX_TRANSFER" in endpoints and endpoints & SLOTS:
        require(states, "stx.initialized", True)
    else:
        reject("mover", "documented mechanism for this route", move.mover)
    if "READER" in endpoints:
        require(states, "reader.carrier", "extended")
    if "BIOSHAKE" in endpoints:
        require(states, "bioshake.clamp", "released")
        require(states, "bioshake.idle", True)
    if "HETTICH" in move.stations:
        position = next(HETTICH[p] for p in endpoints if p in HETTICH)
        require(states, "hettich.standstill", True)
        require(states, "hettich.position", position)
        require(states, "hettich.door", "open")
    if "STX_TRANSFER" in endpoints:
        require(states, "stx.handler", "idle")
    if "VSPIN_LOADER" in endpoints:
        require(states, "vspin.loader", "idle")
        if move.mover == "vspin":
            require(states, "vspin.standstill", True)
