"""Translate v1 actions and observations into scheduling constraints."""

import json
from dataclasses import dataclass
from decimal import Decimal
from graphlib import TopologicalSorter

from nightshift.contracts import Action, ErrorEnvelope, LabState, ValidationIssue, WorkflowPlan

ZERO = Decimal(0)
SPIN = "centrifuge_controller.start"
CONFIGURE = "centrifuge_controller.update"
ROTORS = {
    "hettich": ("HETTICH_POSITION_1", "HETTICH_POSITION_2"),
    "vspin": ("VSPIN_BUCKET_1", "VSPIN_BUCKET_2"),
}


class Issue(Exception):
    def __init__(self, envelope):
        self.envelope = envelope
        super().__init__(envelope.message)


def reject(rule, action, expected, actual, remediation, *, unknown=False):
    item = ValidationIssue(
        rule_id=f"schedule.{rule}",
        action_id=action,
        expected=expected,
        actual=actual,
        source_ref=f"WorkflowPlan#actions/{action}" if action else "LabState/ExecutionEvent",
        remediation=remediation,
        severity="unknown" if unknown else "error",
    )
    raise Issue(ErrorEnvelope(code=item.rule_id, message=remediation, issues=(item,)))


def number(value, key, field):
    result = Decimal(str(value)) if type(value) in (int, float) else None
    if result is None or not result.is_finite() or result < 0:
        reject("number", key, f"finite nonnegative {field}", value, f"Supply a valid {field}.")
    return result


@dataclass(frozen=True)
class Job:
    action: Action
    parents: frozenset[str]
    locks: frozenset[str]
    duration: Decimal
    move: tuple[str, str, str] | None
    rotor: str | None
    tolerance: Decimal | None


def move_of(action):
    if "plate_move" not in action.expected_effects:
        return None
    move = action.expected_effects["plate_move"]
    if (
        not isinstance(move, dict)
        or not all(isinstance(move.get(k), str) and move[k].strip() for k in ("plate", "from", "to"))
        or move["from"] == move["to"]
    ):
        reject("move", action.action_id, "plate, distinct from and to", move, "Identify both ends of the move.")
    return move["plate"], move["from"], move["to"]


def station_device(station):
    for device, slots in ROTORS.items():
        if station in slots:
            return device
    if station.startswith("STX_C") or station == "STX_TRANSFER":
        return "stx"
    return {"VSPIN_LOADER": "vspin", "READER": "reader", "BIOSHAKE": "bioshake"}.get(station)


def timing_signature(action):
    # A Hettich start has no parameters: its duration depends on prior configuration.
    if action.kind != "device" or (action.operation == SPIN and "hettich" in action.resources):
        return None
    return (
        action.operation,
        tuple(sorted(action.resources)),
        json.dumps(action.parameters, sort_keys=True),
        move_of(action),
    )


def reservations(a):
    key = a.action_id
    move = move_of(a)
    if (
        a.operation
        in {
            "plate_storage_controller.load",
            "plate_storage_controller.unload",
            "autoloader_controller.load",
            "autoloader_controller.unload",
        }
        and not move
    ):
        reject(
            "move",
            key,
            "identified plate and endpoints",
            None,
            "Bind the storage or loader action to its plate move.",
            unknown=True,
        )
    locks = set(a.resources)
    if a.kind == "operator":
        locks.add("operator")
    if move:
        if a.kind not in {"device", "operator"} or (
            a.kind == "device" and not locks.intersection({"robot", "stx", "vspin"})
        ):
            reject(
                "mover",
                key,
                "claimed robot, loader, storage mover or operator",
                sorted(locks),
                "Declare the mechanism performing this transfer.",
            )
        plate, origin, destination = move
        locks.update((f"plate/{plate}", origin, destination))
        locks.update(filter(None, (station_device(origin), station_device(destination))))

    return move, frozenset(locks)


