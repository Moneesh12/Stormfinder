"""Redaction of tokens and auth headers so they never reach logs (CLAUDE.md 2.6)."""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_KEYS = {"authorization", "x-admin-token", "admin_token", "token", "password", "secret"}

_PATTERNS = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=\-]+"), rf"\1{REDACTED}"),
    (
        re.compile(
            r"(?i)((?:authorization|x-admin-token|admin_token|token)[\"']?\s*[:=]\s*[\"']?)"
            r"(?!\[REDACTED\])[^\s\"',}]+"
        ),
        rf"\1{REDACTED}",
    ),
    (re.compile(r"tok-sim-[0-9a-f]+"), REDACTED),
]


def redact_text(text: str) -> str:
    """Mask bearer tokens, synthetic tokens and admin tokens inside a string."""
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def redact_value(value: Any) -> Any:
    """Recursively redact strings, and any value stored under a sensitive key."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            k: (REDACTED if str(k).lower() in _SENSITIVE_KEYS else redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(v) for v in value]
    return value
