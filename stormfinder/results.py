"""Experiment result store: results/<id>.json (git-ignored)."""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

from stormfinder import environment
from stormfinder.faults.base import FaultSet
from stormfinder.models import ExperimentResult

RESULTS_DIR = environment.ROOT / "results"


def next_id(results_dir: Path = RESULTS_DIR, today: date | None = None) -> str:
    stamp = (today or date.today()).strftime("%Y%m%d")
    results_dir.mkdir(parents=True, exist_ok=True)
    existing = list(results_dir.glob(f"exp-{stamp}-*.json"))
    return f"exp-{stamp}-{len(existing) + 1:04d}"


def save(result: ExperimentResult, results_dir: Path = RESULTS_DIR) -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"{result.id}.json"
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return path


def load_all(results_dir: Path = RESULTS_DIR) -> list[ExperimentResult]:
    out = []
    for path in sorted(results_dir.glob("exp-*.json")):
        out.append(ExperimentResult.from_dict(json.loads(path.read_text(encoding="utf-8"))))
    return out


def find_cached(
    fault_set: FaultSet, config_hash: str, results_dir: Path = RESULTS_DIR
) -> ExperimentResult | None:
    """Latest non-invalid result for the identical fault set under the identical config."""
    wanted = fault_set.to_list()
    for result in reversed(load_all(results_dir)):
        if (
            result.faults == wanted
            and result.config_hash == config_hash
            and result.verdict != "INVALID"
            and not result.extra.get("fix")  # measured with a fix on: not the system under test
        ):
            return result
    return None


def git_commit() -> str:
    try:
        run = lambda *a: subprocess.run(  # noqa: E731
            ["git", *a], cwd=environment.ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
        commit = run("rev-parse", "--short", "HEAD")
        return commit + ("-dirty" if run("status", "--porcelain") else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
