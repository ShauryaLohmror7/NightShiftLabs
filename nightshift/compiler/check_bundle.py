"""Offline pre-deploy import gate for reviewed generated workflows.

Run from the repository root with the locked SDK interpreter:
    python -m nightshift.compiler.check_bundle path/to/workflow
"""

import argparse
import ast
import importlib
import json
import os
import re
import runpy
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path
from types import ModuleType
from zipfile import ZipFile


def _offline(event, args):
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "subprocess.Popen", "os.system"}:
        msg = f"External I/O during bundle inspection: {event}"
        raise RuntimeError(msg)


def _check_imports(package):
    """Catch the self-absolute import even inside a function the loader never calls."""
    for module in sorted(package.rglob("*.py")):
        for node in ast.walk(ast.parse(module.read_bytes(), filename=str(module))):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                imports = [node.module]
            else:
                continue
            if any(name.split(".")[0] == package.name for name in imports):
                location = f"{module.relative_to(package)}:{node.lineno}"
                msg = f"{location}: self-absolute import of {package.name}. Use a sibling-relative import."
                raise ValueError(msg)


def _probe_siblings(entry_module, package):
    """Resolve deferred sibling imports under Prefect's actual package name without calling any flow."""
    pending = [entry_module]
    seen = set()
    while pending:
        module = pending.pop()
        filename = getattr(module, "__file__", None)
        if not filename:
            continue
        path = Path(filename).resolve()
        if path in seen or not path.is_relative_to(package):
            continue
        seen.add(path)
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            if not isinstance(node, ast.ImportFrom) or not node.level:
                continue
            relative = "." * node.level + (node.module or "")
            try:
                target = importlib.import_module(relative, module.__package__)
                pending.append(target)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    if not hasattr(target, alias.name):
                        importlib.import_module(f"{target.__name__}.{alias.name}")
                    value = getattr(target, alias.name)
                    if isinstance(value, ModuleType):
                        pending.append(value)
            except (ImportError, AttributeError) as exc:
                msg = f"{path.relative_to(package)}:{node.lineno}: unresolved sibling import {relative}: {exc}"
                raise ValueError(msg) from exc


def _extract(workflow_dir, bundler, dependency_paths):
    # -I -S prevents PYTHONPATH, user site, editable .pth entries and startup code
    # from supplying modules which would be missing in a deployed bundle.
    sys.path.extend(json.loads(dependency_paths))
    sys.addaudithook(_offline)
    tools = runpy.run_path(bundler)
    identity = tools["load_identity"](workflow_dir)
    if not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]*", identity[k]) for k in ("name", "version")):
        msg = "Invalid project name or version for an organizer bundle"
        raise ValueError(msg)
    relative = tools["bundle_entrypoint"](workflow_dir, identity)
    root = Path.cwd() / "extracted"
    archive = tools["build_bundle"](workflow_dir, identity, "sim-1")
    with ZipFile(archive) as bundle:
        bundle.extractall(root)
    os.chdir(root)
    pkg = root / workflow_dir.name / "src" / identity["name"].replace("-", "_")
    entry_file = (root / relative.rsplit(":", 1)[0]).resolve()
    if not entry_file.is_relative_to(pkg) or not entry_file.is_file():
        msg = "Entrypoint must be a Python file inside the extracted workflow package"
        raise ValueError(msg)

    from prefect.flows import load_flow_from_entrypoint

    flow = load_flow_from_entrypoint(relative, use_placeholder_flow=False)
    _check_imports(pkg)
    # The loader registers a synthetic package at the entry file, usually "workflow".
    entry_module = next(
        module for module in tuple(sys.modules.values()) if getattr(module, "__file__", None) == str(entry_file)
    )
    _probe_siblings(entry_module, pkg)
    if any(Path(item).resolve() == pkg.parent for item in sys.path):
        msg = "Generated src directory leaked onto the deployment import path"
        raise RuntimeError(msg)
    for name, module in tuple(sys.modules.items()):
        if (name == "shared" or name.startswith("shared.")) and not Path(module.__file__).resolve().is_relative_to(
            root / "shared"
        ):
            msg = f"{name} resolved outside the extracted shared library"
            raise RuntimeError(msg)
    mode = " [local reader fixture required for execution]" if (pkg / "_mock_plan.py").is_file() else ""
    print(f"PASS {relative} ({flow.name}){mode}")  # noqa: T201


def check_bundle(workflow_dir: Path, *, timeout_s: int = 30) -> str:
    """Build and import the organizer bundle in a fresh, time-bounded subprocess."""
    workflow_dir = workflow_dir.resolve()
    bundler = Path(__file__).resolve().parents[2] / "scripts/deploy.py"
    deps = sorted({sysconfig.get_path("purelib"), sysconfig.get_path("platlib")})
    with tempfile.TemporaryDirectory(prefix="nightshift-bundle-") as tmp:
        env = {
            "HOME": tmp,
            "TMPDIR": tmp,
            "TMP": tmp,
            "TEMP": tmp,
            "PREFECT_HOME": tmp,
            "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
            "PREFECT_SERVER_ALLOW_EPHEMERAL_MODE": "false",
        }
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-B",
                    str(Path(__file__).resolve()),
                    "--probe",
                    str(workflow_dir),
                    str(bundler),
                    json.dumps(deps),
                ],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            msg = f"Bundle inspection timed out after {timeout_s}s"
            raise ValueError(msg) from exc
    if result.returncode:
        msg = result.stderr.strip() or f"Bundle inspection exited {result.returncode}"
        raise ValueError(msg)
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description="Import an extracted organizer bundle without starting the flow.")
    parser.add_argument("workflow_directory", type=Path)
    try:
        print(check_bundle(parser.parse_args().workflow_directory))  # noqa: T201
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--probe":
        try:
            _extract(Path(sys.argv[2]), sys.argv[3], sys.argv[4])
        except Exception as exc:  # noqa: BLE001 -- relay the underlying import failure to the CLI.
            sys.exit(f"{type(exc).__name__}: {exc}")
    else:
        main()
