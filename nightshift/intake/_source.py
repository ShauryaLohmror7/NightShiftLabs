"""Read logical blocks without normalizing the supplied Unicode text."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from nightshift.contracts import Span


@dataclass(frozen=True)
class Block:
    section: str
    source: Span
    fenced: bool = False


def blocks(text: str) -> Iterator[Block]:
    section = ""
    start = end = 0
    fence = None

    def current() -> Block:
        return Block(section, Span(start=start, end=end, quote=text[start:end]), fenced=fence is not None)

    for line in re.finditer(r"[^\r\n]*(?:\r\n?|\n|$)", text):
        value = line[0].strip()
        if fence:
            if len(value) >= len(fence) and value == fence[0] * len(value):
                if start < end:
                    yield current()
                start = end = 0
                fence = None
            elif value:
                if start == end:
                    start = line.start() + line[0].index(value)
                end = line.start() + line[0].index(value) + len(value)
            continue
        heading = re.fullmatch(r"#{1,6}\s+(.+?)\s*#*", value)
        section_label = re.fullmatch(r"(result(?:s| keys)?|output(?:s| keys)?|operator inputs)\s*:", value, re.I)
        opening = re.match(r"`{3,}|~{3,}", value)
        item = re.match(r"(?:\d+[.)]|[-*])\s+", value)
        table_row = value.startswith("|") and value.endswith("|")
        if not value or heading or section_label or opening or item or value.startswith(">") or table_row:
            if start < end:
                yield current()
            start = end = 0
        if heading or section_label:
            section = (heading or section_label)[1].casefold()
            continue
        if opening:
            fence = opening[0]
            continue
        if value.startswith(">") and len(value[1:].strip()) > 0:
            content = value[1:].strip()
            at = line.start() + line[0].index(content, line[0].index(">") + 1)
            yield Block("narrative" if section else "", Span(start=at, end=at + len(content), quote=content))
            continue
        if not value or re.fullmatch(r"[|\s:-]+", value):
            continue
        if re.match(r"\|\s*(?:field|role|wells)\s*\|", value, re.I):
            continue
        content = value[item.end():] if item else value
        if start == end:
            start = line.start() + line[0].index(value) + len(value) - len(content)
        end = line.start() + line[0].index(value) + len(value)
    if start < end:
        yield current()
