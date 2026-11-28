"""Plain data records shared by the runner, oracle and results store."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

PASS = "PASS"
FAIL = "FAIL"
INVALID = "INVALID"


@dataclass(frozen=True)
class RunMetrics:
    """One k6 run judged against the SLO."""

    p95_ms: float
    error_rate: float
    requests: int
    margin: float
    breach: bool

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Verdict:
    kind: str  # PASS | FAIL | INVALID
    margin: float | None = None
    p95_ms: float | None = None
    error_rate: float | None = None


@dataclass
class ExperimentResult:
    id: str
    strategy: str
    faults: list[dict]
    runs: list[dict]
    verdict: str
    margin: float | None
    p95_ms: float | None
    error_rate: float | None
    confirmed: bool
    reasons: list[str]
    started_at: str
    finished_at: str
    git_commit: str
    config_hash: str
    invalid_reason: str | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ExperimentResult:
        return cls(**data)
