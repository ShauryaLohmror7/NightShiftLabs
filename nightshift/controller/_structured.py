"""Public wire fields emitted by the reviewed instrument and robot helpers."""

import json
import re
from datetime import UTC, datetime

from shared.devices import DEVICE_SETS
from shared.steps.robot.routing import LOCATIONS, SAFE_POSES

from nightshift.capabilities._fixtures import DEVICES

from ._public_fields import CREDENTIAL_NAME, SECRET, WELL, finite_number

PREFIX = "NIGHTSHIFT_EVENT "
LOG_PREFIXES = (
    "OPERATOR ACTION REQUIRED: ",
    "RESULT ",
    "WASH_READINGS ",
    "OPERATOR_BARCODE ",
    "Hello, ",
    "UniteLabs SDK: ",
)
OPERATIONS = {
    "reader": {"extend carrier", "retract carrier", "read absorbance"},
    "bioshake": {"secure clamp", "timed shake", "release clamp"},
    "vspin": {
        "initialize centrifuge and Access2",
        "load bucket from Access2 stage",
        "unload bucket onto Access2 stage",
        "home rotor",
        "spin balanced buckets",
    },
    "hettich": {
        "expose rotor position",
        "close rotor door",
        "acknowledge rotor cycle limit",
        "configure and spin to standstill",
        "prewarm and observe temperature",
    },
    "stx": {"initialize incubator", "set CO2", "load incubator slot", "unload incubator slot"},
    "robot": {"home PF400", "transfer plate"},
}
RESOURCES = {
    "reader.carrier": ("extended", "retracted"),
    "bioshake.clamp": ("secured", "released"),
    "robot.homed": (True,),
    "robot.pose": SAFE_POSES,
}
OPERATING = {"instrument.operation.started", "instrument.operation.completed", "instrument.operation.interrupted"}
MOVEMENT = {"plate.location.observed", "plate.location.uncertain"}
KINDS = OPERATING | MOVEMENT | {"instrument.measurement", "workcell.resources.observed"}


def safe_id(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", value)
        and not (SECRET.search(value) or CREDENTIAL_NAME.search(value))
    )


def timestamp(value):
    if isinstance(value, str):
        try:
            date = datetime.fromisoformat(value)
            if date.utcoffset() is not None:
                return date.astimezone(UTC).isoformat().replace("+00:00", "Z")
        except (ValueError, OverflowError):
            pass
    return None


def parse(message):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    try:
        return json.loads(message[len(PREFIX) :], object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return None


def observation(record, device_set):
    """Return a scoped projection, or None when a required observation cannot be substantiated."""
    if not isinstance(record, dict) or not isinstance(record.get("kind"), str) or record["kind"] not in KINDS:
        return None
    kind, p = record["kind"], record.get("payload")
    device = record.get("device_id")
    suffix = DEVICE_SETS.get(device_set)
    instrument = next((name for name, (base, _) in DEVICES.items() if device == f"{base} - {suffix}"), None)
    when = timestamp(record.get("timestamp"))
    if not suffix or not instrument or not when or not isinstance(p, dict):
        return None
    out = {"kind": kind, "timestamp": when, "device_id": device}
    for key in ("action_id", "plate_id"):
        if record.get(key) is not None:
            if not safe_id(record[key]):
                return None
            out[key] = record[key]
    payload = {}
    if kind in OPERATING:
        if not isinstance(p.get("operation"), str) or p["operation"] not in OPERATIONS[instrument]:
            return None
        payload["operation"] = p["operation"]
        if kind != "instrument.operation.started":
            duration = p.get("duration_s")
            if not finite_number(duration) or duration < 0:
                return None
            payload["duration_s"] = duration
        error = p.get("error_type")
        if (
            kind == "instrument.operation.interrupted"
            and safe_id(error)
            and re.fullmatch(r"[A-Za-z_]\w*(?:Error|Exception|Interrupt)", error)
        ):
            payload["error_type"] = error
    elif kind == "workcell.resources.observed":
        if not isinstance(p.get("resources"), dict):
            return None
        states = {
            k: v
            for k, v in p["resources"].items()
            if k in RESOURCES
            and k.startswith(instrument + ".")
            and any(type(v) is type(allowed) and v == allowed for allowed in RESOURCES[k])
        }
        if not states:
            return None
        payload["resources"] = states
    elif kind in MOVEMENT:
        if instrument != "robot" or not out.get("plate_id") or not out.get("action_id"):
            return None
        if not all(isinstance(p.get(k), str) and p[k] in LOCATIONS for k in ("from", "to")) or p["from"] == p["to"]:
            return None
        payload.update({"from": p["from"], "to": p["to"]})
        if kind == "plate.location.observed":
            if p.get("mover") != "robot":
                return None
            payload["mover"] = p["mover"]
    else:
        at, wells = timestamp(p.get("read_started_at")), p.get("readings")
        if (
            instrument != "reader"
            or not at
            or not finite_number(p.get("wavelength_nm"))
            or not isinstance(wells, dict)
            or not wells
            or not all(WELL.fullmatch(k) and finite_number(v) for k, v in wells.items())
        ):
            return None
        payload.update(read_started_at=at, wavelength_nm=p["wavelength_nm"], readings=wells)
    return {**out, "payload": payload}
