from collections import defaultdict
from itertools import combinations

from ._common import ancestors, completion_refs, decimal_number, exclusive, issue, same_test


def schedule_issues(plan, schedule, state):
    source = f"Schedule/{schedule.plan_version}#intervals"
    if schedule.plan_version != plan.plan_version:
        yield issue(
            "schedule.version",
            None,
            plan.plan_version,
            schedule.plan_version,
            source,
            "Rebuild the candidate for the current plan version.",
        )
        return
    actions = {a.action_id: a for a in plan.actions}
    parents = ancestors(plan.actions)
    intervals = {}
    by_resource = defaultdict(list)
    for row in schedule.intervals:
        key = row.action_id
        if key not in actions or key in intervals:
            yield issue(
                "schedule.action",
                key,
                "one interval per plan action",
                key,
                source,
                "Remove the unknown or duplicate interval.",
            )
            continue
        intervals[key] = row
        action = actions[key]
        if set(row.resources) != set(action.resources):
            yield issue(
                "schedule.claims",
                key,
                sorted(action.resources),
                sorted(row.resources),
                source,
                "Reserve the action's complete resource set.",
            )
        for resource in set(action.resources) | set(row.resources):
            by_resource[resource].append(row)
        params = action.parameters
        minimum = None
        if action.kind == "wait":
            minimum = decimal_number(params.get("duration_s"))
        elif action.operation in {"shaker_controller.start_for_time", "centrifuge_controller.start"}:
            minimum = decimal_number(params.get("duration"))
        if action.operation == "centrifuge_controller.start" and "hettich" in action.resources:
            configs = [
                a
                for a in plan.actions
                if a.action_id in parents[key]
                and "hettich" in a.resources
                and a.kind == "device"
                and a.operation == "centrifuge_controller.update"
            ]
            latest = [a for a in configs if not any(a.action_id in parents[b.action_id] for b in configs)]
            config = state.resource_states.get("hettich.config") if not latest else None
            if len(latest) == 1 and (not latest[0].when or same_test(latest[0].when, action.when)):
                config = latest[0].parameters
            minimum = decimal_number(config.get("runtime")) if isinstance(config, dict) else None
            if minimum is None or minimum <= 0:
                yield issue(
                    "schedule.spin_duration",
                    key,
                    "bounded Hettich runtime",
                    config,
                    source,
                    "Supply a measured configuration or an ordered finite spin configuration.",
                    "unknown",
                )
        if minimum is not None and schedule.basis == "estimated":
            minimum *= action.max_iterations
        if row.start_s == row.end_s and action.kind == "device":
            yield issue(
                "schedule.device_duration",
                key,
                "positive reservation for a device command",
                0,
                source,
                "Include the command duration.",
            )
        if minimum is not None and decimal_number(row.end_s) - decimal_number(row.start_s) < minimum:
            yield issue(
                "schedule.duration",
                key,
                float(minimum),
                row.end_s - row.start_s,
                source,
                "Reserve at least the mandatory duration in seconds.",
            )

    for key, action in actions.items():
        row = intervals.get(key)
        if row is None:
            yield issue("schedule.missing", key, "candidate interval", None, source, "Schedule this action.")
            continue
        for parent in sorted(completion_refs(action)):
            if parent in intervals and intervals[parent].end_s > row.start_s:
                yield issue(
                    "schedule.dependency",
                    key,
                    {"after_end_of": parent, "end_s": intervals[parent].end_s},
                    row.start_s,
                    source,
                    "Start after the dependency completes.",
                )
        w = action.window
        if w and w.anchor_action_id in intervals:
            anchor = intervals[w.anchor_action_id]
            origin = anchor.start_s if w.anchor_edge == "start" else anchor.end_s
            offset = decimal_number(row.start_s) - decimal_number(origin)
            if not decimal_number(w.earliest_s) <= offset <= decimal_number(w.latest_s):
                yield issue(
                    "schedule.window",
                    key,
                    w.model_dump(mode="json"),
                    float(offset),
                    source,
                    "Move the candidate start inside the inclusive anchored window.",
                )
    for resource, rows in sorted(by_resource.items()):
        for a, b in combinations(sorted(rows, key=lambda x: (x.start_s, x.action_id)), 2):
            if max(a.start_s, b.start_s) < min(a.end_s, b.end_s) and not exclusive(
                actions[a.action_id], actions[b.action_id]
            ):
                yield issue(
                    "schedule.conflict",
                    b.action_id,
                    {"exclusive": resource},
                    [a.model_dump(mode="json"), b.model_dump(mode="json")],
                    source,
                    "Serialize these resource reservations.",
                )
