"""Compile dependencies and exclusive reservations into phase completion edges."""

from decimal import Decimal
from graphlib import CycleError, TopologicalSorter
from itertools import combinations

from ._templates import SHAKE, Rejected, require


def dependencies(action):
    if action.when and action.when.action_id not in action.depends_on:
        return (*action.depends_on, action.when.action_id)
    return action.depends_on


def claims(group):
    # Only canonical instrument identities can establish disjoint physical use.
    # An unrecognized alias, transfer, operator pause or branch takes the whole bench.
    instruments = {"reader", "bioshake", "hettich", "stx", "vspin", "robot"}
    locks = set()
    for action in group:
        names = {r.strip().casefold() for r in action.resources}
        if (
            not names
            or not names <= instruments
            or action.kind == "operator"
            or action.when
            or "plate_move" in action.expected_effects
        ):
            return None
        locks.update(names)
    return locks


def schedule_edges(plan, schedule, owner, parents):
    """Retain every completion order that Guardian can use to project state."""
    require(schedule.plan_version == plan.plan_version, "Schedule version differs from the plan")
    rows = {r.action_id: r for r in schedule.intervals}
    require(rows.keys() == owner.keys() and len(rows) == len(schedule.intervals), "Expected one interval per action")
    for action in plan.actions:
        row = rows[action.action_id]
        require(set(row.resources) == set(action.resources), "Scheduled resource claims differ from the plan")
        duration = Decimal(str(row.end_s)) - Decimal(str(row.start_s))
        minimum = action.parameters.get("duration_s", 0) if action.kind == "wait" else 0
        if action.operation == SHAKE:
            minimum = action.parameters["duration"]
        require(duration >= Decimal(str(minimum)), "Schedule shortens a mandatory duration")
        require(action.kind != "device" or duration > 0, "Device interval must have a positive duration")
        for dep in dependencies(action):
            require(rows[dep].end_s <= row.start_s, "Schedule violates an action dependency")
        for before in rows.values():
            if (
                before.start_s < row.start_s
                and before.end_s <= row.start_s
                and owner[before.action_id] != owner[row.action_id]
            ):
                parents[owner[row.action_id]].add(owner[before.action_id])
    return rows


def reserve_in_plan_order(locks, parents):
    # Keep just the last owner of each lock. A bench-wide barrier waits for
    # those owners, then becomes the predecessor for every subsequent lane.
    last_owner = {}
    barrier = None
    for key, resources in locks.items():
        if barrier is not None:
            parents[key].add(barrier)
        if resources is None:
            parents[key].update(last_owner.values())
            last_owner.clear()
            barrier = key
        else:
            for resource in resources:
                if resource in last_owner:
                    parents[key].add(last_owner[resource])
                last_owner[resource] = key


def reserve_in_schedule_order(groups, rows, locks, parents):
    spans = {}
    for group in groups:
        spans[group[0].action_id] = (
            min(rows[a.action_id].start_s for a in group),
            max(rows[a.action_id].end_s for a in group),
        )

    # Ties retain the stable group order. At a shared boundary a zero-duration
    # action precedes a positive reservation starting at the same offset.
    ordered = sorted(parents, key=spans.__getitem__)
    guards = {group[0].action_id: group[0].when for group in groups}
    for left, right in combinations(ordered, 2):
        left_locks, right_locks = locks[left], locks[right]
        if left_locks is not None and right_locks is not None and left_locks.isdisjoint(right_locks):
            continue
        first, second = guards[left], guards[right]
        if (
            first
            and second
            and (first.action_id, first.field) == (second.action_id, second.field)
            and first.equals != second.equals
        ):
            continue
        require(spans[left][1] <= spans[right][0], "Schedule overlaps exclusive or isolated phases")
        parents[right].add(left)


def completion_edges(plan, groups, schedule):
    owner = {a.action_id: group[0].action_id for group in groups for a in group}
    parents = {
        group[0].action_id: {owner[p] for a in group for p in dependencies(a) if owner[p] != owner[a.action_id]}
        for group in groups
    }
    locks = {group[0].action_id: claims(group) for group in groups}
    if schedule is None:
        reserve_in_plan_order(locks, parents)
    else:
        rows = schedule_edges(plan, schedule, owner, parents)
        reserve_in_schedule_order(groups, rows, locks, parents)
    try:
        TopologicalSorter(parents).prepare()
    except CycleError as error:
        msg = "Completion order cannot be preserved across grouped phases"
        raise Rejected(msg) from error
    return {key: tuple(sorted(refs)) for key, refs in parents.items()}
