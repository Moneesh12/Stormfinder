"""Search strategy interface. Strategies propose fault sets; they never run anything themselves.

Strategies may use only the topology and stormfinder.yaml metadata. They must never read the
weak-spot ground truth (docs/weak-spots.md or its machine-readable copy).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from stormfinder.faults.base import FaultSet
from stormfinder.models import ExperimentResult


@dataclass(frozen=True)
class Candidate:
    fault_set: FaultSet
    score: float = 0.0
    reasons: tuple[str, ...] = field(default_factory=tuple)


def fault_key(faults: list[dict] | FaultSet) -> tuple:
    """Order-independent identity of a fault set (for 'already tested' checks)."""
    items = faults.to_list() if isinstance(faults, FaultSet) else faults
    return tuple(sorted((f["kind"], f["target"], str(f["level"])) for f in items))


def tested_keys(history: Sequence[ExperimentResult]) -> set[tuple]:
    return {fault_key(r.faults) for r in history}


class SearchStrategy(Protocol):
    name: str

    def next_candidates(
        self, history: Sequence[ExperimentResult], remaining_budget: int
    ) -> list[Candidate]:
        """Untested candidates, best first."""
        ...
