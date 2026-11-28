"""SLO oracle: turns repeated runs into one verdict (CLAUDE.md Section 7 steps 5-7).

FAIL if at least 2 of up to 3 runs breach the SLO. Early stop: once two runs agree the result is
decided and the third run is skipped. The SLO thresholds themselves live in stormfinder.slo.
"""

from __future__ import annotations

from collections.abc import Sequence
from statistics import median

from stormfinder.models import FAIL, PASS, RunMetrics, Verdict


class Oracle:
    def __init__(self, breaches_to_fail: int = 2) -> None:
        self.breaches_to_fail = breaches_to_fail

    def decided(self, runs: Sequence[RunMetrics]) -> bool:
        """True once further runs cannot change the verdict (so the next run can be skipped)."""
        breaches = sum(r.breach for r in runs)
        passes = len(runs) - breaches
        return breaches >= self.breaches_to_fail or passes >= self.breaches_to_fail

    def evaluate(self, runs: Sequence[RunMetrics]) -> Verdict:
        if len(runs) < self.breaches_to_fail:
            raise ValueError(f"need at least {self.breaches_to_fail} runs, got {len(runs)}")
        breaches = sum(r.breach for r in runs)
        kind = FAIL if breaches >= self.breaches_to_fail else PASS
        return Verdict(
            kind=kind,
            margin=round(median(r.margin for r in runs), 3),
            p95_ms=round(median(r.p95_ms for r in runs), 1),
            error_rate=round(median(r.error_rate for r in runs), 4),
        )
