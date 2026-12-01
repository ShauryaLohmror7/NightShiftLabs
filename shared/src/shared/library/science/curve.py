"""Blank-corrected calibration and duplicate-sample analysis."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from math import sqrt
from statistics import mean

from .plate import WELLS, number, validated_readings


class UndefinedReadAgreement(ValueError):
    """Retain the raw data and null statistic when the protocol cannot select a read."""

    def __init__(self, protocol: str, barcode: str, raw: dict) -> None:
        super().__init__("read_difference_pct is null: read selection is undefined for a zero standard mean")
        self.observed = {"protocol": protocol, "plate": barcode, "raw": raw, "read_difference_pct": None}


@dataclass(frozen=True)
class PlateMap:
    """Assign the used wells on a physical plate. Other wells are empty."""

    blanks: tuple[str, ...]
    standards: Mapping[str, float]  # concentration (ng/mL) per standard well
    samples: Mapping[str, tuple[str, str]]

    def validate(self) -> None:
        if not self.blanks or not self.samples:
            raise ValueError("The map requires blanks and samples")
        concentrations = {number(x, "standard concentration") for x in self.standards.values()}
        if len(concentrations) < 2:
            raise ValueError("At least two distinct standard concentrations are required")
        wells = [*self.blanks, *self.standards]
        for sample, pair in self.samples.items():
            if not isinstance(sample, str) or not sample.strip() or len(pair) != 2:
                raise ValueError(f"Expected two wells for sample {sample!r}")
            wells.extend(pair)
        if set(wells).difference(WELLS) or len(wells) != len(set(wells)):
            raise ValueError("Plate map contains overlapping assignments or an invalid well")

    @classmethod
    def from_columns(
        cls, *, blanks: Sequence[str], standard_rows: Sequence[str], standards_by_column: Mapping[int, float],
        sample_rows: Sequence[str], sample_column_pairs: Sequence[tuple[int, int]], sample_ids: Sequence[str],
    ) -> "PlateMap":
        """Expand duplicates in the protocol's order: column pair first, then row."""
        pairs = [(f"{row}{left}", f"{row}{right}") for left, right in sample_column_pairs for row in sample_rows]
        if len(set(sample_ids)) != len(sample_ids) or len(set(standard_rows)) != len(standard_rows):
            raise ValueError("Repeated sample ID or standard row")
        standards = {f"{row}{col}": x for col, x in standards_by_column.items() for row in standard_rows}
        layout = cls(tuple(blanks), standards, dict(zip(sample_ids, pairs, strict=True)))
        layout.validate()
        return layout


def _read_difference(read_a: Mapping, read_b: Mapping, layout: PlateMap) -> Fraction | None:
    differences = []
    for well in layout.standards:
        a, b = number(read_a[well], well), number(read_b[well], well)
        if a + b == 0:
            return None
        differences.append(200 * abs(a - b) / (a + b))
    return mean(differences)


def read_difference_pct(read_a: Mapping, read_b: Mapping, layout: PlateMap) -> float | None:
    """Calculate mean standard-well relative difference; a zero denominator yields null."""
    layout.validate()
    diff = _read_difference(validated_readings(read_a), validated_readings(read_b), layout)
    return None if diff is None else float(diff)


def line_coefficients(x: Sequence[Fraction], y: Sequence[Fraction]) -> tuple[Fraction, Fraction]:
    """Fit y = slope * x + intercept by centered ordinary least squares."""
    x_mean, y_mean = mean(x), mean(y)
    ss_x = sum((v - x_mean) ** 2 for v in x)
    if not ss_x:
        raise ValueError("Line fit requires distinct x values")
    slope = sum((a - x_mean) * (b - y_mean) for a, b in zip(x, y, strict=True)) / ss_x
    return slope, y_mean - slope * x_mean


def standard_curve_result(
    barcode: str, read_a: Mapping, read_b: Mapping, layout: PlateMap, *,
    protocol: str, agreement_limit_pct: float, cv_limit_pct: float, read_choice: str | None = None,
) -> dict:
    """Quantify each pair against the fitted standards and flag extrapolation and excessive CV."""
    if not isinstance(barcode, str) or not barcode.strip():
        raise ValueError("Missing operator barcode")
    if not isinstance(protocol, str) or not protocol.strip():
        raise ValueError("Missing protocol identifier")
    layout.validate()
    raw = {"A": validated_readings(read_a), "B": validated_readings(read_b)}
    diff = _read_difference(raw["A"], raw["B"], layout)
    if diff is None:
        raise UndefinedReadAgreement(protocol, barcode, raw)
    limit, cv_limit = number(agreement_limit_pct, "agreement_limit_pct"), number(cv_limit_pct, "cv_limit_pct")
    if min(limit, cv_limit) < 0:
        raise ValueError("Percentage limits must be nonnegative")
    if diff > limit:
        if read_choice not in ("A", "B"):
            raise ValueError("An operator read choice of A or B is required")
        used = read_choice
        selected = {w: number(od, w) for w, od in raw[used].items()}
    else:
        if read_choice is not None:
            raise ValueError("An operator read choice is only valid above the agreement limit")
        used = "mean"
        selected = {w: (number(raw["A"][w], w) + number(raw["B"][w], w)) / 2 for w in WELLS}

    blank = mean(selected[w] for w in layout.blanks)
    corrected = {w: od - blank for w, od in selected.items()}
    x = [number(v, "standard concentration") for v in layout.standards.values()]
    y = [corrected[w] for w in layout.standards]
    slope, intercept = line_coefficients(x, y)
    if slope == 0:
        raise ValueError("Cannot infer concentration from a zero calibration slope")
    y_mean = mean(y)
    residual = sum((obs - (slope * conc + intercept)) ** 2 for conc, obs in zip(x, y, strict=True))
    r2 = 1 - residual / sum((obs - y_mean) ** 2 for obs in y)

    samples = {}
    low, high = min(x), max(x)
    for name, pair in layout.samples.items():
        a, b = ((corrected[w] - intercept) / slope for w in pair)
        conc = (a + b) / 2
        # For two wells, sample variance (n - 1 denominator) is (a - b)^2 / 2.
        variance = (a - b) ** 2 / 2
        # Preserve the signed mean in the protocol's sample-SD / mean formula.
        cv = None if conc == 0 else float(100 * abs(a - b) / conc) / sqrt(2)
        flags = []
        if conc < low:
            flags.append("below")
        if conc > high:
            flags.append("above")
        if conc > 0 and variance * 100**2 > (cv_limit * conc) ** 2:
            flags.append("cv")
        samples[name] = {"conc_ng_ml": float(conc), "cv_pct": cv, "flags": flags}
    return {
        "protocol": protocol, "plate": barcode, "raw": raw, "read_difference_pct": float(diff),
        "used": used, "blank": float(blank),
        "fit": {"slope": float(slope), "intercept": float(intercept), "r2": float(r2)}, "samples": samples,
    }
