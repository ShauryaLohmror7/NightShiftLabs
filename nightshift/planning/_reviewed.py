"""Reconstruct source-review checkpoints from a pinned, installed workflow without importing it."""

import ast
import hashlib
import json
import tomllib
from pathlib import Path

from nightshift.contracts import Action, ValidationIssue, ValidationResult, WorkflowPlan

from ._pins import PREFECT_DELEGATES, REVIEWED
from ._validation import PlanningError, Rule, version_id

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "review.installed_workflow"
PHASE = "review.phase_source"


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _digest(obj):
    # Same representation as ArtifactArchive.record_workflow and record.
    return _sha(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False))


def _sources(package):
    source = package / "src"
    if package.is_symlink() or source.is_symlink() or not source.is_dir():
        msg = "Missing or linked workflow source directory"
        raise ValueError(msg)
    files = {}
    for path in [package / "pyproject.toml", package / "uv.lock", *sorted(source.rglob("*.py"))]:
        if path.is_symlink() or path.resolve() != package.resolve() / path.relative_to(package):
            msg = "Linked workflow source file"
            raise ValueError(msg)
        files[path.relative_to(package).as_posix()] = path.read_text(encoding="utf-8")
    return files


def _definition(module, name, decorator):
    for node in module.body:
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and ast.unparse(dec.func) == decorator:
                    label = next((kw.value for kw in dec.keywords if kw.arg == "name"), None)
                    if isinstance(label, ast.Constant) and isinstance(label.value, str):
                        return node, label.value
    msg = f"Missing decorated {decorator} definition {name}"
    raise ValueError(msg)


def _calls(node, context=(), local_functions=None, expanding=frozenset()):
    """Yield syntactic call sites with enclosing arms. A call site is never a runtime receipt."""
    if local_functions is None:
        local_functions = {
            child.name: child
            for child in ast.walk(node)
            if child is not node and isinstance(child, ast.AsyncFunctionDef)
        }
    if isinstance(node, ast.Call):
        yield node, list(context)
        if isinstance(node.func, ast.Name):
            name = node.func.id
            if name in local_functions and name not in expanding:
                yield from _calls(local_functions[name], context, local_functions, expanding | {name})
    for field, children in ast.iter_fields(node):
        scopes = context
        if isinstance(node, ast.If) and field in {"body", "orelse"}:
            scopes += (f"{'if' if field == 'body' else 'else of'} {ast.unparse(node.test)}",)
        elif isinstance(node, ast.For) and field == "body":
            scopes += (f"for {ast.unparse(node.target)} in {ast.unparse(node.iter)}",)
        elif isinstance(node, (ast.With, ast.AsyncWith)) and field == "body":
            scopes += ("with " + ", ".join(ast.unparse(item) for item in node.items),)
        elif isinstance(node, ast.While) and field == "body":
            scopes += (f"while {ast.unparse(node.test)}",)
        elif isinstance(node, ast.Try) and field in {"body", "orelse", "finalbody"}:
            scopes += ({"body": "try", "orelse": "try else", "finalbody": "finally"}[field],)
        elif isinstance(node, ast.ExceptHandler) and field == "body":
            scopes += (f"except {ast.unparse(node.type) if node.type else '*'}",)
        elif isinstance(node, ast.Call) and ast.unparse(node.func) == "asyncio.gather" and field == "args":
            scopes += ("asyncio.gather",)
        for child in children if isinstance(children, list) else [children]:
            if isinstance(child, ast.AST) and not isinstance(child, (ast.AsyncFunctionDef, ast.FunctionDef)):
                yield from _calls(child, scopes, local_functions, expanding)


def _ref(package, path, node):
    return f"{package}/{path}:{node.lineno}"


def _imports(module, provider, name):
    return any(
        isinstance(node, ast.ImportFrom)
        and node.level == 0
        and node.module == provider
        and any(a.name == name and not a.asname for a in node.names)
        for node in module.body
    )


def _prefect_flow(module, symbol):
    flow, label = _definition(module, symbol, "flow")
    if len(flow.decorator_list) == 1 and _imports(module, "prefect", "flow"):
        decorator = flow.decorator_list[0]
        options = {kw.arg: ast.unparse(kw.value) for kw in decorator.keywords}
        if not decorator.args and options == {"name": repr(label), "retries": "0"}:
            return flow, label
    msg = f"Expected the reviewed zero-retry Prefect flow {symbol}"
    raise ValueError(msg)


