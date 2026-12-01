"""Interlocks on observed snapshots, also used to check a plan's causal projections."""

from collections import defaultdict
from itertools import combinations

from ._common import ancestors, decimal_number, exclusive, issue, same_test, source_span


STATE_EFFECTS = {
    "carrier_controller.extend": ("reader.carrier", "extended"),
    "carrier_controller.retract": ("reader.carrier", "retracted"),
    "clamp_controller.secure": ("bioshake.clamp", "secured"),
    "clamp_controller.release": ("bioshake.clamp", "released"),
    "door_controller.open": ("hettich.door", "open"),
    "door_controller.close": ("hettich.door", "closed"),
    "rotor_movement_controller.move_to": ("hettich.position", None),
    "configuration_service.leave_eco_mode": ("bioshake.eco_mode", False),
    "initialization_controller.initialize": ("stx.initialized", True),
    "device_service.initialize": ("vspin.initialized", True),
}

OCCUPANCY = {"READER", "BIOSHAKE", "STX_TRANSFER", "VSPIN_LOADER", "IN_1", "IN_2", "OUT_1", "OUT_2"}
SLOTS = {"hettich": ("HETTICH_POSITION_1", "HETTICH_POSITION_2"), "vspin": ("VSPIN_BUCKET_1", "VSPIN_BUCKET_2")}
DEVICE_DOC = "DEVICES.md"


def nest(place):
    return place in OCCUPANCY or place.startswith(("HETTICH_POSITION_", "VSPIN_BUCKET_", "STX_C"))


def move_of(action):
    move = action.expected_effects.get("plate_move")
    if (
        action.kind == "operator"
        and isinstance(move, dict)
        and all(isinstance(move.get(k), str) and move[k].strip() for k in ("plate", "from", "to"))
    ):
        return move
    return None


def writes(action):
    changes = {}
    if action.kind == "device" and action.operation in STATE_EFFECTS:
        key, value = STATE_EFFECTS[action.operation]
        changes["resource", key] = action.parameters.get("position") if value is None else value
    move = move_of(action)
    if move:
        changes["plate", move["plate"]] = move["to"]
    return changes


