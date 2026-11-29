"""`stormfinder rerun`, the fix flags and result caching, without Docker."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from stormfinder import cli, fixes, results
from stormfinder.config import load_config
from stormfinder.export import Recipe, write_recipe
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.models import FAIL, PASS, ExperimentResult

from .fakes import RULES, FakeRunner

CFG = load_config()
WS1 = FaultSet.of([FaultAtom("stop_replica", "fx-2", "on"), FaultAtom("latency", "fx1", 100)])


class FixAwareRunner(FakeRunner):
    """Fails the WS1 pair unless the fix is on (set by the fake fix_enabled below)."""

    fix_on = False

    def _fails(self, fs):
        return not FixAwareRunner.fix_on and super()._fails(fs)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    FixAwareRunner.fix_on = False
    events: list[str] = []

    @contextmanager
    def fake_fix(weak_spot):
        events.append(f"fix {weak_spot} on")
        FixAwareRunner.fix_on = True
        try:
            yield f"{weak_spot} off"
        finally:
            FixAwareRunner.fix_on = False
            events.append(f"fix {weak_spot} restored")

    monkeypatch.setattr("stormfinder.runner.Runner", lambda: FixAwareRunner(RULES))
    monkeypatch.setattr(fixes, "fix_enabled", fake_fix)
    monkeypatch.setattr(results, "save", lambda *a, **k: None)
    recipe = Recipe.from_fault_set(
        "ws1-test", "t", WS1, created_from="exp-1",
        fix={"weak_spot": "WS1", "flag": "WS1_FAILOVER_CAPACITY", "value": "off"},
    )  # fmt: skip
    return SimpleNamespace(path=write_recipe(recipe, tmp_path), events=events)


def args(path, fix=False):
    return SimpleNamespace(recipe=str(path), fix=fix)


def test_rerun_fails_as_the_recipe_expects(rig, capsys):
    assert cli.cmd_rerun(args(rig.path)) == 0
    assert "OK: verdict FAIL, expected FAIL" in capsys.readouterr().out
    assert rig.events == []  # no fix was touched


def test_rerun_with_fix_expects_and_gets_a_pass(rig, capsys):
    assert cli.cmd_rerun(args(rig.path, fix=True)) == 0
    assert "OK: verdict PASS, expected PASS" in capsys.readouterr().out
    assert rig.events == ["fix WS1 on", "fix WS1 restored"]


def test_rerun_reports_an_unexpected_verdict(rig, capsys):
    FixAwareRunner.fix_on = True  # the system passes even without the fix: expectation not met
    assert cli.cmd_rerun(args(rig.path)) == 1
    assert "UNEXPECTED" in capsys.readouterr().out


def test_rerun_refuses_a_recipe_with_a_different_slo(rig, tmp_path, capsys):
    text = rig.path.read_text(encoding="utf-8").replace("p95_ms: 300", "p95_ms: 900")
    rig.path.write_text(text, encoding="utf-8")
    assert cli.cmd_rerun(args(rig.path)) == 1
    assert "SLO" in capsys.readouterr().err


def test_unknown_weak_spot_is_refused():
    with pytest.raises(fixes.FixError):
        with fixes.fix_enabled("WS9"):
            pass


def test_fix_flags_are_restored_even_if_the_body_fails(monkeypatch):
    calls = []
    monkeypatch.setattr(fixes, "_recreate", lambda svc, flags: calls.append((svc, flags)))
    monkeypatch.setattr(fixes.environment, "reset", lambda verbose=False: calls.append("reset"))
    with pytest.raises(RuntimeError):
        with fixes.fix_enabled("WS3"):
            raise RuntimeError("boom")
    assert calls == [("ledger", {"WS3_POOL_LEAK": "off"}), ("ledger", {}), "reset"]


def test_exported_recipes_use_the_fix_that_was_shown_to_work():
    # WS2's own flag alone does not cure the WS2 pair; the pool-size fix (WS1's flag) does.
    assert cli.FIX_OF == {"WS1": "WS1", "WS2": "WS1"}
    assert "WS3" not in cli.FIX_OF  # no verified fix yet
    assert all(cli.FIX_OF[ws] in fixes.FIXES for ws in cli.FIX_OF)


def test_every_fix_targets_the_service_that_reads_its_flag():
    assert fixes.FIXES == {
        "WS1": ("WS1_FAILOVER_CAPACITY", "payments"),
        "WS2": ("WS2_RETRY_STORM", "payments"),
        "WS3": ("WS3_POOL_LEAK", "ledger"),
    }


def test_results_measured_with_a_fix_are_never_reused_as_cache(tmp_path):
    base = dict(
        id="exp-1", strategy="rerun", faults=WS1.to_list(), runs=[], margin=0.5, p95_ms=100.0,
        error_rate=0.0, confirmed=False, reasons=[], started_at="", finished_at="",
        git_commit="x", config_hash=CFG.config_hash,
    )  # fmt: skip
    fixed = ExperimentResult(**base, verdict=PASS, extra={"fix": "WS1 off"})
    results.save(fixed, tmp_path)
    assert results.find_cached(WS1, CFG.config_hash, tmp_path) is None
    plain = ExperimentResult(**{**base, "id": "exp-2"}, verdict=FAIL)
    results.save(plain, tmp_path)
    assert results.find_cached(WS1, CFG.config_hash, tmp_path).id == "exp-2"
