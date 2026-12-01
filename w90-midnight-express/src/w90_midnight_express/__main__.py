import asyncio

from .workflow import midnight_express_flow


def main() -> None:
    asyncio.run(midnight_express_flow())


if __name__ == "__main__":
    main()
