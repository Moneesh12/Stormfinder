"""SLO maths for the "make a payment" journey (CLAUDE.md 4.6). Pure functions, no I/O except load.

SLO: p95 latency < 300 ms AND error rate < 1%. Both must hold.
margin = min((300 - p95) / 300, (0.01 - error_rate) / 0.01)
The SLO uses strict "<", so a margin of exactly 0 counts as a breach; negative is a clear breach.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

P95_LIMIT_MS = 300.0
ERROR_LIMIT = 0.01


class InvalidSummaryError(ValueError):
    """The k6 summary is missing data, so no verdict can be given."""


@dataclass(frozen=True)
class SloResult:
    p95_ms: float
    error_rate: float
    margin: float
    breach: bool


def compute_slo(
    p95_ms: float,
    error_rate: float,
    p95_limit_ms: float = P95_LIMIT_MS,
    error_limit: float = ERROR_LIMIT,
) -> SloResult:
    margin = min((p95_limit_ms - p95_ms) / p95_limit_ms, (error_limit - error_rate) / error_limit)
    return SloResult(p95_ms, error_rate, margin, breach=margin <= 0)


def load_summary(path: Path) -> SloResult:
    """Read the distilled summary written by load/payment.js and judge it."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    p95, err = data.get("p95_ms"), data.get("error_rate")
    if p95 is None or err is None or not data.get("requests"):
        raise InvalidSummaryError(f"summary has no measured data: {path}")
    return compute_slo(float(p95), float(err))
