import asyncio

from .workflow import five_plates_flow


def main() -> None:
    asyncio.run(five_plates_flow())


if __name__ == "__main__":
    main()
