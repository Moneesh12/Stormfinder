"""Recipes as regression tests: re-run every saved failure and report in JUnit XML.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
Each recipe gives up to two test cases: it must still reproduce its expected verdict, and, if it
defines a fix, it must pass with that fix on. Any other verdict is a failed test (an INVALID run is
an error: the environment, not the system, was at fault). Standard library only.
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path

from stormfinder import results
from stormfinder.export import SLO, Recipe, RecipeError, read_recipe
from stormfinder.models import INVALID, PASS, ExperimentResult

FixContext = Callable[..., AbstractContextManager[str]]


@dataclass
class Case:
    recipe: str
    name: str  # "<recipe>::reproduces" or "<recipe>::fix-cures"
    expected: str
    verdict: str
    seconds: float
    detail: str  # p95 / error rate / result id, or the reason it could not run

    @property
    def ok(self) -> bool:
        return self.verdict == self.expected


def load_recipes(directory: Path) -> tuple[list[Recipe], list[Case]]:
    """Read every recipe; an unreadable one becomes an error case instead of being skipped."""
    recipes, broken = [], []
    for path in sorted(directory.glob("*.yaml")):
        try:
            recipe = read_recipe(path)
        except (RecipeError, OSError) as exc:
            broken.append(Case(path.stem, f"{path.stem}::load", PASS, INVALID, 0.0, str(exc)))
            continue
        if recipe.slo != SLO:  # the SLO is never tuned to make a recipe pass (CLAUDE.md 19.7)
            broken.append(Case(path.stem, f"{path.stem}::load", PASS, INVALID, 0.0, "SLO differs"))
            continue
        recipes.append(recipe)
    return recipes, broken


def _describe(r: ExperimentResult) -> str:
    p95 = "n/a" if r.p95_ms is None else f"{r.p95_ms:.0f} ms"
    err = "n/a" if r.error_rate is None else f"{r.error_rate:.4f}"
    return f"p95={p95} err={err} ({r.id})"


def verify_recipe(recipe: Recipe, runner, fix_ctx: FixContext) -> list[Case]:
    """Run one recipe's cases. Fix runs are tagged so they never count as cached measurements."""
    cases = []
    t0 = time.monotonic()
    r = runner.run(recipe.fault_set(), strategy="verify", reasons=["recipe verify"])
    cases.append(
        Case(
            recipe.name,
            f"{recipe.name}::reproduces",
            recipe.expected,
            r.verdict,
            time.monotonic() - t0,
            _describe(r),
        )  # fmt: skip
    )
    if recipe.fix:
        t0 = time.monotonic()
        with fix_ctx(recipe.fix["weak_spot"]) as desc:
            r = runner.run(recipe.fault_set(), strategy="verify", reasons=[f"fix {desc}"])
            r.extra["fix"] = desc
            if r.id != "exp-unsaved":
                results.save(r)
        cases.append(
            Case(
                recipe.name,
                f"{recipe.name}::fix-cures",
                PASS,
                r.verdict,
                time.monotonic() - t0,
                f"{desc}: {_describe(r)}",
            )  # fmt: skip
        )
    return cases


def verify_all(
    directory: Path, runner, fix_ctx: FixContext, on_case: Callable[[Case], None] | None = None
) -> list[Case]:
    recipes, cases = load_recipes(directory)
    for case in cases:
        if on_case:
            on_case(case)
    for recipe in recipes:
        for case in verify_recipe(recipe, runner, fix_ctx):
            cases.append(case)
            if on_case:
                on_case(case)
    return cases


def to_junit(cases: list[Case]) -> str:
    """JUnit XML understood by CI systems; failures are wrong verdicts, errors are INVALID runs."""
    suite = ET.Element(
        "testsuite",
        name="stormfinder-recipes",
        tests=str(len(cases)),
        failures=str(sum(1 for c in cases if not c.ok and c.verdict != INVALID)),
        errors=str(sum(1 for c in cases if c.verdict == INVALID)),
        time=f"{sum(c.seconds for c in cases):.1f}",
    )
    ET.SubElement(suite, "system-out").text = "SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS"
    for c in cases:
        tc = ET.SubElement(
            suite, "testcase", classname=c.recipe, name=c.name, time=f"{c.seconds:.1f}"
        )
        if c.verdict == INVALID:
            ET.SubElement(tc, "error", message=f"invalid run: {c.detail}")
        elif not c.ok:
            msg = f"expected {c.expected}, got {c.verdict}: {c.detail}"
            ET.SubElement(tc, "failure", message=msg)
    ET.indent(suite)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(suite, encoding="unicode") + "\n"
    )
