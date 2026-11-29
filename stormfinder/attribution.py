"""Root-cause attribution by counterfactual fixes.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
For a failing fault set, re-run the identical experiment with each planted weak spot's fix flag on,
one at a time. A fix that turns the FAIL into a PASS is a root cause of that failure. If no single
fix cures it, try pairs of fixes; if nothing cures it, the failure is not caused by a planted flaw
(for example, two slow hops simply using up the latency budget).

This module reads no ground truth: it only toggles the fix flags that DemoPay itself exposes.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Protocol

from stormfinder import results
from stormfinder.faults.base import FaultSet
from stormfinder.fixes import FIXES
from stormfinder.models import PASS, ExperimentResult

# What each fix removes, in plain words (used in the report and the CLI).
MECHANISM = {
    "WS1": "the fx client pool is too small to carry one replica alone (capacity)",
    "WS2": "slow calls are retried immediately, with no backoff or retry budget (retry storm)",
    "WS3": "the ledger leaks pool slots when a client connection drops (resource leak)",
}

FixContext = Callable[..., AbstractContextManager[str]]


class AttributionRunner(Protocol):
    def run(
        self, fault_set: FaultSet, strategy: str = "manual", reasons: list[str] | None = None
    ) -> ExperimentResult: ...


@dataclass
class Trial:
    """One counterfactual: the same fault set with these fixes switched on."""

    fixes: list[str]
    verdict: str
    p95_ms: float | None
    error_rate: float | None
    margin: float | None
    result_id: str

    @property
    def cured(self) -> bool:
        return self.verdict == PASS


@dataclass
class Attribution:
    faults: list[dict]
    trials: list[Trial] = field(default_factory=list)

    @property
    def cured_by(self) -> list[list[str]]:
        """Smallest sets of fixes that turn the failure into a pass."""
        cures = [t.fixes for t in self.trials if t.cured]
        smallest = min((len(c) for c in cures), default=0)
        return [c for c in cures if len(c) == smallest]

    @property
    def root_cause(self) -> str:
        cures = self.cured_by
        if not cures:
            return "no planted flaw: none of the fixes, alone or in pairs, cures this failure"
        parts = [" + ".join(c) for c in cures]
        why = "; ".join(f"{ws}: {MECHANISM[ws]}" for ws in sorted({ws for c in cures for ws in c}))
        return f"cured by {' or '.join(parts)} ({why})"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["cured_by"] = self.cured_by
        data["root_cause"] = self.root_cause
        return data

    @classmethod
    def from_dict(cls, data: dict) -> Attribution:
        return cls(data["faults"], [Trial(**t) for t in data["trials"]])


def _trial(
    runner: AttributionRunner, fix_ctx: FixContext, fault_set: FaultSet, fixes: tuple[str, ...]
) -> Trial:
    with fix_ctx(*fixes) as desc:
        result = runner.run(fault_set, strategy="attribute", reasons=[f"fix {desc}"])
        result.extra["fix"] = desc  # never reused as a cached measurement of the flawed system
        _save(result)
    return Trial(
        list(fixes),
        result.verdict,
        result.p95_ms,
        result.error_rate,
        result.margin,
        result.id,
    )


def _save(result: ExperimentResult) -> None:
    if result.id != "exp-unsaved":
        results.save(result)


def attribute(
    fault_set: FaultSet,
    runner: AttributionRunner,
    fix_ctx: FixContext,
    weak_spots: tuple[str, ...] = tuple(FIXES),
    on_trial: Callable[[Trial], None] | None = None,
) -> Attribution:
    """Try each single fix; only if none cures the failure, try pairs of fixes."""
    out = Attribution(fault_set.to_list())

    def go(fixes: tuple[str, ...]) -> None:
        trial = _trial(runner, fix_ctx, fault_set, fixes)
        out.trials.append(trial)
        if on_trial:
            on_trial(trial)

    for ws in weak_spots:
        go((ws,))
    if not any(t.cured for t in out.trials):
        for pair in combinations(weak_spots, 2):
            go(pair)
    return out


# ------------------------------------------------------------------ persistence
def save_attributions(path: Path, items: list[Attribution]) -> None:
    path.write_text(json.dumps([a.to_dict() for a in items], indent=2), encoding="utf-8")


def load_attributions(path: Path) -> list[Attribution]:
    if not path.exists():
        return []
    return [Attribution.from_dict(d) for d in json.loads(path.read_text(encoding="utf-8"))]
