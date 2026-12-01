"""Publish source manifests for installed official workflows and optional local pytest results.

From a checkout, run python -m nightshift.evidence.manifest [--level N] [--junit N=report.xml].
The default destination is evidence/development; artifact paths are relative to that directory.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

from nightshift.intake import extract_spec

from .archive import ArtifactArchive, atomic, json_bytes, locked

_EXCLUDED = {
    ".git",
    ".venv",
    "venv",
    "env",
    ".tox",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "node_modules",
    "checkpoints",
    "logs",
    ".DS_Store",
    "context.json",
}


def _excluded(path: Path) -> bool:
    return any(part.startswith(".env") or part in _EXCLUDED for part in path.parts)


def _read(root: Path, relative: Path) -> bytes:
    path = root / relative
    if relative.is_absolute() or ".." in relative.parts or _excluded(relative) or path.resolve() != path:
        msg = f"Expected a regular source file inside the checkout: {relative}"
        raise ValueError(msg)
    if not path.is_file():
        msg = f"Missing source file: {relative}"
        raise ValueError(msg)
    return path.read_bytes()


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], check=True, stdout=subprocess.PIPE).stdout


def discover(root: Path) -> dict[int, Path]:
    """Discover packages using their workflow display name, independent of status registers."""
    levels = {}
    for config in sorted(root.glob("*/pyproject.toml")):
        path = config.relative_to(root)
        if _excluded(path):
            continue
        meta = tomllib.loads(_read(root, path).decode()).get("tool", {}).get("unitelabs", {}).get("workflow", {})
        match = re.fullmatch(r"Level ([1-9][0-9]*)", meta.get("display_name", ""))
        if match:
            level = int(match[1])
            if level in levels:
                msg = f"Multiple packages declare Level {level}"
                raise ValueError(msg)
            levels[level] = path.parent
    return levels


def _files(root: Path, directory: Path, revision: str) -> tuple[list[dict], list[dict], dict]:
    """Pin matching file bytes to Git; preserve unpublished text edits inline, except lockfiles."""
    tree = _git(root, "ls-tree", "-rz", revision, "--", str(directory))
    blobs = {}
    for entry in tree.split(b"\0"):
        if entry:
            header, name = entry.split(b"\t", 1)
            mode, kind, oid = header.decode().split()
            if kind == "blob":
                blobs[os.fsdecode(name)] = (mode, oid)

    names = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", str(directory))
    records, phases, config = [], [], {}
    for name in sorted(set(filter(None, names.split(b"\0")))):
        path = Path(os.fsdecode(name))
        if _excluded(path):
            continue
        if not (root / path).exists() and not (root / path).is_symlink():
            continue
        data = _read(root, path)
        mode = "100755" if (root / path).stat().st_mode & stat.S_IXUSR else "100644"
        digest = hashlib.sha256(data).hexdigest()
        record = {"path": path.as_posix(), "sha256": digest, "size_bytes": len(data), "mode": mode}
        blob_hash = hashlib.new("sha1" if len(revision) == 40 else "sha256")
        blob_hash.update(f"blob {len(data)}\0".encode())
        blob_hash.update(data)
        git_file = blobs.get(path.as_posix())
        if git_file and blob_hash.hexdigest() == git_file[1]:
            record["git_blob"] = git_file[1]
        elif path.name.endswith(".lock"):
            msg = f"Commit {path} before publishing; its exact bytes have no reference at {revision}."
            raise ValueError(msg)
        else:
            try:
                record["working_tree_text"] = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                msg = f"Commit binary source {path} to provide a reproducible Git reference."
                raise ValueError(msg) from exc
        records.append(record)
        if path == directory / "pyproject.toml":
            config = tomllib.loads(data.decode())
        if path.is_relative_to(directory / "src") and path.suffix == ".py":
            phases.extend(_phase_refs(path, data, digest))
    return records, phases, config


def _phase_refs(path: Path, data: bytes, digest: str) -> list[dict]:
    phases = []
    for node in ast.parse(data, filename=str(path)).body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", None)
            if name != "phase" and not (name == "flow" and node.name.startswith("phase_")):
                continue
            phases.append(
                {
                    "path": path.as_posix(),
                    "symbol": node.name,
                    "line": decorator.lineno,
                    "end_line": node.end_lineno,
                    "source_sha256": digest,
                }
            )
    return phases


def _contents_digest(records: list[dict]) -> str:
    inventory = [{key: file[key] for key in ("path", "mode", "sha256")} for file in records]
    return hashlib.sha256(json_bytes(inventory)).hexdigest()


def _duration(value: str | None) -> float | None:
    if value is None:
        return None
    seconds = float(value)
    if seconds < 0 or not math.isfinite(seconds):
        msg = "Invalid JUnit duration"
        raise ValueError(msg)
    return seconds


def read_junit(path: Path) -> dict:
    """Import observations only; never archive captured stdout, failure traces or environment properties."""
    resolved = path.resolve(strict=True)
    if _excluded(path) or _excluded(resolved) or resolved.suffix.lower() != ".xml":
        msg = "Expected a JUnit XML file"
        raise ValueError(msg)
    raw = resolved.read_bytes()
    root = ET.fromstring(raw)
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if root.tag not in {"testsuite", "testsuites"}:
        msg = "Expected JUnit testsuite or testsuites"
        raise ValueError(msg)
    cases = []
    suites = []
    for suite in root.iter("testsuite"):
        suites.append(
            {"name": suite.get("name"), "timestamp": suite.get("timestamp"), "duration_s": _duration(suite.get("time"))}
        )
        if not suite.findall("testsuite") and int(suite.get("tests", "0")) and not suite.findall("testcase"):
            msg = "JUnit declares tests but is missing testcase records"
            raise ValueError(msg)
        for case in suite.findall("testcase"):
            if not case.get("name"):
                msg = "JUnit testcase has no name"
                raise ValueError(msg)
            outcome = "passed"
            for tag, outcome_name in (("error", "error"), ("failure", "failed"), ("skipped", "skipped")):
                if case.find(tag) is not None:
                    outcome = outcome_name
                    break
            cases.append(
                {
                    "suite": suite.get("name"),
                    "classname": case.get("classname"),
                    "name": case.attrib["name"],
                    "outcome": outcome,
                    "duration_s": _duration(case.get("time")),
                }
            )
    if not suites:
        msg = "JUnit report has no testsuite"
        raise ValueError(msg)
    counts = {name: sum(c["outcome"] == name for c in cases) for name in ("passed", "failed", "error", "skipped")}
    return {
        "source": "local_mock",
        "format": "pytest_junit_xml",
        "association": "caller_supplied",
        "xml_sha256": hashlib.sha256(raw).hexdigest(),
        "suites": suites,
        "counts": counts,
        "cases": cases,
    }


def _record(archive: ArtifactArchive, stream: str, kind: str, source: str, payload: dict) -> dict:
    entry = archive.record(stream, kind, payload, source=source)
    if hashlib.sha256((archive.root / entry["artifact"]).read_bytes()).hexdigest() != entry["sha256"]:
        msg = f"Corrupt archived object {entry['sha256']}"
        raise ValueError(msg)
    return {key: entry[key] for key in ("kind", "source", "sha256", "artifact")}


def _protocol(root: Path, level: int, override: Path | None) -> Path:
    if override is not None:
        return override
    matches = sorted((root / "challenges").glob(f"level-{level}-*.md"))
    if len(matches) != 1:
        msg = f"Expected one official Level {level} protocol; specify --protocol {level}=RELATIVE_PATH"
        raise ValueError(msg)
    if matches[0].name.endswith("-unseen.md"):
        msg = f"The unseen briefing is not a protocol. Supply the official request with --protocol {level}=PATH"
        raise ValueError(msg)
    return matches[0].relative_to(root)


def publish(root: Path, development: Path, *, levels=(), junit=None, protocols=None) -> list[Path]:
    """Publish one atomic, status-independent index per selected level."""
    root = root.resolve()
    if Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel")).strip()).resolve() != root:
        msg = "--repo must name a Git checkout root"
        raise ValueError(msg)
    revision = _git(root, "rev-parse", "HEAD").decode().strip()
    packages = discover(root)
    selected = sorted(set(levels) or set(packages))
    junit = junit or {}
    protocols = protocols or {}
    if set(selected) - packages.keys() or (junit.keys() | protocols.keys()) - set(selected):
        msg = "Requested level or report does not match a selected installed workflow"
        raise ValueError(msg)
    reports = {level: [read_junit(p) for p in paths] for level, paths in junit.items()}
    archive = ArtifactArchive(development)
    shared_ref = None
    shared_digest = None
    if selected and (root / "shared").is_dir():
        files, _, _ = _files(root, Path("shared"), revision)
        shared_digest = _contents_digest(files)
        shared_ref = _record(
            archive,
            "shared-package",
            "shared.package",
            "development",
            {"git_revision": revision, "contents_sha256": shared_digest, "files": files},
        )
    paths = []
    for level in selected:
        key = f"level-{level}"
        protocol = _protocol(root, level, protocols.get(level))
        raw = _read(root, protocol)
        spec = extract_spec(key, raw.decode("utf-8"))
        spec_ref = _record(archive, key + "-spec", "experiment.spec", "protocol", spec.model_dump(mode="json"))
        files, phases, config = _files(root, packages[level], revision)
        project = config["project"]
        workflow = config["tool"]["unitelabs"]["workflow"]
        if workflow["display_name"] != f"Level {level}":
            msg = f"Workflow metadata changed during capture: {packages[level]}"
            raise ValueError(msg)
        package_digest = _contents_digest(files)
        package = {
            "git_revision": revision,
            "contents_sha256": package_digest,
            "directory": packages[level].as_posix(),
            "project": project["name"],
            "version": project["version"],
            "display_name": workflow["display_name"],
            "entrypoint": workflow["entrypoint"],
            "files": files,
            "phases": phases,
            "shared_package": shared_ref,
        }
        workflow_ref = _record(archive, key + "-package", "workflow.source", "development", package)
        inputs = {"package_sha256": package_digest, "shared_sha256": shared_digest, "spec_sha256": spec_ref["sha256"]}
        index = development / key / "artifacts.json"
        with locked(index.parent):
            previous = json.loads(index.read_bytes()) if index.exists() else {}
            validation = []
            if previous.get("inputs") == inputs:
                validation = list(previous["local_validation"])
            for report in reports.get(level, []):
                # Scoped invocations often omit the package from classnames. Honor the explicit
                # level binding unless the XML itself identifies a different installed package.
                other_packages = {p.name for n, p in packages.items() if n != level}
                if any((case["classname"] or "").split(".")[0] in other_packages for case in report["cases"]):
                    msg = f"JUnit report includes a different workflow package; supply a Level {level} report."
                    raise ValueError(msg)
                ref = _record(archive, key + "-pytest-" + report["xml_sha256"], "pytest.junit", "local_mock", report)
                if ref not in validation:
                    validation.append(ref)
            manifest = {
                "schema_version": "1",
                "kind": "workflow.source_manifest",
                "source": "development",
                "level": level,
                "git_revision": revision,
                "protocol": {"path": protocol.as_posix(), "sha256": hashlib.sha256(raw).hexdigest()},
                "spec": spec_ref,
                "workflow": workflow_ref,
                "inputs": inputs,
                "local_validation": validation,
            }
            ref = _record(archive, key + "-manifests", "workflow.source_manifest", "development", manifest)
            atomic(index, json_bytes({**manifest, "manifest": ref}) + b"\n")
        paths.append(index)
    return paths


def _bindings(values: list[str], *, multiple=False):
    result = {}
    for pair in values:
        level, sep, path = pair.partition("=")
        if not sep or not path or not level.isdecimal():
            msg = f"Expected LEVEL=PATH, got {pair!r}"
            raise ValueError(msg)
        if multiple:
            result.setdefault(int(level), []).append(Path(path))
        elif int(level) not in result:
            result[int(level)] = Path(path)
        else:
            msg = f"Duplicate protocol binding for Level {level}"
            raise ValueError(msg)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Git checkout root (default: current directory)")
    parser.add_argument(
        "--output", type=Path, help="development archive directory (default: REPO/evidence/development)"
    )
    parser.add_argument("--level", type=int, action="append", default=[], help="select one installed level; repeatable")
    parser.add_argument(
        "--junit", action="append", default=[], metavar="LEVEL=XML", help="level-scoped local pytest report"
    )
    parser.add_argument(
        "--protocol", action="append", default=[], metavar="LEVEL=PATH", help="official request in checkout"
    )
    args = parser.parse_args(argv)
    try:
        paths = publish(
            args.repo,
            args.output or args.repo / "evidence" / "development",
            levels=args.level,
            junit=_bindings(args.junit, multiple=True),
            protocols=_bindings(args.protocol),
        )
    except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"manifest: {exc}\n")
    for path in paths:
        print(path)  # noqa: T201 - CLI output
    return 0


if __name__ == "__main__":
    sys.exit(main())
