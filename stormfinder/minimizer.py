"""Minimise a failing fault set (CLAUDE.md 8.3).

1. ddmin (Zeller's delta debugging) over the atoms gives a 1-minimal failing set: removing any
   single atom makes it pass.
2. lower_levels then steps each remaining atom down its catalogue levels while the set still fails.
Every probe is a real experiment through the Runner; identical probes are cached.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from stormfinder import results
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.models import FAIL, ExperimentResult
from stormfinder.planner.base import fault_key

Test = Callable[[list[FaultAtom]], bool]  # True = the set FAILS the SLO


def _split(items: list, n: int) -> list[list]:
    size, rem = divmod(len(items), n)
    out, start = [], 0
    for i in range(n):
        end = start + size + (1 if i < rem else 0)
        out.append(items[start:end])
        start = end
    return [c for c in out if c]


def ddmin(atoms: Sequence[FaultAtom], test: Test) -> list[FaultAtom]:
    """Return a 1-minimal subset of `atoms` that still fails. `atoms` itself must fail."""
    current = list(atoms)
    n = 2
    while len(current) >= 2:
        chunks = _split(current, n)
        reduced = False
        for chunk in chunks:  # try a subset
            if test(chunk):
                current, n, reduced = chunk, 2, True
                break
        if not reduced:
            for chunk in chunks:  # try a complement
                complement = [a for a in current if a not in chunk]
                if complement and len(chunks) > 2 and test(complement):
                    current, n, reduced = complement, max(n - 1, 2), True
                    break
        if not reduced:
            if n >= len(current):
                break
            n = min(len(current), n * 2)
    return current


def lower_levels_trail(
    atoms: Sequence[FaultAtom], test: Test, catalogue: dict[str, dict[str, list]]
) -> list[list[FaultAtom]]:
    """Step each atom down its catalogue levels while the set still fails.

    Returns every accepted set in order: the input first, the lowest failing set last. The trail
    lets the caller back off one step at a time if the lowest set does not survive confirmation.
    """
    current = list(atoms)
    trail = [current]
    for i in range(len(current)):
        levels = catalogue.get(current[i].kind, {}).get("levels", [])
        numeric = [lv for lv in levels if isinstance(lv, (int, float)) and not isinstance(lv, bool)]
        if current[i].level not in numeric:
            continue
        lower = sorted(lv for lv in numeric if lv < current[i].level)
        for level in reversed(lower):
            trial = current.copy()
            trial[i] = FaultAtom(current[i].kind, current[i].target, level)
            if not test(trial):
                break
            current = trial
            trail.append(current)
    return trail


def lower_levels(
    atoms: Sequence[FaultAtom], test: Test, catalogue: dict[str, dict[str, list]]
) -> list[FaultAtom]:
    """For each atom, try lower catalogue levels (one step at a time) while the set still fails."""
    return lower_levels_trail(atoms, test, catalogue)[-1]


@dataclass
class Probe:
    faults: list[dict]
    verdict: str
    result_id: str
    cached: bool


@dataclass
class Minimisation:
    source_id: str
    original: list[dict]
    minimal: list[dict]
    lowest_levels: list[dict]  # lowest levels that survived confirmation (or the minimal set)
    confirmed: bool
    probes: list[Probe] = field(default_factory=list)
    # Lower sets that failed one probe but not the 3-run confirmation: borderline, not findings.
    unconfirmed_lower: list[list[dict]] = field(default_factory=list)

    def to_dict(self) -> dict:
        from dataclasses import asdict

        return asdict(self)


class Prober:
    """Runs (or reuses) experiments for the minimiser and remembers every verdict."""

    def __init__(self, runner, config_hash: str, results_dir=results.RESULTS_DIR) -> None:
        self.runner = runner
        self.config_hash = config_hash
        self.results_dir = results_dir
        self.memo: dict[tuple, ExperimentResult] = {}
        self.log: list[Probe] = []

    def __call__(self, atoms: list[FaultAtom]) -> bool:
        fs = FaultSet.of(atoms)
        key = fault_key(fs)
        cached = key in self.memo
        if not cached and self.results_dir is not None:
            hit = results.find_cached(fs, self.config_hash, self.results_dir)
            if hit is not None:
                self.memo[key], cached = hit, True
        if key not in self.memo:
            self.memo[key] = self.runner.run(fs, "minimize", ["minimiser probe"])
        result = self.memo[key]
        self.log.append(Probe(fs.to_list(), result.verdict, result.id, cached))
        return result.verdict == FAIL

    # -------------------------------------------------------------- confirmations
    def _confirm_path(self):
        return None if self.results_dir is None else self.results_dir / "confirmations.json"

    def _load_confirmations(self) -> dict:
        path = self._confirm_path()
        if path is None or not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def confirm(self, atoms: list[FaultAtom]) -> bool:
        """3-run confirmation (>=2 breach), cached on disk per config hash so reruns resume."""
        fs = FaultSet.of(atoms)
        key = f"{self.config_hash}|{fault_key(fs)}"
        store = self._load_confirmations()
        if key in store:
            return bool(store[key]["confirmed"])
        ok, runs = self.runner.confirm(fs)
        path = self._confirm_path()
        if path is not None:
            store = self._load_confirmations()
            store[key] = {"faults": fs.to_list(), "confirmed": ok,
                          "runs": [r.to_dict() for r in runs]}  # fmt: skip
            path.write_text(json.dumps(store, indent=2), encoding="utf-8")
        return ok


def minimise(
    source: ExperimentResult,
    prober: Prober,
    catalogue: dict[str, dict[str, list]],
    source_confirmed: bool = False,
) -> Minimisation:
    """ddmin, then level lowering, then confirmation with back-off.

    The lowest failing set is confirmed with 3 fresh runs. If it does not hold, step back up the
    level trail one set at a time until a set confirms. `source_confirmed` says the source set was
    already confirmed (a search finding), so if the minimal set equals it no extra runs are needed.
    """
    atoms = [FaultAtom.from_dict(f) for f in source.faults]
    start = len(prober.log)
    minimal = ddmin(atoms, prober) if len(atoms) > 1 else atoms
    trail = lower_levels_trail(minimal, prober, catalogue)
    unconfirmed: list[list[dict]] = []
    chosen, ok = trail[0], False
    for candidate in reversed(trail):
        already = source_confirmed and fault_key(FaultSet.of(candidate)) == fault_key(source.faults)
        if already or prober.confirm(candidate):
            chosen, ok = candidate, True
            break
        unconfirmed.append(FaultSet.of(candidate).to_list())
    return Minimisation(
        source_id=source.id,
        original=source.faults,
        minimal=FaultSet.of(minimal).to_list(),
        lowest_levels=FaultSet.of(chosen).to_list(),
        confirmed=ok,
        probes=prober.log[start:],
        unconfirmed_lower=unconfirmed,
    )
