import asyncio

from .workflow import lights_out_flow


def main() -> None:
    asyncio.run(lights_out_flow())


if __name__ == "__main__":
    main()
