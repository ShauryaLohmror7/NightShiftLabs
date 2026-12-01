import asyncio

from .workflow import manual_read_flow


def main() -> None:
    asyncio.run(manual_read_flow())


if __name__ == "__main__":
    main()
