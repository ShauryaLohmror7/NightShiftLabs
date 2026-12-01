"""Restrict generated plans to source text whose clauses and section roles are accounted for."""

import json
import re

from ._validation import PlanningError, Rule

OUTPUT = {"output", "outputs", "result", "results", "output keys", "result keys"}
SECTIONS = OUTPUT | {"protocol", "procedure", "steps", "instructions", "operator inputs"}
HEADING = re.compile(r"#{1,6}\s+(.+?)\s*#*")
KEY_SECTIONS = {"output keys", "result keys"}
KEYS = r"`?[A-Za-z_]\w*`?(?:\s*(?:,\s*(?:and\s+)?|\s+and\s+)`?[A-Za-z_]\w*`?)*"


def result_fields(text, section):
    """A keys-only JSON template uses null placeholders. Reject data, nested constraints and duplicates."""
    if section in KEY_SECTIONS and text.startswith("{"):
        try:
            pairs = json.loads(text, object_pairs_hook=list)
        except ValueError:
            return []
        names = [name for name, value in pairs if value is None and re.fullmatch(r"[A-Za-z_]\w*", name)]
        return names if len(names) == len(pairs) == len(set(names)) else []
    if not re.fullmatch(KEYS, text):
        return []
    return [name.strip("`") for name in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", text)]


def section_roles(spec, groups):
    """Return sections by original source offset. Exclude only understood Markdown syntax."""
    source = spec.protocol_text
    # Mask only requirement text so that markup and unbound instructions remain visible.
    visible = list(source)
    for req, *_ in groups:
        for i in range(req.source.start, req.source.end):
            if source[i] not in "\r\n":
                visible[i] = " "
    section = ""
    in_key_template = False
    sections = {}
    offset = 0
    starts = iter(group[0].source.start for group in groups)
    at = next(starts, None)
    for line in "".join(visible).splitlines(keepends=True):
        token = line.strip()
        end = offset + len(line)
        if token == "```json" and section in KEY_SECTIONS and not in_key_template:
            valid = True
            in_key_template = True
        elif token == "```" and in_key_template:
            valid = True
            in_key_template = False
        elif in_key_template:
            valid = not token
        elif heading := HEADING.fullmatch(token):
            section = heading[1].casefold()
            valid = section in SECTIONS
        elif token.rstrip(":").casefold() in OUTPUT and token.endswith(":"):
            section = token[:-1].casefold()
            valid = True
        else:
            valid = not token or re.fullmatch(r"(?:\d+[.)]|[-*])", token)
        if not valid:
            raise PlanningError(
                Rule.INSTRUCTION,
                source[offset:end].strip(),
                "supported Markdown section or bound clause",
                f"ExperimentSpec/{spec.experiment_id}#offset/{offset}",
                "Clarify the unbound text before generating actions.",
            )
        while at is not None and at < end:
            sections[at] = (section, in_key_template)
            at = next(starts, None)
        offset = end
    if in_key_template:
        raise PlanningError(
            Rule.INSTRUCTION,
            "unclosed JSON fence",
            "closed output key template",
            f"ExperimentSpec/{spec.experiment_id}",
            "Close the output key template.",
        )
    return sections
