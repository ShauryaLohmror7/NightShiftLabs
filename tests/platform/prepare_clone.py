"""Overlay reviewed, committed system files onto a new clone of the published starter."""

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STARTER = "https://gitlab.com/unitelabs/events/next-experiment-hackathon-2026.git"
# These are the current system components. Level workflows and prior run records
# stay out even if the team commit contains them. Keep the starter's w01 intact.
SYSTEM_PATHS = (
    "nightshift", "shared", "contracts", "scripts", "web", "tests",
    ".brain/owners.json", ".brain/CONTRACTS.md", ".brain/ARCHITECTURE.md",
)
PROTECTED = ("shared/src/shared/devices.py", "scripts/deploy.py")


def git(repo, *args, data=None):
    return subprocess.run(
        ["git", "-C", repo, *args], input=data, stdout=subprocess.PIPE, check=True
    ).stdout


def prepare(repo, revision, starter_url, destination):
    base = git(repo, "rev-parse", "--verify", "event-v1^{commit}").decode().strip()
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").decode().strip()
    git(repo, "merge-base", "--is-ancestor", base, commit)
    if git(repo, "diff", "--name-only", base, commit, "--", *PROTECTED):
        raise ValueError("system revision changes protected files")
    paths = git(repo, "ls-tree", "-rz", commit, "--", *SYSTEM_PATHS)
    for entry in paths.split(b"\0"):
        if not entry:
            continue
        metadata, raw_path = entry.split(b"\t", 1)
        path = Path(os.fsdecode(raw_path))
        if metadata.split()[0] not in {b"100644", b"100755"}:
            raise ValueError("system export requires regular files")
        if any(part.startswith(".env") or part in {"timed-runs", ".git"} or re.fullmatch(r"w\d+-.*", part)
               for part in path.parts):
            raise ValueError("review excluded workflow, environment or evidence path inside system export")

    patch = git(repo, "diff", "--binary", "--no-ext-diff", "--no-textconv", "--no-renames",
                base, commit, "--", *SYSTEM_PATHS)
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("use a new destination")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        clone = Path(temp) / "starter"
        git(repo, "-c", "advice.detachedHead=false", "clone", "--quiet", "--no-local", "--depth=1", "--single-branch",
            "--branch", "event-v1", "--", starter_url, str(clone))
        if git(clone, "rev-parse", "HEAD").decode().strip() != base:
            raise ValueError("starter event-v1 differs from the team's published baseline")
        if patch:
            git(clone, "apply", "--index", "--binary", "-", data=patch)
        levels = [p for p in clone.iterdir() if re.fullmatch(r"w\d+-.*", p.name)]
        if {p.name for p in levels} != {"w01-hello-world"}:
            raise ValueError("starter clone must contain only the Hello World workflow")
        clone.rename(destination)
    return base, commit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", help="reviewed system commit in this repository")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--starter-url", default=STARTER, help="published starter or a trusted offline mirror")
    args = parser.parse_args()
    base, commit = prepare(ROOT, args.revision, args.starter_url, args.destination)
    print(f"Prepared {args.destination} from event-v1 {base} and system {commit}")


if __name__ == "__main__":
    main()
