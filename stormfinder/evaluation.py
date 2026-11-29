"""Evaluation against the weak-spot ground truth. Not used by the planner or the search loop."""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass, field
from itertools import permutations
from pathlib import Path

import yaml

from stormfinder import environment
from stormfinder.search import SearchRecord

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


@dataclass
class SearchSummary:
    """One search judged against the ground truth (weak spots by shape, not level)."""

    id: str
    strategy: str
    seed: int | None
    experiments: int
    first_finding: int | None
    findings: int
    unplanned: int
    reliable: dict[str, int] = field(default_factory=dict)  # weak spot -> experiment of first hit
    flaky: dict[str, int] = field(default_factory=dict)  # only a flaky pattern was hit


def summarise(rec: SearchRecord, truth: dict | None = None) -> SearchSummary:
    truth = truth or load_ground_truth()
    reliable: dict[str, int] = {}
    flaky: dict[str, int] = {}
    unplanned = 0
    for step in rec.findings:
        ws, ok = classify(step.faults, truth, shape_only=True)
        if ws is None:
            unplanned += 1
            continue
        (reliable if ok else flaky).setdefault(ws, step.index)
    flaky = {ws: i for ws, i in flaky.items() if ws not in reliable}
    return SearchSummary(
        rec.id,
        rec.strategy,
        rec.seed,
        len(rec.steps),
        rec.first_finding_index,
        len(rec.findings),
        unplanned,
        reliable,
        flaky,
    )


def collect_searches(results_dir: Path, config_hash: str, budget: int) -> list[SearchRecord]:
    """Finished searches under this config: the latest graph one and the latest per random seed."""
    latest: dict[tuple, SearchRecord] = {}
    for path in sorted(results_dir.glob("search-*.json")):
        rec = SearchRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
        if rec.config_hash != config_hash or rec.budget != budget or not rec.finished_at:
            continue
        latest[(rec.strategy, rec.seed if rec.strategy == "random" else None)] = rec
    return sorted(latest.values(), key=lambda r: (r.strategy != "graph", r.seed or 0))


def median_first_finding(summaries: list[SearchSummary]) -> float | None:
    """Median experiments to the first finding; a search that found nothing counts as infinity."""
    if not summaries:
        return None
    values = [s.first_finding if s.first_finding is not None else float("inf") for s in summaries]
    return statistics.median(values)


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
