"""Locate an atomically published cache; the API itself performs no remote requests."""
import json
import re
from pathlib import Path


def cache_dir(root: Path) -> Path:
    return root / "instance" / "published-evidence"


def snapshot_root(root: Path) -> Path:
    cache = cache_dir(root)
    try:
        commit = (cache / "ACTIVE").read_text().strip()
        if re.fullmatch(r"[a-f0-9]{40}", commit):
            snapshot = cache / "snapshots" / commit
            if snapshot.is_dir() and snapshot.resolve() == root.resolve() / snapshot.relative_to(root):
                return snapshot
    except (OSError, ValueError):
        pass
    return root


def feed_status(root: Path) -> dict:
    try:
        return json.loads((cache_dir(root) / "status.json").read_bytes())
    except (OSError, ValueError):
        return {"state": "checkout", "branch": "codex/a01-foundation"}
