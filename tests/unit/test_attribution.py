"""Counterfactual root-cause attribution, with a fake system whose failure depends on the fixes."""

from contextlib import contextmanager

import pytest

from stormfinder import fixes, results
from stormfinder.attribution import (
    MECHANISM,
    Attribution,
    attribute,
    load_attributions,
    save_attributions,
)
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.models import FAIL, PASS

from .fakes import FakeRunner

FS = FaultSet.of([FaultAtom("latency", "fx1", 50), FaultAtom("load", "journey", 2.0)])


class World:
    """Fake DemoPay: the failure is cured when `cures(active_fixes)` is true."""

    def __init__(self, cures):
        self.cures, self.active, self.events = cures, set(), []

    @contextmanager
    def fix_ctx(self, *weak_spots):
        self.active = set(weak_spots)
        self.events.append(f"on {'+'.join(weak_spots)}")
        try:
            yield ", ".join(weak_spots) + " off"
        finally:
            self.active = set()
            self.events.append("restored")

    def runner(self):
        world = self

        class R(FakeRunner):
            def _fails(self, fs):
                return not world.cures(world.active)

        return R([])


@pytest.fixture(autouse=True)
def no_disk(monkeypatch):
    monkeypatch.setattr(results, "save", lambda *a, **k: None)


def run(cures):
    world = World(cures)
    return attribute(FS, world.runner(), world.fix_ctx), world


def test_a_single_fix_that_cures_is_the_root_cause_and_pairs_are_skipped():
    att, world = run(lambda active: "WS1" in active)
    assert [(t.fixes, t.verdict) for t in att.trials] == [
        (["WS1"], PASS),
        (["WS2"], FAIL),
        (["WS3"], FAIL),
    ]
    assert att.cured_by == [["WS1"]]
    assert "WS1" in att.root_cause and MECHANISM["WS1"] in att.root_cause
    assert "WS2:" not in att.root_cause


def test_when_no_single_fix_cures_pairs_are_tried():
    att, _ = run(lambda active: {"WS1", "WS2"} <= active)
    assert [t.fixes for t in att.trials] == [
        ["WS1"], ["WS2"], ["WS3"], ["WS1", "WS2"], ["WS1", "WS3"], ["WS2", "WS3"],
    ]  # fmt: skip
    assert att.cured_by == [["WS1", "WS2"]]
    assert "WS1 + WS2" in att.root_cause


def test_a_failure_nothing_cures_is_not_blamed_on_a_planted_flaw():
    att, _ = run(lambda active: False)
    assert len(att.trials) == 6 and all(not t.cured for t in att.trials)
    assert att.cured_by == []
    assert att.root_cause.startswith("no planted flaw")


def test_two_independent_cures_are_both_reported():
    att, _ = run(lambda active: bool(active & {"WS1", "WS2"}))
    assert att.cured_by == [["WS1"], ["WS2"]]
    assert "WS1 or WS2" in att.root_cause


def test_every_fix_is_switched_off_again_after_its_trial():
    _, world = run(lambda active: "WS3" in active)
    assert world.events == ["on WS1", "restored", "on WS2", "restored", "on WS3", "restored"]


def test_trial_results_are_tagged_so_they_are_never_cached(monkeypatch):
    saved = []
    monkeypatch.setattr(results, "save", lambda r, *a, **k: saved.append(r))
    world = World(lambda active: "WS1" in active)
    attribute(FS, world.runner(), world.fix_ctx)
    assert saved and all(r.extra.get("fix") for r in saved)
    assert all(r.strategy == "attribute" for r in saved)


def test_attributions_round_trip_through_json(tmp_path):
    att, _ = run(lambda active: "WS1" in active)
    path = tmp_path / "a.json"
    save_attributions(path, [att])
    again = load_attributions(path)
    assert again[0].faults == att.faults
    assert again[0].cured_by == [["WS1"]]
    assert isinstance(again[0], Attribution)
    assert load_attributions(tmp_path / "missing.json") == []


def test_on_trial_callback_sees_each_trial_in_order():
    seen = []
    world = World(lambda active: "WS2" in active)
    attribute(FS, world.runner(), world.fix_ctx, on_trial=lambda t: seen.append(t.fixes))
    assert seen == [["WS1"], ["WS2"], ["WS3"]]


# ----------------------------------------------------------------- fixes.py (several flags)
def test_several_fixes_recreate_each_service_once_and_restore_it(monkeypatch):
    calls = []
    monkeypatch.setattr(fixes, "_recreate", lambda svc, flags: calls.append((svc, dict(flags))))
    monkeypatch.setattr(fixes.environment, "reset", lambda verbose=False: calls.append("reset"))
    with fixes.fix_enabled("WS1", "WS2", "WS3") as desc:
        assert "WS1_FAILOVER_CAPACITY=off on payments" in desc
        assert "WS3_POOL_LEAK=off on ledger" in desc
    assert calls == [
        ("payments", {"WS1_FAILOVER_CAPACITY": "off", "WS2_RETRY_STORM": "off"}),
        ("ledger", {"WS3_POOL_LEAK": "off"}),
        ("payments", {}),
        ("ledger", {}),
        "reset",
    ]


def test_a_failed_recreate_still_restores_what_it_touched(monkeypatch):
    calls = []

    def recreate(svc, flags):
        calls.append((svc, dict(flags)))
        if flags and svc == "ledger":
            raise fixes.FixError("boom")

    monkeypatch.setattr(fixes, "_recreate", recreate)
    monkeypatch.setattr(fixes.environment, "reset", lambda verbose=False: calls.append("reset"))
    with pytest.raises(fixes.FixError), fixes.fix_enabled("WS1", "WS3"):
        pass
    assert ("payments", {}) in calls and ("ledger", {}) in calls and calls[-1] == "reset"


def test_fix_enabled_needs_a_known_weak_spot():
    with pytest.raises(fixes.FixError):
        with fixes.fix_enabled():
            pass
    with pytest.raises(fixes.FixError):
        with fixes.fix_enabled("WS1", "WS9"):
            pass
