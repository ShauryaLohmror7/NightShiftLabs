"""Public fields of the reviewed workflow-phase log emitters."""

import re
from datetime import datetime

from nightshift.midnight.science import SLUG as MIDNIGHT
from shared.steps.robot.routing import BUCKETS, HETTICH, LOCATIONS, SAFE_POSES, SLOTS, STATIONS

from ._public_fields import WELL, finite_number

TRANSFERS = {"workcell.transfer.started", "workcell.transfer.completed", "workcell.transfer.uncertain"}
INVENTORIES = {"operator.setup.confirmed", "workcell.inventory.confirmed", "workcell.inventory.completed"}
CURVE_LOGS = {
    "CURVE_READ ": "curve.read",
    "CURVE_WAIT ": "curve.wait",
    "CURVE_MIX ": "curve.mix",
    "CURVE_AGREEMENT ": "curve.agreement",
    "OPERATOR_READ_CHOICE ": "curve.operator_choice",
}
# Role-only and device-free events are meaningful within the workflow that emitted them.
BENCH = "w05-lights-out"
KINETIC = "w07-kinetic-read"
FIVE = "w08-five-plates"
CURVE = "w04-standard-curve"
SPIN_KIND = "hettich.spin.completed"
BY_WORKFLOW = {
    MIDNIGHT: TRANSFERS | INVENTORIES | {"device.operation.completed"},
    "w03-spin-down": {SPIN_KIND},
    CURVE: set(CURVE_LOGS.values()),
    BENCH: TRANSFERS
    | {"operator.setup.confirmed", "device.shake.completed", "device.spin.completed", "device.read.completed"},
    KINETIC: TRANSFERS
    | {
        "workcell.inventory.confirmed",
        "workcell.inventory.completed",
        "device.operation.completed",
        "measurement.observed",
        "temperature.observed",
        "timing.observed",
        "timing.missed",
    },
    FIVE: TRANSFERS
    | {
        "workcell.inventory.confirmed",
        "plate.read.observed",
        "plate.spin.observed",
        "connection.stale",
        "instrument.temperature.observed",
    },
}

KINDS = set().union(*BY_WORKFLOW.values())


class InvalidRecord(ValueError):
    pass


def check(ok):
    if not ok:
        raise InvalidRecord
    return ok


def number(v):
    check(finite_number(v))
    return v


def boolean(v):
    check(type(v) is bool)
    return v


def member(v, values):
    check(isinstance(v, str) and v in values)
    return v


def readings(v):
    check(isinstance(v, dict) and v and all(isinstance(k, str) and WELL.fullmatch(k) for k in v))
    return {k: number(x) for k, x in v.items()}


def times(p, start, end, utc):
    a, b = utc(p[start]), utc(p[end])
    check(datetime.fromisoformat(a) <= datetime.fromisoformat(b))
    return {start: a, end: b}


def route(p, mover):
    a, b = (member(p[k], LOCATIONS) for k in ("from", "to"))
    check(a != b)
    ends = {a, b}
    if mover == "vspin":
        check("VSPIN_LOADER" in ends and ends & BUCKETS)
    elif mover == "stx":
        check("STX_TRANSFER" in ends and ends & SLOTS)
    else:
        check(mover == "robot" and not ends & (BUCKETS | SLOTS) and not ends <= HETTICH.keys())
    return {"from": a, "to": b, "mover": mover}


def locations(v, ident):
    check(isinstance(v, dict) and v)
    out = {ident(k): member(x, LOCATIONS) if x is not None else None for k, x in v.items()}
    known = [x for x in out.values() if x is not None]
    check(len(known) == len(set(known)))
    return out


def resources(v, role, utc):
    check(isinstance(v, dict))
    enums = {
        "robot.pose": SAFE_POSES,
        "robot.gripper": {"empty"},
        "reader.carrier": {"extended", "retracted"},
        "bioshake.clamp": {"secured", "released"},
        "vspin.loader": {"idle"},
        "stx.handler": {"idle"},
        "hettich.door": {"open", "closed"},
    }
    flags = {
        "robot.homed",
        "hettich.standstill",
        "vspin.initialized",
        "vspin.homed",
        "vspin.standstill",
        "stx.initialized",
        "bioshake.idle",
    }
    out = {}
    for k, x in v.items():
        if role and not k.startswith(role + "."):
            continue
        if k in enums:
            out[k] = member(x, enums[k])
        elif k in flags:
            out[k] = boolean(x)
        elif k == "hettich.position":
            check(type(x) is int and x in (1, 2))
            out[k] = x
        elif k in ("hettich.temperature_celsius", "stx.target_co2_percent"):
            out[k] = number(x)
        elif k == "hettich.temperature_at":
            out[k] = utc(x)
    return out


