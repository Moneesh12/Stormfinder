"""Recipes as regression tests, against a fake system (no Docker)."""

import xml.etree.ElementTree as ET
from contextlib import contextmanager

import pytest

from stormfinder import results
from stormfinder.export import Recipe, write_recipe
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.models import FAIL, INVALID, PASS
from stormfinder.verify import Case, load_recipes, to_junit, verify_all, verify_recipe

from .fakes import FakeRunner

RULE = [[{"kind": "latency", "target": ["fx1"]}, {"kind": "load", "target": ["journey"]}]]
FAULTS = [FaultAtom("latency", "fx1", 50).to_dict()]


class World:
    def __init__(self, fix_cures=True):
        self.fixed, self.fix_cures, self.events = False, fix_cures, []

    @contextmanager
    def fix_ctx(self, ws):
        self.fixed = True
        self.events.append(f"on {ws}")
        try:
            yield f"{ws} off"
        finally:
            self.fixed = False
            self.events.append("restored")

    def runner(self, rules=RULE):
        world = self

        class R(FakeRunner):
            def _fails(self, fs):
                return super()._fails(fs) and not (world.fixed and world.fix_cures)

        return R(rules)


def recipe(name="r1", expected=FAIL, fix=True):
    spec = {"weak_spot": "WS1", "flag": "F", "value": "off"} if fix else None
    return Recipe(name, "d", FAULTS, 2.0, expected, fix=spec)


@pytest.fixture(autouse=True)
def no_disk(monkeypatch):
    monkeypatch.setattr(results, "save", lambda *a, **k: None)


def test_a_healthy_recipe_reproduces_and_its_fix_cures():
    w = World()
    cases = verify_recipe(recipe(), w.runner(), w.fix_ctx)
    assert [(c.name, c.expected, c.verdict, c.ok) for c in cases] == [
        ("r1::reproduces", FAIL, FAIL, True),
        ("r1::fix-cures", PASS, PASS, True),
    ]
    assert w.events == ["on WS1", "restored"]


def test_a_recipe_without_a_fix_has_one_case():
    w = World()
    assert [c.name for c in verify_recipe(recipe(fix=False), w.runner(), w.fix_ctx)] == [
        "r1::reproduces"
    ]


def test_drift_is_reported_when_the_failure_no_longer_reproduces():
    w = World()
    cases = verify_recipe(recipe(), w.runner(rules=[]), w.fix_ctx)  # system was fixed upstream
    assert not cases[0].ok and cases[0].verdict == PASS


def test_a_fix_that_does_not_cure_is_a_failed_case():
    w = World(fix_cures=False)
    cases = verify_recipe(recipe(), w.runner(), w.fix_ctx)
    assert cases[0].ok and not cases[1].ok


def test_junit_counts_failures_and_errors():
    cases = [
        Case("a", "a::reproduces", FAIL, FAIL, 1.0, "ok"),
        Case("a", "a::fix-cures", PASS, FAIL, 2.0, "p95=900 ms"),
        Case("b", "b::load", PASS, INVALID, 0.0, "bad yaml"),
    ]
    suite = ET.fromstring(to_junit(cases))
    assert (suite.get("tests"), suite.get("failures"), suite.get("errors")) == ("3", "1", "1")
    assert len(suite.findall("testcase")) == 3
    assert "SIMULATION ONLY" in suite.findtext("system-out")
    failure = suite.find("testcase[@name='a::fix-cures']/failure")
    assert "expected PASS, got FAIL" in failure.get("message")


def test_a_directory_of_recipes_runs_end_to_end(tmp_path):
    write_recipe(recipe("good"), tmp_path)
    (tmp_path / "broken.yaml").write_text("name: [unclosed", encoding="utf-8")
    w = World()
    seen = []
    cases = verify_all(tmp_path, w.runner(), w.fix_ctx, on_case=seen.append)
    assert seen == cases
    by_name = {c.name: c for c in cases}
    assert by_name["broken::load"].verdict == INVALID
    assert by_name["good::reproduces"].ok and by_name["good::fix-cures"].ok


def test_recipe_with_a_changed_slo_is_refused(tmp_path):
    r = recipe("lax")
    r.slo = {**r.slo, "p95_ms": 900}
    write_recipe(r, tmp_path)
    recipes, broken = load_recipes(tmp_path)
    assert recipes == [] and broken[0].verdict == INVALID
    assert FaultSet  # keep import used
