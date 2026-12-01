"""Describe the checked-in source associated with an unmodified official protocol."""
import ast
import re
import tomllib
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter

from .development import development_status
from .feed import snapshot_root

ROOT = Path(__file__).resolve().parents[2]
Function = ast.FunctionDef | ast.AsyncFunctionDef


def _source(path: Path, root: Path) -> str:
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError("Invalid source location")
    return path.read_text(encoding="utf-8")


def _definition(node: Function, text: str, path: Path, root: Path) -> dict:
    start = min([node.lineno, *(item.lineno for item in node.decorator_list)])
    label = node.name
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call):
            for kw in decorator.keywords:
                if kw.arg == "name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    label = kw.value.value
    return {"function": node.name, "name": label, "path": path.relative_to(root).as_posix(), "line": start,
            "source": "\n".join(text.splitlines()[start - 1:node.end_lineno])}


def _concurrency_names(module: ast.Module) -> set[str]:
    names = set()
    for node in module.body:
        if isinstance(node, ast.Import):
            names.update((item.asname or "asyncio") + ".gather" for item in node.names if item.name == "asyncio")
        elif isinstance(node, ast.ImportFrom) and node.module == "asyncio":
            names.update(item.asname or "gather" for item in node.names if item.name == "gather")
    return names


def _describe_package(root: Path, path: Path, config: dict) -> dict:
    package = path.parent
    entry, _, function = config["tool"]["unitelabs"]["workflow"]["entrypoint"].partition(":")
    if not re.fullmatch(r"[a-zA-Z_]\w*\.py", entry) or not function.isidentifier():
        raise ValueError("Invalid workflow entrypoint")
    package_name = config["project"]["name"].replace("-", "_")
    if not package_name.isidentifier():
        raise ValueError("Invalid workflow package")
    file = package / "src" / package_name / entry
    text = _source(file, root)
    module = ast.parse(text)
    flow = next((node for node in module.body if isinstance(node, Function) and node.name == function), None)
    if flow is None:
        raise ValueError("Entrypoint definition unavailable")

    phases = {}
    for node in module.body:
        if not (isinstance(node, ast.ImportFrom) and node.level == 1 and node.module and
                re.fullmatch(r"phase_\w+", node.module)):
            continue
        phase_file = file.with_name(node.module + ".py")
        phase_text = _source(phase_file, root)
        functions = {item.name: item for item in ast.parse(phase_text).body if isinstance(item, Function)}
        for item in node.names:
            if item.name in functions:
                phases[item.asname or item.name] = _definition(functions[item.name], phase_text, phase_file, root)
    for node in module.body:
        if isinstance(node, Function) and node.name.startswith("phase_"):
            phases[node.name] = _definition(node, text, file, root)

    calls = sorted((n for n in ast.walk(flow) if isinstance(n, ast.Call)), key=lambda n: (n.lineno, n.col_offset))
    gather_names = _concurrency_names(module)
    groups = []
    for call in calls:
        if ast.unparse(call.func) in gather_names:
            names = [phases[arg.func.id]["name"] for arg in call.args
                     if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) and arg.func.id in phases]
            groups.append({"line": call.lineno, "source": ast.get_source_segment(text, call), "phases": names})
    return {"package": package.name, "manifest": path.relative_to(root).as_posix(),
            "entrypoint": _definition(flow, text, file, root), "phases": list(phases.values()),
            "parallel_calls": groups}


def official_protocol(protocol: str, root: Path = ROOT):
    return next(((level, doc) for level in range(1, 8)
                 for doc in sorted((root / "challenges").glob(f"level-{level}-*.md"))
                 if doc.read_bytes().decode("utf-8") == protocol), None)


def official_implementation(protocol: str, root: Path = ROOT) -> dict | None:
    root = root.resolve()
    match = official_protocol(protocol, root)
    if not match:
        return None
    level, doc = match
    packages = []
    for manifest in sorted(root.glob("w[0-9][0-9]-*/pyproject.toml")):
        config = tomllib.loads(_source(manifest, root))
        if config.get("tool", {}).get("unitelabs", {}).get("workflow", {}).get("display_name") == f"Level {level}":
            try:
                packages.append(_describe_package(root, manifest, config))
            except (OSError, ValueError, SyntaxError, KeyError):
                packages.append({"package": manifest.parent.name, "manifest": manifest.relative_to(root).as_posix(),
                                 "error": "Source inspection unavailable for this package."})
    record, _ = development_status(snapshot_root(root), level)
    development = ({k: record[k] for k in ("stage", "source", "updated_at", "reason", "evidence_refs")}
                   if record else None)
    return {"level": level, "protocol_path": doc.relative_to(root).as_posix(), "packages": packages,
            "development": development, "development_path": f"evidence/development/level-{level}/status.json"}


def implementation_router(get_protocol: Callable[[str], str]) -> APIRouter:
    router = APIRouter(tags=["Workflow source"])

    @router.get("/api/experiments/{experiment_id}/official-level")
    def official_level(experiment_id: str):
        match = official_protocol(get_protocol(experiment_id))
        return {"experiment_id": experiment_id, "level": match[0] if match else None}

    @router.get("/api/experiments/{experiment_id}/implementation")
    def implementation(experiment_id: str):
        return {"experiment_id": experiment_id, "official": official_implementation(get_protocol(experiment_id))}

    return router
