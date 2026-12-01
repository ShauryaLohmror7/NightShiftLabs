"""Recognize explicit form declarations and RESULT shapes."""

import json
import re
from dataclasses import dataclass
from typing import Literal

from nightshift.contracts import Span

from ._source import Block

FieldType = Literal["text", "number", "boolean", "choice"]
_NAME = r"[A-Za-z_][\w-]*"


@dataclass(frozen=True)
class OperatorInput:
    name: str
    field_type: FieldType
    choices: tuple[str, ...]
    when: str
    source: Span


@dataclass(frozen=True)
class ResultShape:
    keys: tuple[str, ...]
    source: Span
    qualifier: Span | None = None


def _names(cell: str) -> list[str]:
    cell = cell.strip().replace("`", "")
    if re.fullmatch(_NAME, cell):
        return [cell]
    bounds = re.fullmatch(r"([a-zA-Z_]\w*?)(\d+)\s+(?:to|through)\s+\1(\d+)", cell, re.I)
    if bounds:
        low, high = map(int, bounds.groups()[1:])
        if low <= high < low + 1024:
            width = len(bounds[2]) if bounds[2].startswith("0") else 0
            return [f"{bounds[1]}{i:0{width}d}" for i in range(low, high + 1)]
    return []


def undeclared_inputs(clauses: list[Span], declarations: list[OperatorInput]) -> list[str]:
    """Report explicit requests for named fields whose form type is missing or contradictory."""
    definitions = {}
    questions = []
    for field in declarations:
        definition = (field.field_type, field.choices)
        if definitions.setdefault(field.name, definition) != definition:
            questions.append(f"Clarify the conflicting declarations for operator field “{field.name}”.")
    for clause in clauses:
        for match in re.finditer(rf"\b(?:ask(?: the operator)? for|collect|enter)\s+`({_NAME})`", clause.quote, re.I):
            if match[1] not in definitions:
                questions.append(f"Which input type or choices apply to operator field “{match[1]}”?")
    return questions


def fields(block: Block) -> tuple[list[OperatorInput], list[str]]:
    line = block.source.quote
    if block.fenced:
        return [], []
    if line.startswith("|") and "operator" in block.section:
        cells = [part.strip() for part in line.strip("|").split("|")]
        if len(cells) != 3:
            return [], [f"Clarify the operator field declaration at offset {block.source.start}."]
        label, type_text, when = cells
    else:
        # Explicit prose declarations, e.g. "Ask for `lot` (text) before loading."
        match = re.search(
            rf"\b(?:ask(?: the operator)? for|collect|enter)\s+`?({_NAME})`?\s*\(([^)]+)\)([^.!?]*)",
            line, re.I,
        )
        if not match:
            return [], []
        label, type_text, when = match.groups()
        when = when.strip()
    names = _names(label)
    kind = type_text.lower()
    choices = ()
    if kind.startswith("choice:"):
        kind = "choice"
        choices = tuple(re.findall(r"`([^`]+)`", type_text))
        if not choices:
            choices = tuple(value.strip() for value in re.split(r"\s+or\s+|,\s*", type_text.split(":", 1)[1]))
    elif kind in {"yes/no", "bool", "boolean"}:
        kind = "boolean"
    missing_choices = kind == "choice" and (not choices or not all(choices))
    if not names or kind not in {"text", "number", "boolean", "choice"} or missing_choices:
        return [], [f"Clarify the operator field name, type or allowed choices at offset {block.source.start}."]
    return [OperatorInput(name, kind, choices, when, block.source) for name in names], []


# The complete value must be a list of identifiers. Never guess keys from prose.
_KEY = rf'(?:`{_NAME}`|"{_NAME}"|\'{_NAME}\'|{_NAME})'
_KEYS = re.compile(rf"{_KEY}(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+){_KEY})*\Z", re.I)
_LABEL = re.compile(
    r"\b(?:(?:result|output)(?:\s+json)?\s+(?:keys|fields)(?:\s+(?:are|named))?"
    r"|(?:return|report|log|with|under)\s+(?:the\s+)?(?:keys|fields)|(?:return|report|log)\s+(?=[`\"])"
    r"|(?:RESULT|OUTPUT)(?:\s+(?:should|must))?\s+(?:contains?|includes?)\s+"
    r"|(?:RESULT|OUTPUT)\s*(?=[:{]))\s*:?\s*", re.I,
)


def result_shape(block: Block, qualifier: Span | None) -> tuple[ResultShape | None, str | None]:
    source = block.source
    is_result = block.section in {"result", "results", "output", "outputs", "result keys", "output keys"}
    label = _LABEL.search(source.quote)
    if block.fenced and not is_result:
        return None, None
    if not is_result and not label:
        return None, None
    value = source.quote[label.end():] if label and not block.fenced else source.quote
    value = value.strip()
    if value.startswith("{"):
        try:
            def unique(pairs: list) -> dict:
                if len({k for k, _ in pairs}) != len(pairs):
                    raise ValueError("duplicate key")
                return dict(pairs)
            obj, end = json.JSONDecoder(object_pairs_hook=unique).raw_decode(value)
            if value[end:].strip() not in {"", "."}:
                raise ValueError("trailing text")
            keys = tuple(obj)
            if any(not key.strip() for key in keys):
                raise ValueError("empty key")
        except ValueError:
            return None, f"Clarify the RESULT JSON object at offset {source.start}."
    elif label or block.section in {"result keys", "output keys"}:
        value = re.split(r"\.(?:\s|$)", value, maxsplit=1)[0].strip()
        if not _KEYS.fullmatch(value):
            return None, f"Specify the exact RESULT key names at offset {source.start}."
        keys = tuple(token.strip("`\"'") for token in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", value))
    else:
        return None, None
    return ResultShape(keys, source, qualifier), None