def _delegate(slug, files, entrypoint, path, module):
    reviewed_entry, symbol = PREFECT_DELEGATES[slug]
    if entrypoint != reviewed_entry:
        msg = f"Expected the reviewed Prefect entrypoint {reviewed_entry}"
        raise ValueError(msg)
    wrapper, label = _prefect_flow(module, entrypoint.split(":")[1])
    # Compare syntax only. Never resolve a module name on sys.path or invoke .fn().
    body = module.body[1:] if ast.get_docstring(module) is not None else module.body
    if (
        len(body) != 2
        or ast.unparse(body[0]) != "from prefect import flow"
        or body[1] is not wrapper
        or [ast.unparse(stmt) for stmt in wrapper.body] != [f"from .protocol import {symbol}", f"await {symbol}.fn()"]
    ):
        msg = f"Expected a direct lazy import and awaited call to the reviewed sibling protocol {symbol}"
        raise ValueError(msg)
    native_path = Path(path).with_name("protocol.py").as_posix()
    native_module = ast.parse(files[native_path])
    if not _imports(native_module, "unitelabs.sdk", "workflow"):
        msg = "Expected the native SDK workflow import in the delegated protocol"
        raise ValueError(msg)
    native_flow, native_label = _definition(native_module, symbol, "workflow")
    header = {
        "workflow_name": label,
        "entrypoint_ref": _ref(slug, path, wrapper),
        "protocol_delegate": {
            "symbol": symbol,
            "workflow_name": native_label,
            "import_ref": _ref(slug, path, wrapper.body[0]),
            "call_ref": _ref(slug, path, wrapper.body[1]),
            "definition_ref": _ref(slug, native_path, native_flow),
            "phase_decorator": "prefect.flow",
        },
    }
    return native_path, native_module, native_flow, header


def _introspect(slug, files):
    metadata = tomllib.loads(files["pyproject.toml"])["tool"]["unitelabs"]["workflow"]
    filename, entry = metadata["entrypoint"].split(":")
    directory = Path("src") / slug.replace("-", "_")
    path = (directory / filename).as_posix()
    module = ast.parse(files[path])
    delegated = slug in PREFECT_DELEGATES
    if delegated:
        path, module, flow, header = _delegate(slug, files, metadata["entrypoint"], path, module)
    else:
        flow, name = _definition(module, entry, "workflow")
        header = {"workflow_name": name, "entrypoint_ref": _ref(slug, path, flow)}
    phases = {}
    for imp in module.body:
        if isinstance(imp, ast.ImportFrom) and imp.level == 1 and imp.module and imp.module.startswith("phase_"):
            for alias in imp.names:
                if alias.name.startswith("phase_"):
                    phases[alias.asname or alias.name] = (alias.name, (directory / f"{imp.module}.py").as_posix())

    checkpoints = []
    result_logs = []
    for call, context in _calls(flow):
        target = ast.unparse(call.func)
        if isinstance(call.func, ast.Attribute) and call.func.attr == "info" and call.args:
            message = call.args[0]
            if (
                isinstance(message, ast.BinOp)
                and isinstance(message.left, ast.Constant)
                and message.left.value == "RESULT "
            ):
                result_logs.append(
                    {"ref": _ref(slug, path, call), "expression": ast.unparse(message), "enclosing_control": context}
                )
        if target not in phases:
            if delegated and target.startswith("phase_"):
                msg = f"Unresolved sibling phase {target}"
                raise ValueError(msg)
            continue
        symbol, phase_path = phases[target]
        phase_module = ast.parse(files[phase_path])
        phase, label = _prefect_flow(phase_module, symbol) if delegated else _definition(phase_module, symbol, "phase")
        # Record awaited calls as written, including delegation to local workcell helpers.
        # A definition reference covers synchronous computation, returns and control flow too.
        awaited = {id(n.value) for n in ast.walk(phase) if isinstance(n, ast.Await)}
        checkpoints.append(
            {
                "name": label,
                "symbol": symbol,
                "definition_ref": _ref(slug, phase_path, phase),
                "source_sha256": _sha(files[phase_path]),
                "call_ref": _ref(slug, path, call),
                "call": ast.unparse(call),
                "enclosing_control": context,
                "awaited_calls": [
                    {"call": ast.unparse(c), "ref": _ref(slug, phase_path, c), "enclosing_control": scope}
                    for c, scope in _calls(phase)
                    if id(c) in awaited
                ],
            }
        )
    if not checkpoints:
        msg = "Entrypoint has no resolved phase calls"
        raise ValueError(msg)
    return {
        "display_name": metadata["display_name"],
        "entrypoint": entry,
        **header,
        "entrypoint_result_logs": result_logs,
        "checkpoints": checkpoints,
    }


