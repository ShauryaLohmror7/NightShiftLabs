"""
Workflow 01: Hello World

Simplest possible workflow — logs SDK version information and a greeting.
Use this as a sanity check that the environment and SDK are installed correctly.

No phases: this workflow is trivially simple (pure logging, no hardware).
"""

from unitelabs.sdk import __version__ as sdk_version
from unitelabs.sdk import get_logger, workflow


@workflow(name="Hello World")
async def hello_world(recipient_name: str = "world") -> None:
    """
    Log a greeting and SDK version info to confirm the environment works.

    Args:
      recipient_name: Name to greet (default: "world").
    """

    logger = get_logger()
    logger.info(f"Hello, {recipient_name}!")
    logger.info(f"UniteLabs SDK: {sdk_version}")
