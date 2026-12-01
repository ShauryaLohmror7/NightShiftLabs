"""
Console entrypoint for local runs.

  uv run --directory w01-hello-world workflow [--recipient NAME]
"""

import argparse
import asyncio

from .workflow import hello_world


def main() -> None:
    """Parse args and run the workflow."""

    parser = argparse.ArgumentParser(description="Run w01-hello-world locally.")
    parser.add_argument(
        "--recipient",
        default="world",
        help="Name to greet (default: %(default)s).",
    )
    args = parser.parse_args()
    asyncio.run(hello_world(recipient_name=args.recipient))


if __name__ == "__main__":
    main()