def transfer(kind, p, role, plate, utc, when, slug):
    check(role in ("robot", "stx", "vspin") and plate and p.get("plate", plate) == plate)
    check(p.get("mover", role) == role)
    if kind.endswith(".uncertain"):
        if "plate_locations" in p:
            check(isinstance(p["plate_locations"], dict) and p["plate_locations"][plate] is None)
        out = route(p, role) if "from" in p or "to" in p else {}
        if "plate_locations" in p:
            out["plate_locations"] = {plate: None}
        if slug == KINETIC:
            check(p.get("requires_reconciliation") is True)
        if slug == FIVE:
            check("plate_locations" in p)
        if "requires_reconciliation" in p:
            check(p["requires_reconciliation"] is True)
            out["requires_reconciliation"] = True
        return out
    if kind.endswith(".started"):
        check(p.get("mover") == role)
        out = route(p, role) if "from" in p or "to" in p else {"mover": role}
        if "reserved" in p:
            out["reserved"] = claims(p["reserved"])
        return out
    out = route(p, member(p["mover"], {role}))
    if (
        isinstance(p.get("plate_locations"), dict)
        and plate in p["plate_locations"]
        and p["plate_locations"][plate] is None
    ):
        # Explicit unknown is not a placement, even on a nominal completion.
        return {**out, "plate_locations": {plate: None}}
    if slug in (BENCH, FIVE, MIDNIGHT):
        check("receipt" in p)
    if slug in (KINETIC, FIVE, MIDNIGHT):
        check("plate_locations" in p)
    if "receipt" in p:
        receipt = p["receipt"]
        check(
            isinstance(receipt, dict)
            and receipt["plate"] == plate
            and all(receipt[k] == out[k] for k in ("from", "to"))
        )
        at = utc(receipt["at"])
        check(datetime.fromisoformat(at) <= datetime.fromisoformat(when))
        out["receipt"] = {"plate": plate, "from": out["from"], "to": out["to"], "at": at}
    if "plate_locations" in p:
        # Only the moving plate is newly observed. The rest is carried-over inventory.
        check(isinstance(p["plate_locations"], dict) and p["plate_locations"][plate] == out["to"])
        out["plate_locations"] = {plate: out["to"]}
    if "resources" in p:
        out["resources"] = resources(p["resources"], role, utc)
    return out


def claims(v):
    check(isinstance(v, list))
    return [
        member(k, LOCATIONS | STATIONS.keys() | {"reader", "bioshake", "stx", "hettich", "robot", "vspin"}) for k in v
    ]


def inventory(kind, p, ident, utc):
    key = "placements" if kind == "operator.setup.confirmed" else "plate_locations"
    locs = locations(p[key], ident)
    out = {key: locs}
    if "barcode" in p:
        out["barcode"] = ident(p["barcode"])
    if "plate_barcodes" in p:
        codes = p["plate_barcodes"]
        check(isinstance(codes, dict) and codes.keys() <= locs.keys())
        out["plate_barcodes"] = {k: ident(v) for k, v in codes.items()}
    if "balanced_pair" in p:
        pair = p["balanced_pair"]
        check(isinstance(pair, list) and len(pair) == 2 and all(ident(v) in locs for v in pair) and pair[0] != pair[1])
        out["balanced_pair"] = pair
    for key in ("resources", "resource_states"):
        if key not in p:
            continue
        raw = p[key]
        out[key] = resources(raw, None, utc)
        if "workcell.empty_locations" in raw:
            empty = raw["workcell.empty_locations"]
            check(isinstance(empty, list) and all(member(x, LOCATIONS) for x in empty))
            check(len(set(empty)) == len(empty) and not set(empty).intersection(locs.values()))
            out[key]["workcell.empty_locations"] = list(empty)
        if "balanced_pairs" in raw:
            pairs = raw["balanced_pairs"]
            check(isinstance(pairs, list))
            for pair in pairs:
                check(
                    isinstance(pair, list)
                    and len(pair) == 2
                    and all(ident(v) in locs for v in pair)
                    and pair[0] != pair[1]
                )
            out[key]["balanced_pairs"] = pairs
    return out


