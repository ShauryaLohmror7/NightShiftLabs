"""Greedy disjunctive scheduling with hard relative deadlines and fixed observations."""

from decimal import Decimal
from itertools import pairwise

from nightshift.contracts import Interval, Schedule

from ._constraints import ZERO, Issue, build_jobs, check_workcell, reject


def earliest(jobs, edges, fixed, now):
    # Each edge says start[after] >= start[before] + lag. A latest-start
    # window adds the reverse edge, allowing an unstarted anchor to shift right.
    starts = {k: fixed[k][0] if k in fixed else now for k in jobs}
    for _ in jobs:
        last = None
        for before, after, lag in edges:
            lower = starts[before] + lag
            if lower > starts[after]:
                if after in fixed:
                    reject(
                        "observed_timing",
                        after,
                        {"fixed_start_s": float(starts[after])},
                        float(lower),
                        "Stop and review the observed dependency or timing-window violation.",
                    )
                starts[after] = lower
                last = after
        if last is None:
            return starts
    if any(starts[b] < starts[a] + lag for a, b, lag in edges):
        reject(
            "timing",
            last,
            "compatible dependencies and inclusive windows",
            "positive lag cycle",
            "Review conflicting reservations and hard timing bounds.",
        )
    return starts


def deadline(job, starts, jobs):
    window = job.action.window
    if not window:
        return Decimal("Infinity")
    anchor = window.anchor_action_id
    offset = ZERO if window.anchor_edge == "start" else jobs[anchor].duration
    return starts[anchor] + offset + Decimal(str(window.latest_s))


def downstream_work(jobs):
    """Duration of the longest dependent chain released by finishing each job."""
    tails = dict.fromkeys(jobs, ZERO)
    for key in reversed(jobs):  # build_jobs emits topological order
        job = jobs[key]
        for parent in job.parents:
            tails[parent] = max(tails[parent], job.duration + tails[key])
    return tails


def first_conflict(jobs, starts, tails):
    # When a deadline is close, put the constrained job ahead of a flexible
    # one. At equal starts and deadlines, the second pass prefers the job
    # releasing the longest downstream chain. Remaining ties are stable.
    previous = {}
    for key in sorted(jobs, key=lambda k: (starts[k], deadline(jobs[k], starts, jobs), -tails.get(k, ZERO))):
        job = jobs[key]
        if not job.duration:
            continue
        for lock in sorted(job.locks):
            other = previous.get(lock)
            if other is not None and starts[other] + jobs[other].duration > starts[key]:
                if starts[other] + jobs[other].duration > deadline(job, starts, jobs) and deadline(
                    job, starts, jobs
                ) < deadline(jobs[other], starts, jobs):
                    return key, other
                return other, key
            previous[lock] = key
    return None


def solve(jobs, edges, fixed, now, state, tails):
    # Bounded deterministic fallback to the opposite orientation when the
    # first greedy choice blocks a deadline or an ordered load.
    pending = [()]
    last_error = None
    for _ in range(max(256, len(jobs) * 8)):
        if not pending:
            break
        decisions = pending.pop()
        try:
            starts = earliest(jobs, edges + decisions, fixed, now)
            conflict = first_conflict(jobs, starts, tails)
            if not conflict:
                check_workcell(jobs, starts, state, fixed)
                return starts
            left, right = conflict
            for before, after in ((right, left), (left, right)):
                pending.append((*decisions, (before, after, jobs[before].duration)))
        except Issue as exc:
            last_error = exc
    if pending:
        reject(
            "search_limit",
            None,
            "feasible resource order within the search budget",
            len(pending),
            "Review dependencies and resource order or use a wider solver.",
            unknown=True,
        )
    raise last_error


def rows(jobs, starts):
    result = []
    for key in sorted(jobs, key=starts.__getitem__):
        start, end = starts[key], starts[key] + jobs[key].duration
        if end - start != jobs[key].duration or any(Decimal(str(float(t))) != t for t in (start, end)):
            reject(
                "precision",
                key,
                "lossless v1 interval timestamps",
                [str(start), str(end)],
                "Use time offsets representable in the v1 seconds fields.",
            )
        result.append(
            Interval(action_id=key, resources=jobs[key].action.resources, start_s=float(start), end_s=float(end))
        )
    return tuple(result)


def make_schedule(plan, state, fixed, now):
    jobs = build_jobs(plan, state, fixed)
    edges = []
    for key, job in jobs.items():
        edges.extend((parent, key, jobs[parent].duration) for parent in job.parents)
        window = job.action.window
        if window:
            anchor = window.anchor_action_id
            offset = ZERO if window.anchor_edge == "start" else jobs[anchor].duration
            edges.extend(
                (
                    (anchor, key, offset + Decimal(str(window.earliest_s))),
                    (key, anchor, -offset - Decimal(str(window.latest_s))),
                )
            )
        if key in fixed:
            refs = job.parents | ({window.anchor_action_id} if window else set())
            if not refs.issubset(fixed):
                reject(
                    "history",
                    key,
                    "observed predecessors",
                    sorted(refs - fixed.keys()),
                    "Recover the missing action observations before replanning.",
                )

    edges = tuple(edges)
    baseline = ()
    if not fixed:
        # Keep the author's sequence where already topological. This is a
        # comparison against the same immutable plan, including all waits.
        order = [a.action_id for a in plan.actions]
        rank = {key: i for i, key in enumerate(order)}
        if any(rank[p] >= rank[k] for k, job in jobs.items() for p in job.parents) or any(
            a.window and rank[a.window.anchor_action_id] >= rank[a.action_id] for a in plan.actions
        ):
            order = list(jobs)
        serial_edges = tuple((a, b, jobs[a].duration) for a, b in pairwise(order))
        try:
            serial = earliest(jobs, edges + serial_edges, fixed, now)
            check_workcell(jobs, serial, state, fixed)
            baseline = rows(jobs, serial)
        except Issue:
            pass  # An illegal sequential comparator cannot supply a makespan.
    # Try the original stable order and a critical-path tie break. Retain the
    # shortest feasible finish, including the serial comparator when available.
    unconstrained = earliest(jobs, edges, fixed, now)
    lower_bound = max(unconstrained[k] + j.duration for k, j in jobs.items())
    candidate = baseline
    best_end = max((r.end_s for r in baseline), default=float("inf"))
    tails = downstream_work(jobs)
    last_error = None
    for priority in [{}, tails] if any(tails.values()) else [{}]:
        try:
            trial = rows(jobs, solve(jobs, edges, fixed, now, state, priority))
        except Issue as exc:
            last_error = exc
            continue
        finish = max(r.end_s for r in trial)
        if finish < best_end or (finish == best_end and candidate is baseline):
            candidate, best_end = trial, finish
        if Decimal(str(best_end)) == lower_bound:
            break
    if not candidate:
        raise last_error
    return Schedule(
        plan_version=plan.plan_version,
        basis="observed" if len(fixed) == len(jobs) else "estimated",
        intervals=candidate,
        baseline=baseline,
    )
