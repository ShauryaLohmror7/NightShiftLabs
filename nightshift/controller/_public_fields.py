"""Project recorded data onto the operator declarations and result examples in the protocol."""

import json
import math
import re
from pathlib import Path

from nightshift.intake import extract_intake

WELL = re.compile(r"[A-H](?:[1-9]|1[0-2])")
SAMPLE = re.compile(r"S(?:0[1-9]|[12][0-9]|30)")
# Credentials in an otherwise public field (e.g. a pasted authorization header) are withheld.
CREDENTIAL_NAME = re.compile(
    r"(?i)(?:^|[_-])(?:tokens?|(?:access|refresh)[_-]?token|secret|password|credential|api[_-]?key|"
    r"client[_-]?(?:secret|id)|authorization|cookie)(?:$|[_-])"
)
SECRET = re.compile(
    r"(?i)\b(?:bearer\s+|basic\s+[a-z0-9+/=]{8,}|(?:authorization|cookie|client[ _-]?id|[a-z_-]*token)"
    r"[\s\"']*[:=]|(?:password|client[ _-]?secret|api[ _-]?key|access[ _-]?token|refresh[ _-]?token)\b|"
    r"(?:sk-|gh[pousr]_|github_pat_|eyJ)[a-z0-9_.-]{6,}|[a-z]+://[^\s/]+:[^\s/]+@)"
)
OMIT = object()


def finite_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


class PublicFields:
    def __init__(self, protocol: Path, events, *, declared_inputs=()):
        intake = extract_intake("evidence-export", protocol.read_text())
        self.inputs = {field.name: field for field in (*intake.operator_inputs,*declared_inputs) if not CREDENTIAL_NAME.search(field.name)}
        self.examples = [
            json.loads(shape.source.quote) for shape in intake.result_shapes if shape.source.quote.startswith("{")
        ]
        self.declared_keys = set(intake.spec.output_keys)
        self.private_values = set()
        for event in events:
            form = event.payload.get("pending_form") if event.kind in ("PAUSED", "AWAITING_INPUT") else None
            if form:
                for name, spec in form["fields_schema"].get("properties", {}).items():
                    if name not in self.inputs and name not in ("confirmed", "completed"):
                        for key in ("default", "examples", "const", "enum"):
                            self._remember_private(spec.get(key))
            if event.kind == "resume_intent":
                for name, value in event.payload.get("answers", {}).items():
                    if name not in self.inputs and name not in ("confirmed", "completed"):
                        self._remember_private(value)

    def _remember_private(self, value):
        if isinstance(value, str) and value.strip():
            self.private_values.add(value)
        elif isinstance(value, (list, dict)):
            for item in value.values() if isinstance(value, dict) else value:
                self._remember_private(item)

    def public_text(self, value):
        return (
            isinstance(value, str)
            and value.isprintable()
            and not SECRET.search(value)
            and not any(private in value for private in self.private_values)
        )

    def answer(self, key, value):
        if key in ("confirmed", "completed"):
            return value if type(value) is bool else OMIT
        field = self.inputs.get(key)
        if field:
            if field.field_type == "boolean" and type(value) is bool:
                return value
            if field.field_type == "number" and finite_number(value):
                return value
            if self.public_text(value) and (field.field_type == "text" or value in field.choices):
                return value
        return OMIT

    def form(self, schema):
        properties = {}
        for name, raw in schema.get("properties", {}).items():
            spec = raw
            if name not in self.inputs and name not in ("confirmed", "completed"):
                continue
            # Same local enum references as scripts/run.py: never dereference a URL.
            ref = spec.get("$ref") or next((part["$ref"] for part in spec.get("allOf", []) if "$ref" in part), None)
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                spec = {**schema.get("$defs", {}).get(ref[8:], {}), **spec}
            field = {}
            if spec.get("type") in ("boolean", "string", "integer", "number"):
                field["type"] = spec["type"]
            for key in ("enum", "const"):
                if key in spec:
                    values = spec[key] if key == "enum" else [spec[key]]
                    if isinstance(values, list) and all(self.answer(name, v) is not OMIT for v in values):
                        field[key] = spec[key]
            for key in ("minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
                if finite_number(spec.get(key)):
                    field[key] = spec[key]
            properties[name] = field
        projection = {"properties": properties}
        if schema.get("type") == "object":
            projection["type"] = "object"
        if "required" in schema:
            projection["required"] = [key for key in schema["required"] if key in properties]
        return projection

    def result(self, value, examples=None, field=None):
        """Use examples only as field/type declarations. Every returned value originates in the log."""
        if examples is None:
            examples = self.examples
            if not examples and self.declared_keys and isinstance(value, dict):
                # Plain-text protocols may declare output keys without specifying nested schemas.
                return {
                    k: v
                    for k, v in value.items()
                    if k in self.declared_keys
                    and not CREDENTIAL_NAME.search(k)
                    and (v is None or type(v) is bool or finite_number(v) or self.public_text(v))
                }
        if not examples:
            return OMIT
        if value is None:
            return None
        if isinstance(value, dict) and any(isinstance(e, dict) for e in examples):
            shapes = [e for e in examples if isinstance(e, dict)]
            projected = {}
            for key, entry in value.items():
                if CREDENTIAL_NAME.search(key):
                    continue
                if field == "answer":
                    child = self.answer(key, entry)
                else:
                    pattern = "A1" if WELL.fullmatch(key) else "S01" if SAMPLE.fullmatch(key) else key
                    matches = [e[key] for e in shapes if key in e and key != "..."]
                    if not matches and pattern != key:
                        matches = [e[pattern] for e in shapes if pattern in e and "..." in e]
                    child = self.result(entry, matches, key)
                if child is not OMIT:
                    projected[key] = child
            return projected
        if isinstance(value, list) and any(isinstance(e, list) for e in examples):
            items = [item for e in examples if isinstance(e, list) for item in e]
            if field == "flags" and not items:
                return [v for v in value if v in ("above", "below", "cv")]
            return [child for item in value if (child := self.result(item, items)) is not OMIT]
        if isinstance(value, bool) and any(type(e) is bool for e in examples):
            return value
        if finite_number(value) and any(finite_number(e) for e in examples):
            return value
        if self.public_text(value) and any(isinstance(e, str) for e in examples):
            return value
        return OMIT
