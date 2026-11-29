"""Search loop: ask a strategy for candidates, run them within a budget, confirm every FAIL.

Confirmation runs (3 extra runs per FAIL, CLAUDE.md Section 7 step 8) do not count against the
experiment budget. Identical fault sets already run under the same config are reused from
results/ (so an interrupted search resumes, and strategies share measurements); a reused result
still counts as one experiment of the budget.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

from stormfinder import results
from stormfinder.faults.base import FaultSet
from stormfinder.models import FAIL, ExperimentResult, RunMetrics
from stormfinder.planner.base import SearchStrategy


class ExperimentRunner(Protocol):
    def run(
        self, fault_set: FaultSet, strategy: str = "manual", reasons: list[str] | None = None
    ) -> ExperimentResult: ...

    def confirm(self, fault_set: FaultSet) -> tuple[bool, list[RunMetrics]]: ...


@dataclass
class SearchStep:
    index: int
    result_id: str
    faults: list[dict]
    score: float
    reasons: list[str]
    verdict: str
    confirmed: bool
    reused: bool


@dataclass
class SearchRecord:
    id: str
    strategy: str
    seed: int | None
    budget: int
    config_hash: str
    started_at: str
    finished_at: str = ""
    steps: list[SearchStep] = field(default_factory=list)

    @property
    def findings(self) -> list[SearchStep]:
        return [s for s in self.steps if s.verdict == FAIL and s.confirmed]

    @property
    def first_finding_index(self) -> int | None:
        found = self.findings
        return found[0].index if found else None

    def to_dict(self) -> dict:
        data = asdict(self)
        data["first_finding_index"] = self.first_finding_index
        data["finding_ids"] = [s.result_id for s in self.findings]
        return data

    @classmethod
    def from_dict(cls, data: dict) -> SearchRecord:
        steps = [SearchStep(**s) for s in data["steps"]]
        keep = {k: data[k] for k in ("id", "strategy", "seed", "budget", "config_hash",
                                     "started_at", "finished_at")}  # fmt: skip
        return cls(**keep, steps=steps)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def next_search_id(results_dir: Path, strategy: str) -> str:
    stamp = date.today().strftime("%Y%m%d")
    results_dir.mkdir(parents=True, exist_ok=True)
    n = len(list(results_dir.glob(f"search-{stamp}-*.json"))) + 1
    return f"search-{stamp}-{n:03d}-{strategy}"


def latest_search_id(strategy: str, results_dir: Path = results.RESULTS_DIR) -> str | None:
    """Id of the newest finished search of this strategy, or None."""
    for path in sorted(results_dir.glob(f"search-*-{strategy}.json"), reverse=True):
        if load_search(path.stem, results_dir).finished_at:
            return path.stem
    return None


def save_search(record: SearchRecord, results_dir: Path) -> Path:
    path = results_dir / f"{record.id}.json"
    path.write_text(json.dumps(record.to_dict(), indent=2), encoding="utf-8")
    return path


def load_search(search_id: str, results_dir: Path = results.RESULTS_DIR) -> SearchRecord:
    path = results_dir / f"{search_id}.json"
    return SearchRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))


def run_search(
    strategy: SearchStrategy,
    runner: ExperimentRunner,
    budget: int,
    config_hash: str,
    *,
    seed: int | None = None,
    use_cache: bool = True,
    results_dir: Path | None = results.RESULTS_DIR,
    on_step: Callable[[SearchStep], None] | None = None,
) -> SearchRecord:
    """Run up to `budget` experiments chosen by `strategy` (results_dir=None: nothing on disk)."""
    record = SearchRecord(
        id=next_search_id(results_dir, strategy.name) if results_dir else f"search-{strategy.name}",
        strategy=strategy.name,
        seed=seed,
        budget=budget,
        config_hash=config_hash,
        started_at=_now(),
    )
    history: list[ExperimentResult] = []
    for index in range(1, budget + 1):
        candidates = strategy.next_candidates(history, budget - index + 1)
        if not candidates:
            break
        cand = candidates[0]
        cached = (
            results.find_cached(cand.fault_set, config_hash, results_dir)
            if use_cache and results_dir
            else None
        )
        result = cached or runner.run(cand.fault_set, strategy.name, list(cand.reasons))
        if result.verdict == FAIL and not result.confirmed:
            ok, runs = runner.confirm(cand.fault_set)
            result.confirmed = ok
            result.extra["confirm_runs"] = [r.to_dict() for r in runs]
            if results_dir:
                results.save(result, results_dir)
        history.append(result)
        step = SearchStep(
            index=index,
            result_id=result.id,
            faults=result.faults,
            score=cand.score,
            reasons=list(cand.reasons),
            verdict=result.verdict,
            confirmed=result.confirmed,
            reused=cached is not None,
        )
        record.steps.append(step)
        if results_dir:
            save_search(record, results_dir)  # keep partial progress on disk
        if on_step:
            on_step(step)
    record.finished_at = _now()
    if results_dir:
        save_search(record, results_dir)
    return record
