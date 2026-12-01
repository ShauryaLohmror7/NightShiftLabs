import asyncio

from .workflow import standard_curve_flow


def main() -> None:
    asyncio.run(standard_curve_flow())


if __name__ == "__main__":
    main()
