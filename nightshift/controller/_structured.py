"""Public wire fields emitted by the reviewed instrument and robot helpers."""

import json
import re
from datetime import UTC, datetime
from uuid import UUID

from shared.devices import DEVICE_SETS

from nightshift.capabilities._fixtures import DEVICES
from nightshift.midnight.science import QC_KINDS, SLUG as MIDNIGHT, qc_observation

from . import _manual_read as manual
from . import _workflow_records as wf
from ._public_fields import CREDENTIAL_NAME, SECRET, finite_number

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
OPERATING = {"instrument.operation.started", "instrument.operation.completed", "instrument.operation.interrupted"}
MOVEMENT = {"plate.location.observed", "plate.location.uncertain"}
KINDS = (
    set(manual.PREFIXES.values())
    | wf.KINDS | QC_KINDS
    | OPERATING
    | MOVEMENT
    | {"instrument.measurement", "workcell.resources.observed"}
)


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


def parse(message, prefix=PREFIX):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    try:
        return json.loads(message[len(prefix) :], object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return None


def _service_uuid(device):
    try:
        return isinstance(device, str) and str(UUID(device)) == device.lower()
    except ValueError:
        return False


def service_roles(records, slug):
    """In Bench, these reviewed helper completions follow check_device AND the model-specific connector check."""
    roles = {}
    if slug != "w05-lights-out":
        return roles
    for r in records:
        if not isinstance(r, dict) or r.get("kind") != "instrument.operation.completed":
            continue
        device, payload = r.get("device_id"), r.get("payload")
        if not _service_uuid(device) or not isinstance(payload, dict) or not timestamp(r.get("timestamp")):
            continue
        duration, operation = payload.get("duration_s"), payload.get("operation")
        if not finite_number(duration) or duration < 0 or not isinstance(operation, str):
            continue
        for role, commands in OPERATIONS.items():
            if operation in commands:
                roles.setdefault(device, set()).add(role)
    return {k: next(iter(v)) for k, v in roles.items() if len(v) == 1}


def log_record(message, at, slug):
    if not isinstance(message, str):
        return None
    if message.startswith(PREFIX):
        row = parse(message)
        if (
            isinstance(row, dict)
            and isinstance(row.get("kind"), str)
            and (row["kind"] in wf.CURVE_LOGS.values() or row["kind"] in manual.PREFIXES.values())
        ):
            return None  # The curve package emits these through dedicated, labeled log prefixes only.
        return row
    if slug == manual.SLUG:
        for prefix, kind in manual.PREFIXES.items():
            if message.startswith(prefix):
                payload = parse(message, prefix)
                if isinstance(payload, dict):
                    clock = "answered_at" if kind == manual.OPERATOR else "at"
                    return {"kind": kind, "timestamp": payload.get(clock), "payload": payload}
    if slug == "w04-standard-curve":
        for prefix, kind in wf.CURVE_LOGS.items():
            if message.startswith(prefix):
                return {"kind": kind, "timestamp": at, "payload": parse(message, prefix)}
    return None


def observation(record, device_set, slug=None, bindings=None):
    """Project a scoped observation, ignoring untrusted envelope identity and unreviewed payload fields."""
    try:
        return _observation(record, device_set, slug, bindings or {})
    except (wf.InvalidRecord, KeyError, TypeError):
        return None


def _observation(record, device_set, slug, bindings):
    def ident(value):
        wf.check(safe_id(value))
        return value

    def utc(value):
        return wf.check(timestamp(value))

    wf.check(isinstance(record, dict))
    kind, p = wf.member(record["kind"], KINDS), record["payload"]
    wf.check(isinstance(p, dict))
    suffix = DEVICE_SETS[device_set]
    if kind in QC_KINDS:
        wf.check(slug == MIDNIGHT)
        try:
            observation = qc_observation(record,kind)
        except (ValueError, KeyError, TypeError, OverflowError):
            raise wf.InvalidRecord() from None
        observation["timestamp"] = utc(observation["timestamp"])
        return observation
    if kind in manual.PREFIXES.values():
        wf.check(slug == manual.SLUG and all(record.get(k) is None for k in ("device_id", "action_id", "plate_id")))
        public = wf.check(manual.project(kind, p, timestamp))
        when = utc(public["at"] if kind == manual.CARRIER else public["answered_at"])
        wf.check(when == utc(record["timestamp"]))
        return {"kind": kind, "timestamp": when, "payload": public}
    device = record.get("device_id")
    role = next((name for name, (base, _) in DEVICES.items() if device == f"{base} - {suffix}"), None)
    if (
        not role
        and slug == "w07-kinetic-read"
        and device in DEVICES
        and kind in wf.KINDS | {"workcell.resources.observed"}
    ):
        role = device  # Cell emits its scoped logical device key; retain that exact identifier.
    if not role and slug == "w05-lights-out":
        role = bindings.get(device)
    if kind in wf.KINDS:
        wf.check(kind in wf.BY_WORKFLOW.get(slug, ()))
    anonymous = {
        MIDNIGHT: wf.INVENTORIES,
        "w05-lights-out": {"operator.setup.confirmed"},
        "w07-kinetic-read": {"workcell.inventory.confirmed"},
        "w08-five-plates": {"workcell.inventory.confirmed", "connection.stale"},
        "w04-standard-curve": set(wf.CURVE_LOGS.values()),
    }
    if kind in anonymous.get(slug, ()):
        wf.check(device is None)
    else:
        wf.check(role)
    when = utc(record["timestamp"])
    out = {"kind": kind, "timestamp": when}
    if role:
        out["device_id"] = device
    for key in ("action_id", "plate_id"):
        if record.get(key) is not None:
            out[key] = ident(record[key])
    plate = out.get("plate_id")
    if kind == wf.SPIN_KIND:
        wf.check(role == "hettich" and out.get("action_id") == "spin-down" and plate is None)
        payload = wf.hettich_receipt(p, record["timestamp"], utc)
    elif kind in OPERATING:
        payload = {"operation": wf.member(p["operation"], OPERATIONS[role])}
        if kind != "instrument.operation.started":
            duration = wf.number(p["duration_s"])
            wf.check(duration >= 0)
            payload["duration_s"] = duration
        error = p.get("error_type")
        if (
            kind == "instrument.operation.interrupted"
            and safe_id(error)
            and re.fullmatch(r"[A-Za-z_]\w*(?:Error|Exception|Interrupt)", error)
        ):
            payload["error_type"] = error
    elif kind == "workcell.resources.observed":
        payload = {"resources": wf.check(wf.resources(p["resources"], role, utc))}
    elif kind in MOVEMENT:
        wf.check(plate and out.get("action_id"))
        payload = wf.route(p, role)
        if kind.endswith(".uncertain"):
            del payload["mover"]
        else:
            wf.check(p["mover"] == role)
    elif kind == "instrument.measurement":
        wf.check(role == "reader")
        payload = {
            "read_started_at": utc(p["read_started_at"]),
            "wavelength_nm": wf.number(p["wavelength_nm"]),
            "readings": wf.readings(p["readings"]),
        }
    elif kind in wf.TRANSFERS:
        wf.check(out.get("action_id"))
        payload = wf.transfer(kind, p, role, plate, utc, when, slug)
    elif kind in wf.INVENTORIES:
        payload = wf.inventory(kind, p, ident, utc)
    else:
        payload = wf.phase(kind, p, role, plate, ident, utc)
    return {**out, "payload": payload}
