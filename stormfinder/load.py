"""Run the k6 container against the gateway and judge the run against the SLO."""

from __future__ import annotations

import json
from pathlib import Path

from stormfinder import environment
from stormfinder.models import RunMetrics
from stormfinder.slo import compute_slo

K6_SUMMARY = environment.ROOT / "results" / "k6" / "last.json"


class LoadRunError(RuntimeError):
    """k6 failed to run or produced no usable measurement."""


def run_k6(
    rate: int, warmup_s: int, duration_s: int, summary_path: Path = K6_SUMMARY
) -> RunMetrics:
    """Run k6 (in Docker, on the private compose network) and return the measured-window metrics."""
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.unlink(missing_ok=True)
    # --no-deps is essential: without it `compose run` would restart a replica the experiment
    # has just stopped (payments depends on both fx replicas).
    result = environment.compose(
        "--profile", "tools", "run", "--rm", "-T", "--no-deps",
        "-e", f"RATE={rate}", "-e", f"WARMUP_S={warmup_s}", "-e", f"DURATION_S={duration_s}",
        "k6", check=False, capture=True,
    )  # fmt: skip
    # k6 exits 99 when its own thresholds are crossed; the SLO verdict is ours, not k6's.
    if result.returncode not in (0, 99):
        raise LoadRunError(f"k6 failed (exit {result.returncode}): {(result.stderr or '')[-300:]}")
    return read_summary(summary_path)


def read_summary(path: Path) -> RunMetrics:
    if not path.exists():
        raise LoadRunError("k6 produced no summary file")
    data = json.loads(path.read_text(encoding="utf-8"))
    p95, err, requests = data.get("p95_ms"), data.get("error_rate"), data.get("requests")
    if p95 is None or err is None or not requests:
        raise LoadRunError(f"k6 summary has no measured data: {data}")
    slo = compute_slo(float(p95), float(err))
    return RunMetrics(
        p95_ms=round(slo.p95_ms, 1),
        error_rate=round(slo.error_rate, 4),
        requests=int(requests),
        margin=round(slo.margin, 3),
        breach=slo.breach,
    )