def requirements(a, actions, ancestors, state):
    key = a.action_id
    before = ancestors[key]
    minimum = ZERO
    tolerance = rotor = None
    if a.kind == "wait":
        minimum = number(a.parameters.get("duration_s"), key, "duration_s")
    if a.operation == "shaker_controller.start_for_time":
        minimum = number(a.parameters.get("duration"), key, "duration")
    if a.operation == SPIN:
        rotors = set(a.resources).intersection(ROTORS)
        if len(rotors) != 1:
            reject("rotor", key, list(ROTORS), sorted(a.resources), "Identify one centrifuge for this spin.")
        rotor = rotors.pop()
        if rotor == "hettich":
            configs = [p for p in before if actions[p].operation == CONFIGURE and rotor in actions[p].resources]
            latest = [p for p in configs if all(p not in ancestors[q] for q in configs)]
            config = state.resource_states.get("hettich.config") if not configs else None
            if len(latest) == 1:
                config = actions[latest[0]].parameters
            minimum = number(config.get("runtime") if isinstance(config, dict) else None, key, "Hettich runtime")
        else:
            minimum = number(a.parameters.get("duration"), key, "VSpin duration")
        if minimum <= 0:
            reject("spin_runtime", key, "bounded positive runtime", 0, "Supply a bounded spin duration.")
        checks = [p for p in before if actions[p].operation == "balance.check"]
        if checks:
            tolerance = min(number(actions[p].parameters.get("max_difference_g"), p, "mass tolerance") for p in checks)
        elif any(x.operation == "balance.check" for x in actions.values()):
            reject("balance_check", key, "ordered balance check", None, "Link the applicable weighing check.")

    return minimum, rotor, tolerance


def elapsed(a, minimum, estimates, observed, samples):
    key = a.action_id
    learned = samples.get(timing_signature(a))
    if key in observed:
        start, end = observed[key]
        duration = end - start
    elif key in estimates:
        duration = number(estimates[key], key, "full action estimate in seconds")
    elif learned is not None:
        duration = max(minimum, learned)
    elif a.kind in {"wait", "compute"} or a.operation == "shaker_controller.start_for_time":
        duration = minimum
    else:
        reject(
            "duration_unknown",
            key,
            "full elapsed seconds",
            None,
            "Supply an action-specific elapsed-time estimate, including travel and ramping.",
            unknown=True,
        )
    if a.operation == SPIN and duration == minimum:
        reject(
            "spin_elapsed",
            key,
            {"elapsed_s_greater_than_runtime_s": float(minimum)},
            float(duration),
            "Reserve the entire centrifuge command through standstill, including ramping and braking.",
        )
    if duration < minimum or (a.kind in {"device", "operator"} and duration <= 0):
        reject(
            "duration",
            key,
            {"minimum_s": float(minimum)},
            float(duration),
            "Preserve the mandatory duration and reserve positive device and operator time.",
        )
    if learned is not None and key not in observed:
        duration = max(duration, learned)
    return duration


