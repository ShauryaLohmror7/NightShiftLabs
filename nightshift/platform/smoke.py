"""Read the controller's published smoke receipts, independent of challenge scores."""
import json
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter

from .inventory import inventory_router
from .feed import feed_status, snapshot_root


def smoke_router(root: Path = Path(__file__).resolve().parents[2]) -> APIRouter:
    router = APIRouter(prefix="/api/platform")

    @router.get("/feed")
    def status():
        return feed_status(root)

    @router.get("/smoke")
    def smoke():
        records = []
        directory = snapshot_root(root) / "evidence" / "platform" / "smoke"
        for path in sorted(directory.glob("*.json")):
            try:
                if path.is_symlink() or directory.is_symlink():
                    continue
                row = json.loads(path.read_bytes())
                if (row["source"] != "platform" or row["platform_run_id"] != str(UUID(path.stem))
                        or row["workflow_slug"] != "w01-hello-world"):
                    continue
                records.append({key: row.get(key) for key in ("platform_run_id", "status", "start_time", "end_time",
                                                              "team_name", "device_set", "workflow_slug")})
            except (ValueError, KeyError, TypeError, OSError):
                continue
        return records

    router.include_router(inventory_router(root))
    return router