def reviewed_manifest(spec, *, root=None):
    """Return a verified source manifest for exact organizer text, or None for a new protocol.

    root selects an installed checkout for offline inspection. Missing/changed packages fail closed.
    """
    digest = _sha(spec.protocol_text)
    pin = REVIEWED.get(digest)
    if pin is None:
        return None
    from nightshift.intake import extract_spec

    protocol, slug, expected = pin
    if extract_spec(spec.experiment_id, spec.protocol_text) != spec:
        raise PlanningError(Rule.LINEAGE, digest, "original intake", protocol, "Re-extract the full protocol.")
    try:
        files = _sources((ROOT if root is None else Path(root)) / slug)
        actual = _digest({"slug": slug, "files": files})
    except (OSError, ValueError) as exc:
        raise PlanningError(
            Rule.PACKAGE, slug, expected, protocol, "Install the reviewed workflow package and lock."
        ) from exc
    if actual != expected:
        raise PlanningError(Rule.PACKAGE, actual, expected, slug, "Review the changed workflow source and lock.")
    try:
        inspection = _introspect(slug, files)
    except (KeyError, ValueError, SyntaxError) as exc:
        raise PlanningError(
            Rule.PACKAGE,
            str(exc),
            "reviewed workflow entrypoint and phase call sites",
            slug,
            "Review the unsupported source path before publishing a package checkpoint.",
        ) from exc
    return {
        "origin": "reviewed_installed_package",
        "scope": "workflow source and lock",
        "protocol_ref": protocol,
        "protocol_sha256": digest,
        "package": slug,
        "package_sha256": actual,
        **inspection,
    }


def package_plan(spec, manifest):
    header = {k: v for k, v in manifest.items() if k != "checkpoints"}
    digest = _digest(manifest)
    root = Action(
        action_id="review-package",
        kind="compute",
        operation=PACKAGE,
        requirement_ids=tuple(r.requirement_id for r in spec.requirements),
        parameters={**header, "manifest_sha256": digest, "requested_output_keys": list(spec.output_keys)},
    )
    # Each source inspection depends on package verification. These edges express review dependencies only.
    phases = [
        Action(
            action_id=f"review-call-{index}",
            kind="compute",
            operation=PHASE,
            depends_on=(root.action_id,),
            requirement_ids=(),
            parameters=checkpoint,
        )
        for index, checkpoint in enumerate(manifest["checkpoints"], 1)
    ]
    plan = WorkflowPlan(
        experiment_id=spec.experiment_id,
        plan_version="draft",
        reason=f"Review installed package {manifest['package']} and its phase call sites.",
        evidence_ids=(manifest["protocol_ref"], f"sha256:{manifest['package_sha256']}", f"sha256:{digest}"),
        actions=(root, *phases),
    )
    return plan.model_copy(update={"plan_version": version_id(spec, plan)})


def is_package_plan(plan):
    return any(a.operation in {PACKAGE, PHASE} for a in plan.actions)


def plan_checkpoint(spec, plan, *, root=None):
    """Identify a persisted candidate and verify its version, origin and current package source."""
    if spec.experiment_id != plan.experiment_id or plan.plan_version != version_id(spec, plan):
        raise PlanningError(
            Rule.LINEAGE, plan.plan_version, "original candidate", "WorkflowPlan", "Reload the immutable plan."
        )
    if is_package_plan(plan):
        manifest = reviewed_manifest(spec, root=root)
        if manifest is None or package_plan(spec, manifest) != plan:
            raise PlanningError(
                Rule.LINEAGE,
                plan.plan_version,
                "reviewed manifest",
                "WorkflowPlan",
                "Rebuild from the installed package.",
            )
        return {**manifest, "manifest_sha256": _digest(manifest), "plan_version": plan.plan_version}
    return {
        "origin": "dynamic_action_plan",
        "plan_version": plan.plan_version,
        "protocol_sha256": _sha(spec.protocol_text),
        "action_ids": [a.action_id for a in plan.actions],
    }


def reviewed_plan_verdict(spec, plan, *, root=None):
    """A09 preflight hook. None delegates a dynamic plan to normal Guardian validation."""
    if not is_package_plan(plan) and not plan.plan_version.startswith("p1-"):
        return None  # Legacy dynamic versions have store-assigned identifiers.
    try:
        checkpoint = plan_checkpoint(spec, plan, root=root)
    except PlanningError as exc:
        issues = exc.envelope.issues
    else:
        if checkpoint["origin"] == "dynamic_action_plan":
            return None
        issues = (
            ValidationIssue(
                rule_id=Rule.REVIEW,
                severity="unknown",
                action_id="review-package",
                actual=checkpoint["package_sha256"],
                expected="validated device action graph",
                source_ref=checkpoint["entrypoint_ref"],
                remediation="Inspect the package checkpoints. Device dispatch requires separate controller review.",
            ),
        )
    return ValidationResult(plan_version=plan.plan_version, status="blocked", issues=issues)
