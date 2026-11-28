"""Random baseline: valid pairs in a seeded random order."""

from __future__ import annotations

import random
from collections.abc import Sequence

from stormfinder.faults.base import FaultAtom
from stormfinder.faults.catalogue import valid_pairs
from stormfinder.models import ExperimentResult
from stormfinder.planner.base import Candidate, fault_key, tested_keys


class RandomSearch:
    name = "random"

    def __init__(self, atoms: list[FaultAtom], seed: int) -> None:
        self.seed = seed
        pairs = valid_pairs(atoms)
        random.Random(seed).shuffle(pairs)
        self._order = [Candidate(p, 0.0, (f"random order (seed {seed})",)) for p in pairs]

    def next_candidates(
        self, history: Sequence[ExperimentResult], remaining_budget: int
    ) -> list[Candidate]:
        done = tested_keys(history)
        return [c for c in self._order if fault_key(c.fault_set) not in done]
