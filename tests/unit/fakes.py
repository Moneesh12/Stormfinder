"""FakeRunner: a simulated system with known failing combinations, for millisecond tests."""

from __future__ import annotations

from stormfinder.faults.base import FaultSet
from stormfinder.models import FAIL, PASS, ExperimentResult, RunMetrics


def _cond_ok(atom, cond: dict) -> bool:
    if atom.kind != cond["kind"] or atom.target not in cond["target"]:
        return False
    return "min_level" not in cond or float(atom.level) >= float(cond["min_level"])


def rule_hits(fault_set: FaultSet, rule: list[dict]) -> bool:
    """True if distinct atoms satisfy every condition of the rule (so supersets fail too)."""
    atoms = list(fault_set.atoms)

    def place(i: int, used: frozenset) -> bool:
        if i == len(rule):
            return True
        return any(
            j not in used and _cond_ok(a, rule[i]) and place(i + 1, used | {j})
            for j, a in enumerate(atoms)
        )

    return place(0, frozenset())


class FakeRunner:
    def __init__(self, rules: list[list[dict]], flaky_confirm: bool = False) -> None:
        self.rules = rules
        self.flaky_confirm = flaky_confirm
        self.calls: list[str] = []
        self.confirms: list[str] = []
        self._n = 0

    def _fails(self, fs: FaultSet) -> bool:
        return any(rule_hits(fs, r) for r in self.rules)

    def run(self, fault_set, strategy="manual", reasons=None) -> ExperimentResult:
        self._n += 1
        self.calls.append(fault_set.label())
        fail = self._fails(fault_set)
        run = RunMetrics(900.0 if fail else 120.0, 0.0, 400, -2.0 if fail else 0.6, fail)
        return ExperimentResult(
            id=f"exp-fake-{self._n:04d}",
            strategy=strategy,
            faults=fault_set.to_list(),
            runs=[run.to_dict(), run.to_dict()],
            verdict=FAIL if fail else PASS,
            margin=run.margin,
            p95_ms=run.p95_ms,
            error_rate=0.0,
            confirmed=False,
            reasons=reasons or [],
            started_at="",
            finished_at="",
            git_commit="fake",
            config_hash="fake",
        )

    def confirm(self, fault_set):
        self.confirms.append(fault_set.label())
        fail = self._fails(fault_set) and not self.flaky_confirm
        run = RunMetrics(900.0 if fail else 120.0, 0.0, 400, -2.0 if fail else 0.6, fail)
        return fail, [run, run, run]


# Mirrors the shape of the real weak spots, written independently of the ground-truth file.
def _c(kind: str, targets: list[str], min_level=None) -> dict:
    cond = {"kind": kind, "target": targets}
    if min_level is not None:
        cond["min_level"] = min_level
    return cond


RULES = [
    [_c("stop_replica", ["fx-2"]), _c("latency", ["fx1"], 100)],
    [_c("stop_replica", ["fx-1"]), _c("latency", ["fx2"], 100)],
    [_c("latency", ["fx1", "fx2"], 50), _c("load", ["journey"], 2.0)],
    [_c("pool_limit", ["ledger"]), _c("conn_fault", ["ledger"], 10)],
]
