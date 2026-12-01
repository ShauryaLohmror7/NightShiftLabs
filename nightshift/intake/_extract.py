"""Build the canonical immutable experiment spec and its source-indexed intake view."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from nightshift.contracts import ExperimentSpec, Requirement, Span

from ._fields import OperatorInput, ResultShape, fields, result_shape, undeclared_inputs
from ._quantities import measurements
from ._relations import Comparison, TimingConstraint, comparisons, timings
from ._source import Block, blocks

Role = Literal["instruction", "context", "operator", "timing", "condition", "result", "plate_map", "example"]


@dataclass(frozen=True)
class Clause:
    requirement_id: str
    source: Span
    roles: tuple[Role, ...]


@dataclass(frozen=True)
class Intake:
    spec: ExperimentSpec
    clauses: tuple[Clause, ...]
    operator_inputs: tuple[OperatorInput, ...]
    result_shapes: tuple[ResultShape, ...]
    timings: tuple[TimingConstraint, ...]
    comparisons: tuple[Comparison, ...]


_TIMING = re.compile(
    r"\b(within|after|before|until|overlap|parallel|at the same time|between|time[s]? of|"
    r"start times?|standstill|at speed|makespan|T0)\b|\d\s*(?:s|ms|min|seconds?|minutes?)\b", re.I,
)
_CONDITION = re.compile(
    r"\b(if|otherwise|unless|until|only when|only after|when|at least|at most|above|below|"
    r"between|more than|or more|or less|must be balanced|do not|except)\b|[<>]=?", re.I,
)
_VAGUE = re.compile(
    r"\b(?:TBD|unspecified|unknown setting|as usual|usual (?:settings?|speed|duration)|briefly|"
    r"for a while|for a bit|room temperature|appropriate (?:speed|temperature|duration))\b|\?{2,}", re.I,
)
_MIX = re.compile(r"(?:please\s+)?(?:shake|mix|centrifuge|spin)\b", re.I)
_READ = re.compile(r"(?:please\s+)?(?:read|measure)\b", re.I)
_RUN = re.compile(
    r"\b(mix|shake|spin|centrifuge|read|measure|wait|hold|retract|extend|move|record|count|"
    r"transfer|calculate|compute|inspect|ask|collect|incubate|warm|cool|heat|add|weigh|store|load|unload)\b", re.I,
)


def _classify(block: Block) -> tuple[Role, ...]:
    quote = block.source.quote
    if block.section in {"result", "results", "output", "outputs", "result keys", "output keys"}:
        primary = "result"
    elif block.fenced or block.section in {
        "devices", "materials", "purpose", "the bench", "workflow", "total time", "narrative",
    }:
        primary = "context"
    elif block.section == "plate map":
        primary = "plate_map"
    elif block.section.startswith("operator"):
        primary = "operator"
    else:
        primary = "instruction"
    roles = [primary]
    if block.fenced:
        roles.append("example")
    else:
        if _TIMING.search(quote):
            roles.append("timing")
        if _CONDITION.search(quote):
            roles.append("condition")
        if primary != "operator" and re.search(r"\b(operator|ask|confirm)\b", quote, re.I):
            roles.append("operator")
    return tuple(roles)


def _plain_sentences(block: Block) -> Iterator[Block]:
    if block.section or block.fenced:
        yield block
        return
    # Ignore sentence punctuation inside JSON strings but keep preceding commands.
    text = block.source.quote
    decoder = json.JSONDecoder()
    pos = 0
    protected_end = 0
    for token in re.finditer(r"\{|(?<=[.!?;])\s+|\s+(?=(?:RESULT|OUTPUT)(?: keys)?\s*:)", text, re.I):
        if token.start() < protected_end:
            continue
        if token[0] == "{":
            try:
                _, length = decoder.raw_decode(text[token.start():])
            except ValueError:
                # The result parser will request clarification for malformed JSON.
                protected_end = len(text)
            else:
                protected_end = token.start() + length
            continue
        segment = text[pos:token.start()]
        if segment.strip():
            yield Block("", Span(start=block.source.start + pos, end=block.source.start + token.start(), quote=segment))
        pos = token.end()
    if text[pos:].strip():
        yield Block("", Span(start=block.source.start + pos, end=block.source.end, quote=text[pos:]))


def _questions(block: Block, roles: tuple[Role, ...]) -> Iterator[str]:
    if roles[0] != "instruction":
        return
    quote = block.source.quote
    where = f"at offset {block.source.start}"
    if match := _VAGUE.search(quote):
        yield f"Clarify “{match[0]}” {where}."
    # Check individual instructions; a read wavelength cannot satisfy a shaker speed.
    # Detailed structured protocols also describe sequencing and reference earlier
    # actions. Limit this check to direct commands and explicit reference language.
    commands = re.split(
        r"[.;](?:\s|$)|\b(?:and then|then|and)\s+(?=(?:mix|shake|spin|centrifuge|read|wait|incubate)\b)",
        quote, flags=re.I,
    )
    for command in commands:
        command = command.strip()
        if not command:
            continue
        mix = _MIX.match(command)
        if mix and command[mix.end():].startswith(":"):
            continue
        hold = re.match(r"(?:please\s+)?(?:incubate|wait)\b", command, re.I)
        if mix or hold:
            if re.search(r"\b(?:same|again|pre-warm|in parallel)\b", command, re.I):
                continue
            fragment = Span(start=0, end=len(command), quote=command)
            units = {m.quantity.unit for m in measurements(fragment) if m.quantity}
            if mix and not units.intersection({"rpm", "xg"}):
                yield f"What speed or relative centrifugal force applies to “{mix[0]}” {where}?"
            if not units.intersection({"s", "ms", "min"}) and not re.search(r"\buntil\b", command, re.I):
                yield f"What duration or stopping condition applies to “{(mix or hold)[0]}” {where}?"
            if hold and "incubate" in hold[0].lower() and "degC" not in units:
                yield f"Which temperature applies to the incubation {where}?"
        if _READ.match(command) and not re.search(r"\b(?:same|again)\b", command, re.I):
            is_plate_read = re.search(r"\b(?:absorbance|plate|wells?)\b", command, re.I)
            if is_plate_read and not re.search(r"\d\s*(?:nm|nanomet)", command, re.I):
                yield f"Which wavelength applies to the plate read {where}?"


def extract_intake(experiment_id: str, protocol_text: str) -> Intake:
    """Extract explicit evidence locally. All offsets index the original Python string."""
    reqs = []
    clauses = []
    forms = []
    shapes = []
    questions = []
    qualifier = None
    windows = []
    bounds = []
    for block in (b for raw in blocks(protocol_text) for b in _plain_sentences(raw)):
        source = block.source
        roles = _classify(block)
        shape, issue = result_shape(block, qualifier if "result" in roles else None)
        if shape and "result" not in roles:
            roles = ("result",)
        req_id = f"r{len(clauses) + 1}"
        clauses.append(Clause(req_id, source, roles))
        reqs.append(Requirement(requirement_id=req_id, source=source))
        if "result" not in roles:
            qualifier = None
        if shape:
            shapes.append(shape)
            qualifier = None
        elif issue:
            questions.append(issue)
        elif "result" in roles and not block.fenced and source.quote.endswith(":"):
            qualifier = source
        if not block.fenced and shape is None and issue is None:
            windows.extend(timings(source))
            bounds.extend(comparisons(source))
            for n, measurement in enumerate(measurements(source), start=1):
                if measurement.quantity is None:
                    questions.append(f"Clarify the unsupported quantity “{measurement.source.quote}” "
                                     f"at offset {measurement.source.start} for the v1 unit vocabulary.")
                else:
                    reqs.append(Requirement(requirement_id=f"{req_id}.q{n}", source=measurement.source,
                                            quantity=measurement.quantity))
        new_fields, field_questions = fields(block)
        forms.extend(new_fields)
        questions.extend(field_questions)
        questions.extend(_questions(block, roles))

    if not clauses and protocol_text.strip():
        start = len(protocol_text) - len(protocol_text.lstrip())
        source = Span(start=start, end=start + len(protocol_text.strip()), quote=protocol_text.strip())
        clauses.append(Clause("r1", source, ("context",)))
        reqs.append(Requirement(requirement_id="r1", source=source))
        questions.append("What procedure should be carried out?")
    if not any("instruction" in clause.roles and _RUN.search(clause.source.quote) for clause in clauses):
        questions.append("Specify the actions and measurements required by this protocol.")
    questions.extend(undeclared_inputs([c.source for c in clauses if "instruction" in c.roles], forms))
    keys = tuple(dict.fromkeys(key for shape in shapes for key in shape.keys))
    if not keys:
        questions.append("Which exact top-level keys should the RESULT object contain?")
    spec = ExperimentSpec(experiment_id=experiment_id, protocol_text=protocol_text,
                          requirements=tuple(reqs), output_keys=keys, ambiguities=tuple(dict.fromkeys(questions)))
    return Intake(spec, tuple(clauses), tuple(forms), tuple(shapes), tuple(windows), tuple(bounds))


def extract_spec(experiment_id: str, protocol_text: str) -> ExperimentSpec:
    """Return the A01 v1 spec; nonempty ambiguities require intake review."""
    return extract_intake(experiment_id, protocol_text).spec
