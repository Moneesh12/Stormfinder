"""Enumerate the fault catalogue (CLAUDE.md Section 6) from stormfinder.yaml."""

from __future__ import annotations

from itertools import combinations

from stormfinder.config import Config
from stormfinder.faults.base import FaultAtom, FaultSet, InvalidFaultSetError


def build_atoms(config: Config) -> list[FaultAtom]:
    """All single fault atoms, in the order defined by the catalogue."""
    atoms: list[FaultAtom] = []
    for kind, spec in config.catalogue.items():
        for target in spec["targets"]:
            for level in spec["levels"]:
                atoms.append(FaultAtom(kind, target, level))
    return atoms


def valid_pairs(atoms: list[FaultAtom]) -> list[FaultSet]:
    """Every two-atom fault set that satisfies the FaultSet rules."""
    pairs: list[FaultSet] = []
    for a, b in combinations(atoms, 2):
        try:
            pairs.append(FaultSet.of([a, b]))
        except InvalidFaultSetError:
            continue
    return pairs