def observed_issues(action, state, limits, *, measured_balance=False, empty_reader=False, projected_ref=None):
    key, op = action.action_id, action.operation
    move = move_of(action)
    if action.kind != "device" and "plate_move" not in action.expected_effects:
        return
    ref = state.evidence_ids[-1] if state.evidence_ids else "LabState#evidence_ids"
    if state.connection != "connected" or not state.evidence_ids:
        yield issue(
            "state.observation",
            key,
            "connected snapshot with evidence",
            state.connection,
            ref,
            "Refresh the workcell snapshot and retain its evidence IDs.",
            "unknown",
        )
        return
    ref = projected_ref or ref
    states = state.resource_states
    plates = state.plate_locations
    occupied = defaultdict(list)
    for plate, place in plates.items():
        if place is not None and nest(place):
            occupied[place].append(plate)
    for place, ids in sorted(occupied.items()):
        if len(ids) > 1:
            yield issue(
                "location.duplicate",
                key,
                {"capacity": 1, "location": place},
                ids,
                ref,
                "Reconcile the plate identities before moving equipment.",
            )

    def needs(field, allowed):
        actual = states.get(field)
        if not any(type(actual) is type(x) and actual == x for x in allowed):
            yield issue(
                "state.interlock",
                key,
                {field: allowed},
                {field: actual},
                ref,
                "Confirm the current state and establish the required interlock before dispatch.",
                "unknown" if actual is None else "error",
            )

    def needs_plate(location):
        if not occupied[location]:
            yield issue(
                "location.required",
                key,
                {"occupied": location},
                dict(plates),
                ref,
                "Identify and confirm the plate at the station before dispatch.",
                "unknown" if not plates or None in plates.values() else "error",
            )

    if "plate_move" in action.expected_effects:
        if not move:
            yield issue(
                "location.move",
                key,
                "reviewed operator transfer with plate, from, to",
                action.expected_effects["plate_move"],
                DEVICE_DOC + "#the-workcell",
                "Use a reviewed transfer primitive with explicit source and destination.",
                "unknown",
            )
            return
        plate, old, new = (move[k] for k in ("plate", "from", "to"))
        if old == new or plates.get(plate) != old:
            yield issue(
                "location.source",
                key,
                {"plate": plate, "from": old, "to": new},
                plates.get(plate),
                ref,
                "Reconcile the source and destination of the transfer.",
                "unknown" if plates.get(plate) is None else "error",
            )
        if nest(new) and (occupied[new] or None in plates.values()):
            yield issue(
                "location.destination",
                key,
                {"empty": new},
                dict(plates),
                ref,
                "Confirm the destination nest is empty.",
                "error" if occupied[new] else "unknown",
            )
        for place in (old, new):
            if place == "READER":
                yield from needs("reader.carrier", ["extended"])
            elif place == "BIOSHAKE":
                yield from needs("bioshake.clamp", ["released", "open"])
            elif place in SLOTS["hettich"]:
                yield from needs("hettich.position", [SLOTS["hettich"].index(place) + 1])
                yield from needs("hettich.door", ["open"])
            elif place in SLOTS["vspin"] or place.startswith("STX_C"):
                yield issue(
                    "location.access",
                    key,
                    "transfer via device loader or transfer station",
                    place,
                    DEVICE_DOC,
                    "Use the device transfer command.",
                )
        return

    if op in ("carrier_controller.extend", "carrier_controller.retract"):
        yield from needs("reader.carrier", ["extended", "retracted"])
        if op == "carrier_controller.retract" and empty_reader and (occupied["READER"] or None in plates.values()):
            yield issue(
                "state.carrier.empty",
                key,
                "confirmed empty carrier",
                dict(plates),
                ref,
                "Confirm reader occupancy before retracting.",
                "unknown" if not occupied["READER"] else "error",
            )
    elif op == "measurement_controller.read_absorbance":
        yield from needs("reader.carrier", ["retracted"])
        yield from needs_plate("READER")
    elif op in ("shaker_controller.start_for_time", "shaker_controller.start"):
        yield from needs("bioshake.clamp", ["secured"])
        yield from needs("bioshake.idle", [True])
        yield from needs("bioshake.eco_mode", [False])
        yield from needs_plate("BIOSHAKE")
    elif op in ("clamp_controller.secure", "clamp_controller.release"):
        yield from needs("bioshake.idle", [True])
    elif op in ("door_controller.open", "rotor_movement_controller.move_to"):
        yield from needs("hettich.standstill", [True])
        if op == "door_controller.open":
            yield from needs("hettich.position", [1, 2])
    elif op == "centrifuge_controller.start":
        devices = sorted(set(action.resources).intersection(SLOTS))
        if len(devices) != 1:
            yield issue(
                "balance.device",
                key,
                sorted(SLOTS),
                devices,
                DEVICE_DOC,
                "Bind the spin to one reviewed centrifuge type.",
                "unknown",
            )
            return
        device = devices[0]
        if device == "hettich":
            yield from needs("hettich.door", ["closed"])
            yield from needs("hettich.standstill", [True])
        else:
            yield from needs("vspin.initialized", [True])
            yield from needs("vspin.homed", [True])
        left, right = SLOTS[device]
        for slot in (left, right):
            yield from needs_plate(slot)
        if len(occupied[left]) != 1 or len(occupied[right]) != 1:
            return
        pair = [occupied[left][0], occupied[right][0]]
        if measured_balance and not limits:
            yield issue(
                "balance.dependency",
                key,
                "completed source-bound balance check",
                None,
                "WorkflowPlan#actions",
                "Order the spin after its applicable weighing check.",
                "unknown",
            )
            return
        if limits:
            masses = states.get("plate_masses_g")
            measured = [decimal_number(masses.get(p)) for p in pair] if isinstance(masses, dict) else []
            if len(measured) != 2 or any(x is None or x <= 0 for x in measured):
                yield issue(
                    "balance.measurement",
                    key,
                    {"masses_g_for": pair},
                    masses,
                    ref,
                    "Weigh and identify both loaded plates before spinning.",
                    "unknown",
                )
                return
            difference = abs(measured[0] - measured[1])
            for tolerance, source in limits:
                if difference > tolerance:
                    yield issue(
                        "balance.difference",
                        key,
                        {"max_difference_g": float(tolerance)},
                        {"plates": pair, "difference_g": float(difference), "evidence": ref},
                        source,
                        "Adjust and reweigh within the protocol limit or stop before spinning.",
                    )
        else:
            pairs = states.get("balanced_pairs")
            if not isinstance(pairs, list) or not any(p in (pair, pair[::-1]) for p in pairs):
                yield issue(
                    "balance.pair",
                    key,
                    {"confirmed_balanced_pair": pair},
                    pairs,
                    ref,
                    "Confirm balance for the two loaded plate identities.",
                    "unknown",
                )
    elif op not in STATE_EFFECTS and op != "centrifuge_controller.update":
        yield issue(
            "guard.unsupported",
            key,
            "reviewed pre-dispatch guard",
            op,
            DEVICE_DOC,
            "Bind the command to its workcell interlocks before enabling it.",
            "unknown",
        )


