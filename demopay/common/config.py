"""Environment-driven configuration helpers."""

from __future__ import annotations

import os


def env_flag(name: str, default: str = "off") -> bool:
    """Weak-spot flags: 'on' means the planted flaw is present."""
    return os.environ.get(name, default).strip().lower() in {"on", "1", "true", "yes"}


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))
