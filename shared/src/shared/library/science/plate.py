"""Numerical primitives for observed SBS 96-well reader measurements."""

from collections.abc import Iterable, Mapping
from fractions import Fraction
from math import isfinite
from statistics import mean

WELLS = tuple(f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 13))


def number(value: object, label: str) -> Fraction:
    """Use the decimal representation of a JSON number for strict threshold comparisons."""
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError(f"{label} requires a finite number")
    return Fraction(str(value))


def validated_readings(readings: Mapping, wells: Iterable[str] = WELLS) -> dict:
    """Require exactly the requested well IDs and finite OD values, retaining input precision."""
    wells = tuple(wells)
    if not wells or len(set(wells)) != len(wells) or set(wells).difference(WELLS):
        raise ValueError("Expected distinct wells in A1 through H12")
    if not isinstance(readings, Mapping):
        raise ValueError("Expected a mapping of well IDs to measurements")
    missing, extra = set(wells).difference(readings), set(readings).difference(wells)
    if missing or extra:
        raise ValueError(f"Incorrect wells: missing {missing!r}, extra {extra!r}")
    for well in wells:
        number(readings[well], well)
    return {well: readings[well] for well in wells}


def plate_mean(readings: Mapping, wells: Iterable[str] = WELLS) -> float:
    """Average all requested measurements with equal weight."""
    return float(mean(validated_readings(readings, wells).values()))


def wash_result(barcode: str, readings: Mapping, threshold: float, wavelength_nm: int) -> dict:
    """Build the official wash RESULT from the barcode, acquired plate and protocol limit."""
    if not isinstance(barcode, str) or not barcode.strip():
        raise ValueError("Missing operator barcode")
    limit = number(threshold, "OD threshold")
    if number(wavelength_nm, "wavelength_nm") <= 0:
        raise ValueError("Wavelength must be positive")
    observed = validated_readings(readings)
    above = [well for well, od in observed.items() if number(od, well) > limit]
    return {
        "protocol": "L1",
        "plate": barcode,
        "wavelength_nm": wavelength_nm,
        "readings": observed,
        "mean": float(mean(observed.values())),
        "above_threshold": above,
        "passed": not above,
    }