def hettich_receipt(payload, timestamp, utc):
    """Project actual rotor.update arguments and the returned start/ack sequence."""

    def source_time(value):
        check(
            isinstance(value, str)
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:\+00:00|Z)", value)
        )
        utc(value)
        return datetime.fromisoformat(value)

    raw = payload["attempts"]
    check(isinstance(raw, list) and len(raw) in (1, 2))
    outcomes = ("standstill",) if len(raw) == 1 else ("MaxCyclesPassedError", "standstill")
    attempts = []
    intervals = []
    for attempt, outcome in zip(raw, outcomes, strict=True):
        check(isinstance(attempt, dict) and attempt["outcome"] == outcome)
        start, end = attempt["started_at"], attempt["ended_at"]
        bounds = source_time(start), source_time(end)
        check(bounds[0] <= bounds[1])
        intervals.append(bounds)
        settings = attempt["settings"]
        check(isinstance(settings, dict))
        sent = {}
        for field in (
            "rcf_mode",
            "target_rcf",
            "target_speed",
            "radius",
            "runtime",
            "ramp",
            "brake",
            "brake_cutoff_speed",
            "time_at_speed",
        ):
            value = settings[field]
            check(type(value) is (bool if field in ("rcf_mode", "time_at_speed") else int))
            sent[field] = value
        attempts.append({"started_at": start, "ended_at": end, "settings": sent, "outcome": attempt["outcome"]})
    check(source_time(timestamp) == intervals[-1][1])
    ack = payload["acknowledgement"]
    if len(attempts) == 1:
        check(ack is None)
    else:
        check(isinstance(ack, dict) and ack["outcome"] == "returned")
        check(intervals[0][1] <= source_time(ack["at"]) <= intervals[1][0])
        ack = {"outcome": ack["outcome"], "at": ack["at"]}
    return {"attempts": attempts, "acknowledgement": ack}


def spin_settings(v):
    check(isinstance(v, dict))
    keys = {
        "rcf",
        "target_rcf",
        "target_speed",
        "radius",
        "runtime_s",
        "runtime",
        "ramp",
        "brake",
        "brake_cutoff_speed",
    }
    out = {k: number(v[k]) for k in v.keys() & keys}
    out.update({k: boolean(v[k]) for k in v.keys() & {"time_at_speed", "rcf_mode"}})
    check(out)
    return out


def phase(kind, p, role, plate, ident, utc):
    if kind in {"plate.read.observed", "device.read.completed", "measurement.observed", "curve.read"}:
        check(role == "reader" or kind == "curve.read")
        key = "at" if kind in {"plate.read.observed", "curve.read"} else "started_at"
        out = {key: utc(p[key]), "readings": readings(p["readings"]), "wavelength_nm": number(p["wavelength_nm"])}
        if kind == "plate.read.observed":
            check(plate)
            out["read"] = member(p["read"], {"read_1", "read_2"})
        if kind == "curve.read":
            out.update(read=member(p["read"], {"A", "B"}), plate=ident(p["plate"]))
        return out
    if kind == "curve.wait":
        return {"elapsed_s": number(p["elapsed_s"]), "plate": ident(p["plate"])}
    if kind == "curve.agreement":
        pct = p["read_difference_pct"]
        return {"plate": ident(p["plate"]), "read_difference_pct": None if pct is None else number(pct)}
    if kind == "curve.operator_choice":
        return {"plate": ident(p["plate"]), "read": member(p["read"], {"A", "B"})}
    if kind.startswith("timing."):
        check(role == "reader")
        out = {"target": utc(p["target"]), "read_started": boolean(p["read_started"])}
        if out["read_started"]:
            out["offset_s"] = number(p["offset_s"])
        else:
            check(kind == "timing.missed" and "offset_s" not in p)
        return out
    if kind == "temperature.observed":
        check(role == "hettich")
        return {"celsius": number(p["celsius"])}
    if kind == "instrument.temperature.observed":
        check(role == "hettich")
        out = times(p, "started_at", "reached_at", utc)
        samples = p["temperatures"]
        check(isinstance(samples, list) and samples)
        out["temperatures"] = [{"at": utc(s["at"]), "celsius": number(s["celsius"])} for s in samples]
        return out
    if kind == "connection.stale":
        check(p["requires_reconciliation"] is True)
        return {"requires_reconciliation": True, "resources": claims(p["resources"])}
    if role == "hettich" and kind == "device.operation.completed" and "reached_at" in p:
        return {**times(p, "started_at", "reached_at", utc), "target_celsius": number(p["target_celsius"])}
    check(
        kind == "curve.mix"
        or (kind == "device.operation.completed" and role in ("hettich", "vspin", "bioshake"))
        or (kind == "plate.spin.observed" and role in ("vspin", "hettich") and plate)
        or (kind == "device.shake.completed" and role == "bioshake")
        or (kind == "device.spin.completed" and role == "vspin")
    )
    out = times(p, "started_at", "ended_at", utc)
    if role == "hettich":
        out["settings"] = spin_settings(p["settings"])
    else:
        out["speed_rpm"] = number(p["speed_rpm"])
        for k in ("duration_s", "acceleration", "deceleration", "acceleration_s"):
            if k in p:
                out[k] = number(p[k])
    if kind == "plate.spin.observed":
        key, allowed = ("bucket", BUCKETS) if role == "vspin" else ("position", HETTICH)
        out.update({key: member(p[key], allowed), "partner": ident(p["partner"])})
    if kind == "device.spin.completed":
        out.update({k: ident(p[k]) for k in ("bucket_1", "bucket_2")})
    return out
