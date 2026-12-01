"""Offline publication review for the unseen workflow. Observed RESULTs never declare their own schema."""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from nightshift.storage._data import InvalidData, check_content

from ._public_fields import CREDENTIAL_NAME, OMIT, finite_number

SLUG = "w09-unseen"
SCOPE = {
    "platform_run_id",
    "controller_run_id",
    "experiment_id",
    "plan_version",
    "team_name",
    "device_set",
    "workflow_slug",
}
TYPES = {"object", "array", "string", "integer", "number", "boolean", "null"}


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate output review key")
    return data


def _type(schema):
    kind = schema["type"]
    if isinstance(kind, list) and len(kind) == 2 and kind.count("null") == 1:
        return next(v for v in kind if v != "null")
    return kind


def _validate(schema):
    if not isinstance(schema, dict) or "type" not in schema:
        raise ValueError("Missing output field type")
    kind = _type(schema)
    if not isinstance(kind, str) or kind not in TYPES:
        raise ValueError("Unsupported output field type")
    allowed = {"type"}
    if kind == "object":
        allowed.update(("properties", "required", "additionalProperties"))
        props, required = schema.get("properties"), schema.get("required", [])
        if (
            not isinstance(props, dict)
            or schema.get("additionalProperties", False) is not False
            or not isinstance(required, list)
            or not all(isinstance(k, str) and k in props for k in required)
            or len(required) != len(set(required))
        ):
            raise ValueError("Expected explicit object properties")
        for child in props.values():
            _validate(child)
    elif kind == "array":
        allowed.add("items")
        _validate(schema.get("items"))
    elif kind == "string":
        allowed.update(("enum", "format"))
        if "enum" in schema and (
            not isinstance(schema["enum"], list)
            or not schema["enum"]
            or not all(isinstance(v, str) for v in schema["enum"])
        ):
            raise ValueError("Expected reviewed string choices")
        if "format" in schema and schema["format"] != "date-time":
            raise ValueError("Unsupported output string format")
    if schema.keys() - allowed:
        raise ValueError("Unsupported output review keyword")


def _public_content(value):
    # Apply the canonical capture importer's credential checks before a field enters the replay.
    try:
        check_content(value)
    except InvalidData:
        return False
    return True


def _safe_key(key, fields):
    separated = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
    words = re.sub(r"[^a-zA-Z0-9]+", "_", separated)
    return (
        fields.public_text(key)
        and _public_content({key: None})
        and not CREDENTIAL_NAME.search(words)
        and not re.search(r"(?i)(?:^|_)(?:credentials|secrets|passwords|passwd|creds)(?:$|_)", words)
    )


def _safe_string(value, fields):
    return (
        fields.public_text(value)
        and _public_content(value)
        and not CREDENTIAL_NAME.search(value)
        and not value.lstrip().startswith(("{", "["))
    )


def _project(schema, value, fields):
    """Return public data and whether the entire observed value met the review."""
    kind = _type(schema)
    if value is None and (kind == "null" or isinstance(schema["type"], list)):
        return None, True
    if kind == "object" and isinstance(value, dict):
        public = {}
        complete = set(schema.get("required", ())).issubset(value)
        for key, entry in value.items():
            if key not in schema["properties"] or not _safe_key(key, fields):
                complete = False
                continue
            child, whole = _project(schema["properties"][key], entry, fields)
            complete &= whole
            if child is not OMIT:
                public[key] = child
        return (public if public or not value else OMIT), complete
    if kind == "array" and isinstance(value, list):
        public = []
        complete = True
        for entry in value:
            child, whole = _project(schema["items"], entry, fields)
            if child is OMIT:
                return OMIT, False  # Never shift an observed array index after redaction.
            public.append(child)
            complete &= whole
        return public, complete
    if kind == "string" and _safe_string(value, fields):
        if "enum" in schema and value not in schema["enum"]:
            return OMIT, False
        if schema.get("format") == "date-time":
            try:
                if datetime.fromisoformat(value).utcoffset() is None:
                    return OMIT, False
            except (ValueError, OverflowError):
                return OMIT, False
        return value, True
    if (
        (kind == "boolean" and type(value) is bool)
        or (kind == "integer" and type(value) is int)
        or (kind == "number" and finite_number(value))
    ):
        return value, True
    return OMIT, False


@dataclass(frozen=True)
class OutputReview:
    """Only the CLI's explicit reviewer-selected local file grants publication permission."""

    scope: Mapping
    schema: dict
    sha256: str

    @classmethod
    def load(cls, path: Path):
        raw = path.read_bytes()
        data = json.loads(raw, object_pairs_hook=_unique)
        if (
            not isinstance(data, dict)
            or data.keys() != SCOPE | {"schema_version", "schema"}
            or data["schema_version"] != "1"
            or data["workflow_slug"] != SLUG
            or not all(isinstance(data[k], str) and data[k] for k in SCOPE)
        ):
            raise ValueError("Invalid Level 8 output review")
        schema = data["schema"]
        _validate(schema)
        if schema["type"] != "object":
            raise ValueError("RESULT review must describe an object")
        digest = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return cls({k: data[k] for k in SCOPE}, schema, digest)

    def matches(self, job, team, device_set):
        return self.scope == {
            "platform_run_id": job["remote"],
            "controller_run_id": job["id"],
            "experiment_id": job["experiment"],
            "plan_version": job["version"],
            "team_name": team,
            "device_set": device_set,
            "workflow_slug": job["slug"],
        }

    def project(self, value, fields):
        return _project(self.schema, value, fields)
