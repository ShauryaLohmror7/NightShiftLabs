"""Run-local coordination between the two native phases in the same workflow sandbox."""

import asyncio
from pathlib import Path

ADMISSION_TIMEOUT_S = 90


def close_gate(directory: str) -> None:
    (Path(directory) / "closed").touch()


def gate_state(directory: str) -> bool:
    root = Path(directory)
    if (root / "closed").exists():
        message = "Shake finished or failed before Hettich dispatch"
        raise RuntimeError(message)
    return (root / "admitted").exists()


async def wait_for_shake(directory: str) -> None:
    async with asyncio.timeout(ADMISSION_TIMEOUT_S):
        while not gate_state(directory):  # noqa: ASYNC110 - shared across Prefect execution contexts
            await asyncio.sleep(0.05)
