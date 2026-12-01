"""Per-well rates against observed read start times."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from fractions import Fraction
from statistics import mean

from .curve import line_coefficients
from .plate import WELLS, number, validated_readings


def kinetic_rates(
    reads: Sequence[Mapping], *, expected_count: int, wells: Sequence[str] = WELLS,
    start_windows_s: Sequence[tuple[float, float]] | None = None,
) -> dict:
    """Fit OD/min and optionally check inclusive read windows in seconds after the first start.

    Supply one window for each subsequent read when the protocol specifies timing limits.
    """
    if len(reads) != expected_count or len(reads) < 2:
        raise ValueError(f"Require all {expected_count} protocol reads and at least two observations")
    times = []
    plates = []
    for idx, read in enumerate(reads, start=1):
        if not isinstance(read, Mapping) or not isinstance(read.get("at"), str):
            raise ValueError(f"Missing actual start timestamp on read {idx}")
        at = datetime.fromisoformat(read["at"])
        if at.utcoffset() != timedelta(0):
            raise ValueError(f"Expected UTC start timestamp on read {idx}")
        if times and at <= times[-1]:
            raise ValueError("Read start times must increase strictly in acquisition order")
        times.append(at)
        plates.append(validated_readings(read.get("readings"), wells))

    elapsed = [Fraction((at - times[0]) // timedelta(microseconds=1), 1_000_000) for at in times]
    if start_windows_s is not None:
        for idx, (actual, (low, high)) in enumerate(zip(elapsed[1:], start_windows_s, strict=True), start=2):
            if not number(low, "earliest_s") <= actual <= number(high, "latest_s"):
                raise ValueError(f"Read {idx} started at {float(actual)} s outside [{low}, {high}] s after T0")
    minutes = [seconds / 60 for seconds in elapsed]
    slopes = {}
    for well in wells:
        slopes[well], _ = line_coefficients(minutes, [number(plate[well], well) for plate in plates])
    return {"rates": {well: float(rate) for well, rate in slopes.items()}, "mean_rate": float(mean(slopes.values()))}
