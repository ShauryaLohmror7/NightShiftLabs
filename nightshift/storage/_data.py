"""Check documents at the write boundary without exposing user input in errors."""

import json
import re
from hashlib import sha256
from typing import TypeVar

from pydantic import BaseModel


class NotFound(LookupError):
    """The requested owner does not exist."""


class Conflict(ValueError):
    """Immutable identity, revision, or replay conflict."""


class InvalidData(ValueError):
    """Invalid or credential-bearing input."""


# Reject recognizable credential fields and free-text assignments before binding SQL.
# Usage metrics (e.g. token_count) and ordinary protocol text remain intact.
_CREDENTIAL_KEY = re.compile(
    r"authorization|proxyauthorization|cookie|setcookie|secret|token|"
    r".*(?:apikey|clientsecret|password|accesstoken|refreshtoken|authtoken|privatekey|secretaccesskey)"
)
_CREDENTIAL_TEXT = re.compile(
    r"\bbearer\s+[A-Za-z0-9._+/=~-]+|"
    r"\b(?:[\w-]*(?:api[_-]?key|client[_-]?secret|password)|access[_-]?token|refresh[_-]?token|"
    r"authorization|set-cookie|cookie|token|secret)[\"']?\s*[:=]\s*\S|"
    r"\bsk-(?:proj-)?[A-Za-z0-9_-]{16,}|-----BEGIN [^-]*PRIVATE KEY-----|"
    r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@", re.IGNORECASE,
)


def check_content(value) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise InvalidData("Expected a text object key")
            if _CREDENTIAL_KEY.fullmatch(re.sub(r"[^a-z0-9]", "", key.lower())):
                raise InvalidData("Credential material cannot be stored")
            check_content(key)
            check_content(item)
    elif isinstance(value, (tuple, list)):
        for item in value:
            check_content(item)
    elif isinstance(value, str) and _CREDENTIAL_TEXT.search(value):
        raise InvalidData("Credential material cannot be stored")


def text_fields(*values: str) -> None:
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise InvalidData("Expected nonempty text")
        check_content(value)


def encode(value) -> str:
    check_content(value)
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
    except (ValueError, TypeError):
        raise InvalidData("Expected JSON data") from None


def digest(value) -> str:
    return sha256(encode(value).encode("utf-8")).hexdigest()


T = TypeVar("T", bound=BaseModel)


def document(cls: type[T], value: T) -> tuple[T, str]:
    # Frozen wire models may contain mutable dictionaries. Revalidate a deep snapshot.
    if not isinstance(value, cls):
        raise InvalidData(f"Expected {cls.__name__}")
    try:
        validated = cls.model_validate(value.model_dump(warnings="error"))
    except (ValueError, TypeError):
        raise InvalidData(f"Invalid {cls.__name__}") from None
    return validated, encode(validated.model_dump(mode="json"))
