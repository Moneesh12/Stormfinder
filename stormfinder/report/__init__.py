"""HTML report generation: gather results from disk, render one offline file.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from stormfinder import environment, results
from stormfinder.attribution import load_attributions
from stormfinder.config import Config
from stormfinder.evaluation import collect_searches, summarise
from stormfinder.export import RECIPES_DIR, RecipeError, read_recipe
from stormfinder.faults.base import FaultSet
from stormfinder.faults.catalogue import build_atoms
from stormfinder.models import ExperimentResult
from stormfinder.planner.base import fault_key
from stormfinder.report.html import FindingView, ReportData, render_report
from stormfinder.search import load_search
from stormfinder.topology import load_or_discover

REPORTS_DIR = environment.ROOT / "reports"

__all__ = ["REPORTS_DIR", "ReportError", "build_report", "render_report"]


class ReportError(RuntimeError):
    """The report cannot be built from the results on disk."""


def _baseline_rows(config: Config, results_dir: Path) -> list[dict]:
    """Latest valid single-fault result per atom, whichever command measured it.

    `baseline --resume` reuses single-atom probes from the minimiser, so the strategy tag is not
    "baseline" for all of them; the fault set and configuration are what matter.
    """
    latest: dict[tuple, ExperimentResult] = {}
    for r in results.load_all(results_dir):
        if (
            len(r.faults) == 1
            and r.config_hash == config.config_hash
            and r.verdict != "INVALID"
            and not r.extra.get("fix")
        ):
            latest[fault_key(r.faults)] = r
    rows = []
    for atom in build_atoms(config):
        r = latest.get(fault_key(FaultSet.of([atom])))
        if r is not None:
            rows.append(
                {
                    "label": atom.label(),
                    "p95_ms": r.p95_ms,
                    "error_rate": r.error_rate,
                    "margin": r.margin,
                    "verdict": r.verdict,
                }
            )
    return rows


def _recipes_by_weak_spot(recipes_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(recipes_dir.glob("*.yaml")):
        try:
            recipe = read_recipe(path)
        except RecipeError:
            continue
        ws = recipe.weak_spot or (recipe.fix or {}).get("weak_spot")
        if ws:
            out.setdefault(ws, f"../recipes/{path.name}")
    return out


def build_data(
    search_id: str,
    config: Config,
    results_dir: Path = results.RESULTS_DIR,
    recipes_dir: Path = RECIPES_DIR,
) -> ReportData:
    min_path = results_dir / f"min-{search_id}.json"
    if not min_path.exists():
        raise ReportError(f"no minimisation for {search_id}; run `stormfinder minimize <id>`")
    record = load_search(search_id, results_dir)
    by_id = {r.id: r for r in results.load_all(results_dir)}
    steps = {s.result_id: s for s in record.steps}
    recipes = _recipes_by_weak_spot(recipes_dir)
    causes = {
        fault_key(a.faults): a
        for a in load_attributions(results_dir / f"attribution-{search_id}.json")
    }
    findings = []
    for entry in json.loads(min_path.read_text(encoding="utf-8")):
        source = by_id.get(entry["source_id"])
        step = steps.get(entry["source_id"])
        ws = entry.get("weak_spot") if entry.get("reliable_match") else None
        cause = causes.get(fault_key(entry["lowest_levels"]))
        findings.append(
            FindingView(
                minimal=entry["minimal"],
                lowest_levels=entry["lowest_levels"],
                confirmed=entry["confirmed"],
                probes=len(entry["probes"]),
                weak_spot=entry.get("weak_spot"),
                reliable=bool(entry.get("reliable_match")),
                reasons=step.reasons if step else [],
                runs=source.runs if source else [],
                recipe=recipes.get(ws) if ws else None,
                borderline=entry.get("unconfirmed_lower", []),
                root_cause=cause.root_cause if cause else None,
                trials=[asdict(t) for t in cause.trials] if cause else [],
            )
        )
    finished = collect_searches(results_dir, config.config_hash, record.budget)
    comparison = [summarise(r) for r in finished]
    git_commit = results.git_commit()
    return ReportData(
        search_id=search_id,
        topology=load_or_discover(config),
        findings=findings,
        baseline=_baseline_rows(config, results_dir),
        comparison=comparison,
        budget=record.budget,
        generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        git_commit=git_commit,
    )


def build_report(
    search_id: str,
    config: Config,
    results_dir: Path = results.RESULTS_DIR,
    reports_dir: Path = REPORTS_DIR,
    recipes_dir: Path = RECIPES_DIR,
) -> Path:
    """Write reports/<search-id>.html and return its path."""
    data = build_data(search_id, config, results_dir, recipes_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"{search_id}.html"
    path.write_text(render_report(data), encoding="utf-8")
    return path
