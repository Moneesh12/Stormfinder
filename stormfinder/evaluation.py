"""Evaluation against the weak-spot ground truth. Not used by the planner or the search loop."""

from __future__ import annotations

from itertools import permutations
from pathlib import Path

import yaml

from stormfinder import environment

GROUND_TRUTH = environment.ROOT / "docs" / "ground-truth.yaml"


def load_ground_truth(path: Path = GROUND_TRUTH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _atom_ok(atom: dict, cond: dict, shape_only: bool) -> bool:
    if atom["kind"] != cond["kind"] or atom["target"] not in cond["target"]:
        return False
    if "min_level" in cond and not shape_only:
        return float(atom["level"]) >= float(cond["min_level"])
    return True


def matches(faults: list[dict], pattern: list[dict], shape_only: bool = False) -> bool:
    """Same number of atoms and each atom meets one condition.

    With shape_only, levels are ignored: used for minimised sets, whose lowest levels may sit
    below the lowest level calibration happened to test.
    """
    if len(faults) != len(pattern):
        return False
    return any(all(_atom_ok(a, c, shape_only) for a, c in zip(p, pattern, strict=True))
               for p in permutations(faults))  # fmt: skip


def classify(
    faults: list[dict], truth: dict | None = None, shape_only: bool = False
) -> tuple[str | None, bool]:
    """Return (weak spot id, reliable?) for a fault set, or (None, False) if it matches none."""
    truth = truth or load_ground_truth()
    for ws, spec in truth.items():
        if any(matches(faults, p, shape_only) for p in spec.get("patterns", [])):
            return ws, True
    for ws, spec in truth.items():
        if any(matches(faults, p, shape_only) for p in spec.get("flaky_patterns", [])):
            return ws, False
    return None, False
