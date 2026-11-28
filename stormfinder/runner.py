"""Experiment runner implementing the protocol in CLAUDE.md Section 7.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
Every repeat: reset -> steady-state check -> apply faults -> k6 (warm-up + measured) ->
revert -> reset.
Revert and reset always run in a `finally` block, so they also run on errors and on Ctrl+C.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from stormfinder import environment, results
from stormfinder import load as load_module
from stormfinder.config import Config, load_config
from stormfinder.faults import default_injectors
from stormfinder.faults.base import FaultAtom, FaultInjector, FaultSet
from stormfinder.load import LoadRunError
from stormfinder.models import FAIL, INVALID, ExperimentResult, RunMetrics
from stormfinder.oracle import Oracle

log = logging.getLogger("stormfinder.runner")

LoadFn = Callable[[int, int, int], RunMetrics]


class InvalidExperimentError(RuntimeError):
    """The environment was not healthy (steady state failed or k6 gave no data): not a finding."""


class CleanupError(RuntimeError):
    """Reverting faults or resetting the environment failed. Run `python tasks.py reset`."""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Runner:
    def __init__(
        self,
        config: Config | None = None,
        *,
        reset_fn: Callable[[], None] | None = None,
        injectors: dict[str, FaultInjector] | None = None,
        load_fn: LoadFn | None = None,
        oracle: Oracle | None = None,
        results_dir: Path = results.RESULTS_DIR,
        save_results: bool = True,
    ) -> None:
        self.config = config or load_config()
        self.reset_fn = reset_fn or (lambda: environment.reset(verbose=False))
        self.injectors = injectors if injectors is not None else default_injectors(self.config)
        self.load_fn = load_fn or load_module.run_k6
        self.oracle = oracle or Oracle()
        self.results_dir = results_dir
        self.save_results = save_results

    # ------------------------------------------------------------------ one repeat
    def _repeat(self, fault_set: FaultSet) -> RunMetrics:
        cfg = self.config
        applied: list[FaultAtom] = []
        try:
            self.reset_fn()
            try:
                steady = self.load_fn(cfg.base_rps, cfg.steady_state_warmup_s, cfg.steady_state_s)
            except LoadRunError as exc:
                raise InvalidExperimentError(f"steady-state run failed: {exc}") from exc
            if steady.breach:
                raise InvalidExperimentError(
                    f"steady state breached the SLO with no faults (p95={steady.p95_ms} ms, "
                    f"errors={steady.error_rate}); environment problem, not a finding"
                )
            for atom in fault_set.ordered():
                if atom.kind == "load":
                    continue  # applied through the k6 arrival rate
                applied.append(atom)  # before apply: a half-applied fault must still be reverted
                self.injectors[atom.kind].apply(atom)
            rate = round(cfg.base_rps * fault_set.load_multiplier)
            try:
                return self.load_fn(rate, cfg.warmup_s, cfg.duration_s)
            except LoadRunError as exc:
                raise InvalidExperimentError(f"measured run failed: {exc}") from exc
        finally:
            self._cleanup(applied)

    def _cleanup(self, applied: list[FaultAtom]) -> None:
        """Revert every applied fault (reverse order), then reset. Never skips the reset.

        The reset is authoritative: it restarts the replicas, waits for health and verifies zero
        toxics. So a failed revert (for example a replica slow to become healthy) is only a
        warning when the reset afterwards succeeds; if the reset fails too, CleanupError is raised.
        """
        in_flight = sys.exc_info()[0] is not None  # an error is already propagating
        revert_errors: list[str] = []
        for atom in reversed(applied):
            try:
                self.injectors[atom.kind].revert(atom)
            except Exception as exc:  # noqa: BLE001 - we must keep cleaning up
                revert_errors.append(f"revert {atom.label()}: {exc}")
        try:
            self.reset_fn()
        except Exception as exc:  # noqa: BLE001
            errors = [*revert_errors, f"reset: {exc}"]
            log.error("cleanup problems: %s", "; ".join(errors))
            if not in_flight:  # do not mask an error already in flight
                raise CleanupError("; ".join(errors)) from exc
            return
        if revert_errors:
            log.warning("recovered by reset after: %s", "; ".join(revert_errors))

    # ------------------------------------------------------------------ one experiment
    def run(
        self,
        fault_set: FaultSet,
        strategy: str = "manual",
        reasons: list[str] | None = None,
    ) -> ExperimentResult:
        started = _now()
        runs: list[RunMetrics] = []
        invalid_reason: str | None = None
        try:
            for _ in range(self.config.repeats):
                runs.append(self._repeat(fault_set))
                if self.oracle.decided(runs):
                    break
        except InvalidExperimentError as exc:
            invalid_reason = str(exc)

        if invalid_reason:
            kind, margin, p95, err = INVALID, None, None, None
        else:
            verdict = self.oracle.evaluate(runs)
            kind, margin, p95, err = (
                verdict.kind,
                verdict.margin,
                verdict.p95_ms,
                verdict.error_rate,
            )

        result = ExperimentResult(
            id=results.next_id(self.results_dir) if self.save_results else "exp-unsaved",
            strategy=strategy,
            faults=fault_set.to_list(),
            runs=[r.to_dict() for r in runs],
            verdict=kind,
            margin=margin,
            p95_ms=p95,
            error_rate=err,
            confirmed=False,
            reasons=reasons or [],
            started_at=started,
            finished_at=_now(),
            git_commit=results.git_commit(),
            config_hash=self.config.config_hash,
            invalid_reason=invalid_reason,
        )
        if self.save_results:
            results.save(result, self.results_dir)
        return result

    def confirm(self, fault_set: FaultSet) -> tuple[bool, list[RunMetrics]]:
        """Re-run a FAIL with 3 fresh runs (Section 7 step 8). Confirmed if >=2 of 3 breach."""
        runs = [self._repeat(fault_set) for _ in range(3)]
        return sum(r.breach for r in runs) >= 2, runs

    def is_finding(self, result: ExperimentResult) -> bool:
        return result.verdict == FAIL
