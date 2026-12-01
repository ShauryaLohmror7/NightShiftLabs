import asyncio

from .workflow import kinetic_read_flow


def main() -> None:
    asyncio.run(kinetic_read_flow())


if __name__ == "__main__":
    main()
