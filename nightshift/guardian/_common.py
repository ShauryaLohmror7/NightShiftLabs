from decimal import Decimal
from graphlib import TopologicalSorter

from nightshift.contracts import ValidationIssue


def issue(rule, action, expected, actual, source, remediation, severity="error"):
    return ValidationIssue(
        rule_id=rule,
        action_id=action,
        severity=severity,
        expected=expected,
        actual=actual,
        source_ref=source,
        remediation=remediation,
    )


def source_span(spec, requirement):
    s = requirement.source
    return f"{spec.experiment_id}#protocol_text[{s.start}:{s.end}]"


def decimal_number(value):
    if type(value) not in (int, float):
        return None
    number = Decimal(str(value))
    return number if number.is_finite() else None


def completion_refs(action):
    refs = set(action.depends_on)
    for condition in (action.when, action.repeat_until):
        if condition and condition.action_id != action.action_id:
            refs.add(condition.action_id)
    if action.window and action.window.anchor_edge == "end":
        refs.add(action.window.anchor_action_id)
    return refs


def ancestors(actions):
    """Only completion edges can establish a state change."""
    graph = {a.action_id: completion_refs(a) for a in actions}
    result = {}
    for key in TopologicalSorter(graph).static_order():
        result[key] = set(graph[key])
        for parent in graph[key]:
            result[key].update(result[parent])
    return result


def same_test(left, right):
    if not left or not right:
        return False
    return (
        (left.action_id, left.field) == (right.action_id, right.field)
        and (isinstance(left.equals, bool) == isinstance(right.equals, bool))
        and left.equals == right.equals
    )


def exclusive(a, b):
    left, right = a.when, b.when
    return (
        left and right and (left.action_id, left.field) == (right.action_id, right.field) and not same_test(left, right)
    )
