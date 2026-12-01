# /// script
# requires-python = ">=3.12"
# ///
"""Check your repository before you submit (JUDGING.md, "The gate" and "Handovers").

    uv run scripts/check.py

It checks, offline, what the gate and the handover can check without the platform:

- `.env` has TEAM_NAME and DEVICE_SET, and DEVICE_SET is a set in shared/src/shared/devices.py.
- The protected files and sections are the same as at the git tag `event-v1` (the published version).
- Each level workflow (display name `Level N`) exists once, logs a `RESULT ` line, calls `check_device()`
  (in its own code or in shared/), and has no `simulate` parameter that defaults to True.
- SUBMISSION.md exists, and each `timed-runs/level-N/usage.json` has the fields of the format.

It does not check the platform: run `uv run scripts/run.py status <run-id>` for your runs.
Exit code 0: no problem found. 1: at least one problem.
"""

import ast
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = "event-v1"
PROTECTED_FILES = ["scripts/deploy.py", "shared/src/shared/devices.py"]
PROTECTED_SECTION = "## Event Rules (The Next Experiment Hackathon)"
problems: list[str] = []


def ok(text: str) -> None:
    print(f"ok    {text}")


def bad(text: str) -> None:
    problems.append(text)
    print(f"FAIL  {text}")


def env_values() -> dict[str, str]:
    out = {}
    env = ROOT / ".env"
    if env.is_file():
        for raw in env.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            line = line.removeprefix("export ").strip()
            if "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                if key.strip() in ("TEAM_NAME", "DEVICE_SET"):  # never read the secrets
                    value = value.strip()
                    if value[:1] in "'\"" and value[:1] and value.count(value[0]) >= 2:
                        value = value[1 : value.index(value[0], 1)]
                    else:
                        value = value.split(" #", 1)[0].strip()
                    out[key.strip()] = value
    return out


def device_sets() -> dict:
    tree = ast.parse((ROOT / "shared/src/shared/devices.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign | ast.Assign):
            target = node.target if isinstance(node, ast.AnnAssign) else node.targets[0]
            if getattr(target, "id", None) == "DEVICE_SETS":
                return ast.literal_eval(node.value)
    return {}


def section(text: str) -> str | None:
    lines = text.replace("\r\n", "\n").split("\n")
    for i, line in enumerate(lines):
        if line.strip() == PROTECTED_SECTION:
            end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
            return "\n".join(x.rstrip() for x in lines[i:end]).strip()
    return None


def git_show(path: str) -> str | None:
    r = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{PUBLISHED}:{path}"], capture_output=True, text=True, check=False
    )
    return r.stdout if r.returncode == 0 else None


def check_env() -> None:
    if not (ROOT / ".env").is_file():
        bad(".env exists. Create it: cp .env.example .env, then fill it in")
        return
    env = env_values()
    sets = device_sets()
    for key in ("TEAM_NAME", "DEVICE_SET"):
        (ok if env.get(key) else bad)(f".env sets {key}")
    if env.get("TEAM_NAME") and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", env["TEAM_NAME"]):
        bad(f"TEAM_NAME {env['TEAM_NAME']!r}: use 1 to 32 lowercase letters, digits, and '-'")
    if env.get("DEVICE_SET") and env["DEVICE_SET"] not in sets:
        bad(f"DEVICE_SET {env['DEVICE_SET']!r} is not a set in devices.py ({', '.join(sets)})")


def check_protected() -> None:
    if git_show("AGENTS.md") is None:
        print(f"skip  protected files: no git tag {PUBLISHED}. Run: git fetch --tags")
        return
    for path in PROTECTED_FILES:
        same = git_show(path) is not None and git_show(path).replace("\r\n", "\n") == (
            (ROOT / path).read_text().replace("\r\n", "\n")
        )
        (ok if same else bad)(f"{path} is unchanged since {PUBLISHED}")
    same = section(git_show("AGENTS.md")) == section((ROOT / "AGENTS.md").read_text())
    (ok if same else bad)(f"AGENTS.md section 'Event Rules' is unchanged since {PUBLISHED}")


def calls_check_device(files: list[Path]) -> bool:
    for f in files:
        if f.name in ("devices.py", "_event.py"):
            continue
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and "check_device" in (
                getattr(node.func, "id", None),
                getattr(node.func, "attr", None),
            ):
                return True
    return False


def simulate_default_true(files: list[Path]) -> bool:
    for f in files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
                args = node.args.args + node.args.kwonlyargs
                defaults = [None] * (len(node.args.args) - len(node.args.defaults)) + list(node.args.defaults)
                defaults += list(node.args.kw_defaults)
                for arg, default in zip(args, defaults, strict=False):
                    if arg.arg == "simulate" and isinstance(default, ast.Constant) and default.value is True:
                        return True
    return False


def check_workflows() -> None:
    shared = list((ROOT / "shared/src/shared").rglob("*.py"))
    levels: dict[str, list[Path]] = {}
    for pp in sorted(ROOT.glob("*/pyproject.toml")):
        wf = tomllib.loads(pp.read_text()).get("tool", {}).get("unitelabs", {}).get("workflow")
        if wf and re.fullmatch(r"Level [1-8]", str(wf.get("display_name", ""))):
            levels.setdefault(wf["display_name"], []).append(pp.parent)
    if not levels:
        bad("no workflow with display name 'Level 1' to 'Level 8'")
    for name, dirs in sorted(levels.items()):
        if len(dirs) > 1:
            bad(f"{name}: {len(dirs)} workflows have this display name: {[d.name for d in dirs]}")
            continue
        skip = {".venv", "venv", "tests", "__pycache__"}
        own = [f for f in dirs[0].rglob("*.py") if not skip & set(f.relative_to(dirs[0]).parts)]
        code = "".join(f.read_text(encoding="utf-8", errors="replace") for f in own + shared)
        (ok if "RESULT " in code else bad)(f"{name} ({dirs[0].name}) logs a 'RESULT ' line")
        (ok if calls_check_device(own + shared) else bad)(f"{name} ({dirs[0].name}) calls check_device()")
        (bad if simulate_default_true(own) else ok)(f"{name} ({dirs[0].name}) has no simulate=True default")


def check_submission() -> None:
    (ok if (ROOT / "SUBMISSION.md").is_file() else bad)("SUBMISSION.md exists")
    for usage in sorted(ROOT.glob("timed-runs/level-*/usage.json")):
        try:
            data = json.loads(usage.read_text())
        except json.JSONDecodeError as e:
            bad(f"{usage.relative_to(ROOT)} is not JSON: {e}")
            continue
        missing = [k for k in ("level", "model", "started", "timed_run_id", "requests") if not data.get(k)]
        rows = [r for r in data.get("requests") or [] if not {"at", "input_tokens", "output_tokens"} <= set(r)]
        if missing or rows:
            bad(f"{usage.relative_to(ROOT)}: missing {missing}, {len(rows)} requests without at/input/output tokens")
        else:
            ok(f"{usage.relative_to(ROOT)}: {len(data['requests'])} requests")


def main() -> int:
    check_env()
    check_protected()
    check_workflows()
    check_submission()
    print(f"\n{len(problems)} problem(s)." if problems else "\nNo problem found.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
