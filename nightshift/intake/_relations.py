"""Recognize stated relative time windows and quantitative comparisons."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from nightshift.contracts import Quantity, Span

from ._quantities import measurements


@dataclass(frozen=True)
class TimingConstraint:
    relation: Literal["within_after", "between_after", "target_offsets"]
    anchor: str
    offsets: tuple[Quantity, ...]
    tolerance: Quantity | None
    source: Span


@dataclass(frozen=True)
class Comparison:
    operator: Literal["lt", "le", "gt", "ge"]
    threshold: Quantity
    source: Span


def _span(source: Span, match: re.Match, group: str | int = 0) -> Span:
    return Span(start=source.start + match.start(group), end=source.start + match.end(group), quote=match[group])


def _times(source: Span) -> tuple[Quantity, ...]:
    return tuple(m.quantity for m in measurements(source) if m.quantity and m.quantity.unit in {"ms", "s", "min"})


_CLOCK = r"(?:ms|s|sec(?:ond)?s?|min(?:ute)?s?)\b"
_VALUE = rf"\d+(?:\.\d+)?\s*{_CLOCK}"
_RELATIVE = re.compile(
    rf"\b(?P<kind>between|within)\s+(?P<offsets>(?:{_VALUE}|\d+)\s+and\s+{_VALUE}|{_VALUE})\s+"
    r"after\s+(?P<anchor>[^.;\n]+)", re.I,
)
_TARGETS = re.compile(
    rf"\b(?P<anchor>[A-Za-z]\w*)\s*\+\s*(?P<offsets>(?:[\d.,\s]+(?:and\s+)?)?{_VALUE})"
    rf"(?:,\s*(?:each\s+)?within\s+(?P<tolerance>{_VALUE}))?", re.I,
)


def timings(source: Span) -> Iterator[TimingConstraint]:
    for match in _RELATIVE.finditer(source.quote):
        offsets = _times(_span(source, match, "offsets"))
        between = match["kind"].lower() == "between"
        if len(offsets) == (2 if between else 1):
            yield TimingConstraint("between_after" if between else "within_after",
                                   match["anchor"].strip(), offsets, None, _span(source, match))
    for match in _TARGETS.finditer(source.quote):
        offsets = _times(_span(source, match, "offsets"))
        tolerance = _times(_span(source, match, "tolerance")) if match["tolerance"] else ()
        if offsets:
            yield TimingConstraint("target_offsets", match["anchor"], offsets,
                                   tolerance[0] if tolerance else None, _span(source, match))


_OPERATORS = (
    ("le", r"(?:must\s+)?not\s+(?:differ\s+by\s+)?(?:more\s+than|above|over)|at\s+most|no\s+more\s+than|<=|≤"),
    ("ge", r"at\s+least|(?:no|not)\s+less\s+than|not\s+(?:below|under)|>=|≥"),
    ("gt", r"above|more\s+than|over|>"),
    ("lt", r"below|less\s+than|under|<"),
)


def comparisons(source: Span) -> Iterator[Comparison]:
    for m in measurements(source):
        if not m.quantity:
            continue
        left = m.source.start - source.start
        right = m.source.end - source.start
        # Contextual OD amounts include their operator in the amount evidence.
        if m.quantity.unit == "OD":
            number = re.search(r"[+-]?(?:\d|\.\d)", m.source.quote)
            if number:
                left += number.start()
        for operator, pattern in _OPERATORS:
            if match := re.search(rf"(?:{pattern})\s*$", source.quote[:left], re.I):
                yield Comparison(operator, m.quantity,
                                 Span(start=source.start + match.start(), end=m.source.end,
                                      quote=source.quote[match.start():right]))
                break
        else:
            if match := re.match(r"\s+or\s+(more|less)\b", source.quote[right:], re.I):
                yield Comparison("ge" if match[1].lower() == "more" else "le", m.quantity,
                                 Span(start=m.source.start, end=m.source.end + match.end(),
                                      quote=source.quote[m.source.start - source.start:right + match.end()]))