def build_jobs(plan: WorkflowPlan, state: LabState, observed: dict):
    for action in plan.actions:
        if action.operation in {"review.installed_workflow", "review.phase_source"}:
            reject(
                "source_review_only",
                action.action_id,
                "concrete device action graph",
                action.operation,
                "Use the package's platform capture for observed timing or supply a concrete action graph.",
                unknown=True,
            )
    if state.connection != "connected" or not state.evidence_ids:
        reject(
            "state",
            None,
            "connected state with evidence",
            state.connection,
            "Supply a current, evidence-bearing workcell snapshot.",
            unknown=True,
        )
    if state.resource_states.get("workcell.claims", []) != []:
        reject(
            "active_claims",
            None,
            "quiescent workcell",
            state.resource_states["workcell.claims"],
            "Wait for confirmed release of all outstanding reservations.",
            unknown=True,
        )
    estimates = state.resource_states.get("duration_estimates_s", {})
    if not isinstance(estimates, dict):
        reject("estimates", None, "action ID to seconds", estimates, "Supply the action duration estimates.")
    actions = {a.action_id: a for a in plan.actions}
    samples = {}
    for key, (start, end) in observed.items():
        signature = timing_signature(actions[key])
        if signature:
            samples[signature] = max(samples.get(signature, ZERO), end - start)
    parents = {a.action_id: set(a.depends_on) for a in plan.actions}
    for a in plan.actions:
        if a.when or a.repeat_until:
            reject(
                "conditional",
                a.action_id,
                "resolved execution path",
                a.max_iterations,
                "Resolve the branch or bounded repeat into concrete actions for this schedule.",
                unknown=True,
            )
        if a.window and a.window.anchor_edge == "end":
            parents[a.action_id].add(a.window.anchor_action_id)
    graph = {k: refs.copy() for k, refs in parents.items()}
    for a in plan.actions:
        if a.window:
            graph[a.action_id].add(a.window.anchor_action_id)
    ancestors = {}
    jobs = {}
    for key in TopologicalSorter({k: sorted(refs) for k, refs in graph.items()}).static_order():
        a = actions[key]
        ancestors[key] = parents[key].union(*(ancestors[p] for p in parents[key]))
        move, locks = reservations(a)
        minimum, rotor, tolerance = requirements(a, actions, ancestors, state)
        duration = elapsed(a, minimum, estimates, observed, samples)
        jobs[key] = Job(a, frozenset(parents[key]), locks, duration, move, rotor, tolerance)
    for key, job in jobs.items():
        if job.rotor == "hettich":
            for config in jobs.values():
                a = config.action
                if (
                    a.operation == CONFIGURE
                    and job.rotor in a.resources
                    and a.action_id not in ancestors[key]
                    and key not in ancestors[a.action_id]
                ):
                    reject(
                        "config_order",
                        key,
                        "ordered Hettich configuration",
                        a.action_id,
                        "Order configuration changes relative to the spin.",
                        unknown=True,
                    )
    return jobs


def check_workcell(jobs, starts, state, completed):
    """Project only future moves from the supplied checkpoint; immediately re-observe before dispatch."""
    locations = state.plate_locations.copy()
    states = state.resource_states
    empty_locations = states.get("workcell.empty_locations", [])
    if not isinstance(empty_locations, list) or not all(isinstance(s, str) for s in empty_locations):
        reject("empty_locations", None, "observed empty locations", empty_locations, "Reconcile the inventory.")
    empty = set(empty_locations)
    occupied = [s for s in locations.values() if s is not None]
    if len(set(occupied)) != len(occupied) or empty.intersection(occupied):
        reject("inventory", None, "consistent occupancy", locations, "Reconcile duplicate or conflicting locations.")
    # Positive-duration moves hold both endpoints, the plate and the affected device throughout.
    for key in sorted(jobs, key=starts.__getitem__):
        job = jobs[key]
        if key in completed or not (job.rotor or job.move):
            continue
        if None in locations.values():
            reject("location", key, "known plate locations", locations, "Observe the missing plate locations.")
        if job.move:
            plate, origin, dest = job.move
            origins = [p for p, place in locations.items() if place == origin]
            if origins != [plate] or dest not in empty:
                reject(
                    "move_occupancy",
                    key,
                    {"occupant": plate, "empty": dest},
                    locations,
                    "Order the transfer after the source is loaded and the destination is free.",
                )
            empty.remove(dest)
            empty.add(origin)
            locations[plate] = dest
        if job.rotor:
            slots = ROTORS[job.rotor]
            occupants = [[p for p, place in locations.items() if place == slot] for slot in slots]
            if any(len(group) != 1 for group in occupants):
                reject("opposite_slots", key, list(slots), occupants, "Load one identified plate per opposite slot.")
            pair = [group[0] for group in occupants]
            if job.tolerance is not None:
                masses = states.get("plate_masses_g", {})
                weights = [number(masses.get(p) if isinstance(masses, dict) else None, key, "plate mass") for p in pair]
                if min(weights) <= 0 or abs(weights[0] - weights[1]) > job.tolerance:
                    reject(
                        "balance",
                        key,
                        {"max_difference_g": float(job.tolerance)},
                        [float(w) for w in weights],
                        "Confirm both positive masses and meet the specified balance limit.",
                    )
            else:
                pairs = states.get("balanced_pairs")
                if not isinstance(pairs, list) or not any(p in (pair, pair[::-1]) for p in pairs):
                    reject("balance", key, {"confirmed_pair": pair}, pairs, "Provide balance evidence for this pair.")