def balance_limits(spec, plan, action, parents):
    """Use the source-linked balance computation ordered before this spin."""
    limits = []
    checks = [a for a in plan.actions if a.kind == "compute" and a.operation == "balance.check"]
    for check in checks:
        if check.action_id not in parents[action.action_id]:
            continue
        if check.when and not same_test(check.when, action.when):
            continue
        limits.extend(
            (decimal_number(req.quantity.value), source_span(spec, req))
            for req in spec.requirements
            if req.requirement_id in check.requirement_ids and req.quantity and req.quantity.unit == "g"
        )
    return limits


def is_empty_reader_check(spec, action):
    return any(
        r.requirement_id in action.requirement_ids
        and "empty" in r.source.quote.lower()
        and "carrier" in r.source.quote.lower()
        for r in spec.requirements
    )


def state_issues(spec, plan, state, schedule=None):
    completion = ancestors(plan.actions)
    parents = {key: set(refs) for key, refs in completion.items()}
    if schedule is not None and schedule.plan_version == plan.plan_version:
        # Reservations can impose an order on otherwise independent actions.
        # Evaluate their physical consequences in that order too. Reject bad
        # intervals separately in schedule_issues; never infer order at a tie.
        rows = [r for r in schedule.intervals if r.action_id in parents]
        for row in rows:
            parents[row.action_id].update(
                previous.action_id
                for previous in rows
                if previous.end_s <= row.start_s and previous.start_s < row.start_s
            )
    changes = {a.action_id: writes(a) for a in plan.actions}
    for action in plan.actions:
        if action.kind != "device" and "plate_move" not in action.expected_effects:
            continue
        # Apply only causally completed writes. An optional write or multiple
        # incomparable latest writers leave the value unknown at the join.
        candidates = defaultdict(list)
        for other in plan.actions:
            if other.action_id in parents[action.action_id] and not exclusive(action, other):
                for field in changes[other.action_id]:
                    candidates[field].append(other)
        plates, resources = dict(state.plate_locations), dict(state.resource_states)
        for (kind, key), writers in candidates.items():
            latest = [w for w in writers if not any(w.action_id in parents[v.action_id] for v in writers)]
            value = None
            if len(latest) == 1 and (not latest[0].when or same_test(latest[0].when, action.when)):
                value = changes[latest[0].action_id][kind, key]
            (plates if kind == "plate" else resources)[key] = value
        projected = state.model_copy(update={"plate_locations": plates, "resource_states": resources})
        limits = balance_limits(spec, plan, action, completion)
        measured = any(a.operation == "balance.check" and a.kind == "compute" for a in plan.actions)
        yield from observed_issues(
            action,
            projected,
            limits,
            measured_balance=measured,
            empty_reader=is_empty_reader_check(spec, action),
            projected_ref=f"WorkflowPlan/{plan.plan_version}#before/{action.action_id}" if candidates else None,
        )
        yield issue(
            "guard.recheck",
            action.action_id,
            "guard_action on a fresh snapshot immediately before dispatch",
            {
                "source": state.source,
                "snapshot_evidence": list(state.evidence_ids),
                "projected_from": sorted(parents[action.action_id]),
            },
            "LabState",
            "Stop on any runtime issue and reconcile actual state.",
            "warning",
        )

    for a, b in combinations(plan.actions, 2):
        one, two = move_of(a), move_of(b)
        if (
            one
            and two
            and (one["plate"] == two["plate"] or (one["to"] == two["to"] and nest(one["to"])))
            and a.action_id not in parents[b.action_id]
            and b.action_id not in parents[a.action_id]
            and not exclusive(a, b)
        ):
            yield issue(
                "location.unordered",
                b.action_id,
                "ordered changes to a plate or nest",
                [a.action_id, b.action_id],
                "WorkflowPlan#actions",
                "Add a causal transfer dependency.",
            )
