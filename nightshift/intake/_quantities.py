"""Attach units only to literal quantities or an explicitly shared unit."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from math import isfinite

from nightshift.contracts import Quantity, Span, Unit

# Order longer spellings before shorter ones. Preserve the spelling in Span.
_UNITS: dict[Unit, str] = {
    "ng/mL": r"ng\s*/\s*ml",
    "OD/min": r"OD\s*/\s*min",
    "degC": r"°\s*C|degrees?\s+Celsius|degC",
    "xg": r"[×x]\s*g\b|RCF\b",
    "s": r"seconds?|secs?|s",
    "ms": r"milliseconds?|ms",
    "min": r"minutes?|mins?",
    "nm": r"nanomet(?:er|re)s?|(?-i:nm)",
    "rpm": r"rpm",
    "g": r"grams?|g",
    "mm": r"millimet(?:er|re)s?|(?-i:mm)",
    "N": r"newtons?|(?-i:N)",
    "%": r"%|percent",
    "OD": r"OD",
}
_NUMBER = r"[+−-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
_SEPARATOR = r"(?:,\s+(?:and\s+)?|\s+(?:and|or|to)\s+|\s*[-–…]\s*)"
_VALUE_PART = re.compile(rf"({_NUMBER})(?:{_SEPARATOR}|$)")
_PREFIX = rf"(?<![\w.])(?P<values>{_NUMBER}(?:{_SEPARATOR}{_NUMBER})*)\s*"
_UNITS_PATTERN = "|".join(f"(?P<u{i}>{p})" for i, p in enumerate(_UNITS.values()))
# Consume unknown unit suffixes as a whole; never interpret mg/mL as g or s/unit as s.
_UNSUPPORTED = (
    r"(?:[mkµμunp]?[gLlMm]|[kM]?Hz|[mµμ]g|hours?|hrs?|h|°\s*[FK]|kelvin|fahrenheit|"
    r"[A-Za-z]+lit(?:er|re)s?)"
)
_PATTERN = re.compile(_PREFIX + rf"(?P<unit>{_UNITS_PATTERN}|{_UNSUPPORTED})(?:\s*/\s*\w+)?(?![\w/])", re.I)
_OD = re.compile(rf"(?:optical\s+density|\bOD)\s+(?:above|below|of|over|under|[<>]=?)\s+(?P<value>{_NUMBER})", re.I)


@dataclass(frozen=True)
class Measurement:
    source: Span
    quantity: Quantity | None


def measurements(source: Span) -> Iterator[Measurement]:
    def make(start: int, end: int, number: str, unit: Unit | None, factor: float = 1.0) -> Measurement:
        span = Span(start=source.start + start, end=source.start + end, quote=source.quote[start:end])
        value = float(number.replace(",", "").replace("−", "-")) * factor
        quantity = Quantity(value=value, unit=unit) if unit is not None and isfinite(value) else None
        return Measurement(span, quantity)

    for match in _PATTERN.finditer(source.quote):
        unit = next((name for i, name in enumerate(_UNITS) if match[f"u{i}"] is not None), None)
        if match.end("unit") != match.end():
            unit = None
        # Canonical v1 units keep the original spelling in the source span.
        spelling = re.sub(r"\s+", "", source.quote[match.start("unit"):match.end()])
        factor = 1.0
        if spelling in {"g/L", "g/l"}:
            unit, factor = "ng/mL", 1_000_000.0
        elif spelling.casefold() in {"hours", "hour", "hrs", "hr", "h"}:
            unit, factor = "min", 60.0
        for number in _VALUE_PART.finditer(match["values"]):
            # For a shared trailing unit, include that unit in every evidence span.
            yield make(match.start("values") + number.start(), match.end(), number[1], unit, factor)
    for match in _OD.finditer(source.quote):
        yield make(*match.span(), match["value"], "OD")
