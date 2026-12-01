"""Lower approved actions to explicit SDK phases, preserving dependency and resource claims."""

from dataclasses import dataclass
from graphlib import TopologicalSorter

from ._templates import RELEASE, SECURE, SHAKE, Rejected, require, template


@dataclass(frozen=True)
class CodeLocation:
    path: str
    function: str
    line: int
    requirement_ids: tuple[str, ...]


def dependencies(action):
    refs = set(action.depends_on)
    if action.when:
        refs.add(action.when.action_id)
    return refs


def phase_groups(actions):
    """Keep the clamp acquired for exactly one shake, including failure cleanup."""
    groups = []
    used = set()
    for action in actions:
        if action.action_id in used:
            continue
        group = [action]
        if action.operation == SECURE:
            for op in (SHAKE, RELEASE):
                previous = group[-1].action_id
                matches = [
                    a for a in actions if a.operation == op and a.depends_on == (previous,) and a.when == action.when
                ]
                if len(matches) != 1:
                    msg = "Secure, timed shake and release require a direct guarded chain"
                    raise Rejected(msg, previous)
                group.append(matches[0])
        elif action.operation in (SHAKE, RELEASE):
            msg = "Timed shake and release require a matched clamp acquisition"
            raise Rejected(msg, action.action_id)
        groups.append(group)
        used.update(a.action_id for a in group)
    return groups


def check_condition(condition, source):
    field_type = source.outputs.get(condition.field)
    compatible = field_type is type(condition.equals) or (
        field_type in (int, float) and type(condition.equals) in (int, float)
    )
    require(compatible, "Condition needs a declared scalar output and a matching comparison type")


def matches(condition, record):
    # JSON booleans and numbers are distinct even though True == 1 in Python.
    expr = f"{record}[{condition.field!r}]"
    typ = type(condition.equals)
    check = f"type({expr}) in (int, float)" if typ is float else f"type({expr}) is {typ.__name__}"
    return f"({check} and {expr} == {condition.equals!r})"


def phase_source(index, group, templates, pkg, mapping):
    main = group[0]
    func = f"phase_{index:02d}"
    path = f"src/{pkg}/{func}_action.py"
    imports = {s for a in group for s in templates[a.action_id].imports}
    lines = [*sorted(imports | {"from unitelabs.sdk import phase"}), "", ""]
    lines += list(templates[main.action_id].declarations)
    lines += ["", f"@phase(name={f'{index:02d}: {main.operation}'!r})", f"async def {func}(observed: dict) -> dict:"]
    for i, action in enumerate(group):
        model = templates[action.action_id]
        first_command = len(lines) + 1 + (i == 2 or action.repeat_until is not None)
        location = CodeLocation(path, func, first_command, action.requirement_ids)
        mapping[action.action_id] = location
        if len(group) > 1:
            if i == 0:
                lines += ["    " + model.body[0], "    try:"]
            elif i == 1:
                lines.append("        shake = " + model.body[0].removeprefix("return "))
            else:
                lines += [
                    "    finally:",
                    "        " + model.body[0],
                    f"    return {{{main.action_id!r}: {{}}, "
                    f"{group[1].action_id!r}: shake, {action.action_id!r}: {{}}}}",
                ]
            continue
        indent = "    "
        if action.repeat_until:
            lines.append(f"    for attempt in range({action.max_iterations}):")
            indent *= 2
        lines.extend(indent + s for s in model.body[:-1])
        lines.append(indent + "record = " + model.body[-1].removeprefix("return "))
        if action.repeat_until:
            lines.append("        if " + matches(action.repeat_until, "record") + ":")
            indent += "    "
        lines.append(indent + f"return {{{action.action_id!r}: record}}")
        if action.repeat_until:
            message = f"Operator response limit exhausted for {action.action_id}"
            lines.append(f"    raise RuntimeError({message!r})")
    return path, "\n".join(lines) + "\n"


def batches(groups):
    """Choose disjoint ready groups. Isolate operator pauses and conditional phases."""
    done = set()
    pending = list(enumerate(groups, 1))
    while pending:
        selected, claims = [], set()
        for index, group in pending:
            first = group[0]
            if not dependencies(first) <= done:
                continue
            resources = {r for action in group for r in action.resources}
            isolated = first.kind == "operator" or first.when is not None or not resources
            if isolated:
                if not selected:
                    selected.append((index, group))
                    break
            elif resources.isdisjoint(claims):
                claims.update(resources)
                selected.append((index, group))
        require(selected, "Unresolvable grouped dependencies")
        yield selected
        for item in selected:
            pending.remove(item)
            done.update(action.action_id for action in item[1])


