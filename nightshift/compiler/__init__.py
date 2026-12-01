"""Compile a Guardian-approved plan into a standalone UniteLabs workflow package."""

import json
import keyword
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from nightshift.contracts import (
    ErrorEnvelope,
    ExperimentSpec,
    Schedule,
    ValidationIssue,
    ValidationResult,
    WorkflowPlan,
)

from ._generate import CodeLocation, generate
from ._templates import Rejected, require

__all__ = ["CodeLocation", "CompiledWorkflow", "compile_plan"]


@dataclass(frozen=True)
class CompiledWorkflow:
    experiment_id: str
    plan_version: str
    directory: Path
    files: tuple[Path, ...]
    action_map: dict[str, CodeLocation]


def _manifest(slug, pkg, display_name):
    return f'''[project]
name = "{slug}"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["shared", "unitelabs-sdk[automate]~=0.23.0"]

[project.scripts]
workflow = "{pkg}.__main__:main"

[tool.unitelabs.workflow]
display_name = {json.dumps(display_name, ensure_ascii=False)}
entrypoint = "workflow.py:compiled_flow"
tags = []

[tool.uv]
prerelease = "if-necessary-or-explicit"

[[tool.uv.index]]
name = "unitelabs"
url = "https://gitlab.com/api/v4/groups/1009252/-/packages/pypi/simple"
authenticate = "auto"

[tool.uv.sources]
shared = {{ path = "../shared", editable = true }}
unitelabs-sdk = {{ index = "unitelabs" }}

[build-system]
requires = ["uv_build>=0.4,<0.10"]
build-backend = "uv_build"
'''


def compile_plan(
    spec: ExperimentSpec,
    plan: WorkflowPlan,
    validation: ValidationResult,
    output_dir: Path | str,
    *,
    display_name: str | None = None,
    local_reader_mock: bool = False,
    schedule: Schedule | None = None,
) -> CompiledWorkflow | ErrorEnvelope:
    """Write a new or empty workflow directory beside shared/. Never launch or deploy.

    The destination basename supplies the project slug. The controller can supply the
    organizer's display name independently of the experiment ID. Team tagging and
    assignment injection belong to the unchanged official deploy script. local_reader_mock
    generates a fixture-bound workflow for in-process verification. It requires the
    compiler's local reader binding at runtime. Pass the same optional schedule used
    in Guardian validation to enforce its completion order. Estimated offsets do
    not establish real-time deadlines.
    """
    path = Path(output_dir)
    try:
        require(spec.experiment_id == plan.experiment_id, "Experiment and plan IDs differ")
        require(
            validation.status == "passed" and validation.plan_version == plan.plan_version,
            "Compilation requires a passed verdict on this plan version",
        )
        reader_ids = {a.action_id for a in plan.actions if a.kind == "device" and "reader" in a.resources}
        for issue in validation.issues:
            if (
                local_reader_mock
                and issue.rule_id == "guard.recheck"
                and issue.action_id in reader_ids
                and isinstance(issue.actual, dict)
                and issue.actual.get("source") == "local_mock"
            ):
                continue
            if issue.rule_id.startswith("guard."):
                return ErrorEnvelope(
                    code="unbound_runtime_guard",
                    message=f"{issue.rule_id} requires a reviewed dispatch-time guard adapter",
                    issues=(issue,),
                )
        require(not spec.ambiguities, "Experiment has unresolved ambiguities")
        requirements = {r.requirement_id for r in spec.requirements}
        cited = {rid for a in plan.actions for rid in a.requirement_ids}
        require(cited == requirements, "Plan citations must cover the spec and reference known requirements")
        slug = path.name
        require(re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", slug), "Destination needs a lowercase project slug")
        pkg = slug.replace("-", "_")
        require(
            not keyword.iskeyword(pkg)
            and pkg not in sys.stdlib_module_names
            and pkg not in {"shared", "unitelabs", "nightshift", "prefect", "pydantic"},
            "Project name would conflict with a Python module",
        )
        name = spec.experiment_id if display_name is None else display_name
        require(isinstance(name, str) and name.strip() and name.isprintable(), "Invalid workflow display name")
        files, action_map = generate(spec, plan, pkg, name, local_reader_mock=local_reader_mock, schedule=schedule)
        if local_reader_mock:
            files[f"src/{pkg}/_mock_plan.py"] = (
                '"""Local reader fixture boundary. The deploy bundle has no host fixture."""\n'
                "import sys\n\n"
                f"SPEC_JSON = {spec.model_dump_json()!r}\n"
                f"PLAN_JSON = {plan.model_dump_json()!r}\n\n\n"
                "def checked_reader(action_id):\n"
                "    # bind_local_reader loads the host and installs its run-local fixture.\n"
                "    host = sys.modules.get('nightshift.compiler.local_reader')\n"
                "    if host is None:\n"
                "        raise RuntimeError('Local reader workflow requires an explicitly bound fixture')\n"
                "    return host.checked_reader_json(SPEC_JSON, PLAN_JSON, action_id)\n"
            )
        files[f"src/{pkg}/__init__.py"] = '"""Compiled UniteLabs workflow."""\n'
        files[f"src/{pkg}/__main__.py"] = (
            "import asyncio\n\nfrom .workflow import compiled_flow\n\n\ndef main():\n"
            "    asyncio.run(compiled_flow())\n\n\nif __name__ == '__main__':\n    main()\n"
        )
        for filename, code in files.items():
            compile(code, filename, "exec")
        files["pyproject.toml"] = _manifest(slug, pkg, name)
        require(
            not path.is_symlink() and (not path.exists() or (path.is_dir() and not any(path.iterdir()))),
            "Destination must be new or empty",
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent, prefix=".compile-") as tmp:
            stage = Path(tmp) / slug
            for filename, code in files.items():
                target = stage / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(code, encoding="utf-8")
            stage.rename(path)
    except Rejected as error:
        issue = ValidationIssue(
            rule_id="compiler.template",
            severity="error",
            action_id=error.action_id,
            expected="reviewed executable template",
            actual=str(error),
            source_ref=plan.plan_version,
            remediation="Revise the plan or supply a reviewed template.",
        )
        return ErrorEnvelope(code="compile_rejected", message=str(error), issues=(issue,))
    except OSError as error:
        return ErrorEnvelope(code="compile_io", message=f"Could not publish workflow package: {error}")
    return CompiledWorkflow(spec.experiment_id, plan.plan_version, path, tuple(path / f for f in files), action_map)