def result_sources(spec, actions, templates):
    keys = spec.output_keys
    require(len(keys) == len(set(keys)), "Spec has duplicate result keys")
    declarations = {}
    for action in actions:
        if "output_keys" in action.expected_effects:
            fields = action.expected_effects["output_keys"]
            if not isinstance(fields, list) or not all(
                isinstance(k, str) and k in keys and k in templates[action.action_id].outputs for k in fields
            ):
                msg = "Declared RESULT fields require matching spec keys and executable outputs"
                raise Rejected(msg, action.action_id)
            for key in fields:
                declarations.setdefault(key, []).append(action)
    explicit = [
        a
        for a in actions
        if a.operation in ("result.project", "science.wash_result")
        and templates[a.action_id].outputs.keys() == set(keys)
        and a.when is None
    ]
    if not declarations and len(explicit) == 1:
        return dict.fromkeys(keys, (explicit[0].action_id,))
    by_id = {a.action_id: a for a in actions}
    result = {}
    for key in keys:
        sources = (
            declarations.get(key, []) if declarations else [a for a in actions if key in templates[a.action_id].outputs]
        )
        if len(sources) == 1 and sources[0].when is None:
            result[key] = (sources[0].action_id,)
            continue
        require(sources and all(a.when for a in sources), f"Result {key!r} needs an unambiguous observation")
        cond = sources[0].when
        require(
            all((a.when.action_id, a.when.field) == (cond.action_id, cond.field) for a in sources),
            f"Conditional result {key!r} must branch on one field",
        )
        decision = by_id[cond.action_id]
        require(decision.when is None, f"Result decision for {key!r} could be skipped")
        field_type = templates[decision.action_id].outputs[cond.field]
        domain = {True, False} if field_type is bool else set()
        if field_type is str and decision.form:
            domain = set(decision.form.fields_schema["properties"][cond.field].get("enum", []))
        require(
            len(sources) == len(domain) and {a.when.equals for a in sources} == domain,
            f"Conditional result {key!r} requires one observation on every branch",
        )
        result[key] = tuple(a.action_id for a in sources)
    return result


def generate(spec, plan, pkg, name, *, local_reader_mock=False):
    graph = TopologicalSorter({a.action_id: dependencies(a) for a in plan.actions})
    by_id = {a.action_id: a for a in plan.actions}
    actions = [by_id[i] for i in graph.static_order()]
    templates = {}
    for index, action in enumerate(actions, 1):
        try:
            require(action.window is None, "Runtime window guards require a reviewed timing template")
            require(
                action.repeat_until is None
                or (action.kind == "operator" and action.repeat_until.action_id == action.action_id),
                "Only operator forms support bounded self-repeats",
            )
            for dep in dependencies(action):
                guard = by_id[dep].when
                require(guard is None or guard == action.when, "A dependency could be skipped on this path")
            if action.when:
                check_condition(action.when, templates[action.when.action_id])
            templates[action.action_id] = template(action, index, templates, by_id, local_reader_mock=local_reader_mock)
            if action.repeat_until:
                check_condition(action.repeat_until, templates[action.action_id])
        except Rejected as error:
            error.action_id = action.action_id
            raise
    outputs = result_sources(spec, actions, templates)
    groups = phase_groups(actions)
    files, mapping = {}, {}
    workflow = ["import asyncio", "import json", "", "from unitelabs.sdk import get_logger, workflow", ""]
    for index, group in enumerate(groups, 1):
        path, code = phase_source(index, group, templates, pkg, mapping)
        files[path] = code
        workflow.append(f"from .phase_{index:02d}_action import phase_{index:02d}")
    workflow += [
        "",
        "",
        f"@workflow(name={name!r})",
        "async def compiled_flow() -> dict:",
        "    get_logger().info('Starting compiled workflow')",
        "    observed = {}",
    ]
    for batch in batches(groups):
        if len(batch) == 1:
            index, group = batch[0]
            indent = "    "
            if group[0].when:
                cond = group[0].when
                workflow.append(f"    if {matches(cond, f'observed[{cond.action_id!r}]')}:")
                indent *= 2
            workflow.append(f"{indent}observed.update(await phase_{index:02d}(observed))")
        else:
            workflow.append("    records = await asyncio.gather(")
            workflow.extend(f"        phase_{index:02d}(observed)," for index, _ in batch)
            workflow.extend(
                [
                    "        return_exceptions=True,",
                    "    )",
                    "    for record in records:",
                    "        if isinstance(record, BaseException):",
                    "            raise record",
                    "        observed.update(record)",
                ]
            )
    workflow.append("    result = {")
    for key, sources in outputs.items():
        if len(sources) == 1:
            value = f"observed[{sources[0]!r}][{key!r}]"
        else:
            value = f"next(observed[src][{key!r}] for src in {sources!r} if src in observed)"
        workflow.append(f"        {key!r}: {value},")
    workflow.extend(
        ["    }", '    get_logger().info("RESULT " + json.dumps(result, allow_nan=False))', "    return result", ""]
    )
    files[f"src/{pkg}/workflow.py"] = "\n".join(workflow)
    return files, mapping
