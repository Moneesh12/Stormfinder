from stormfinder.config import load_config
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.minimizer import Prober, ddmin, lower_levels, minimise
from stormfinder.models import FAIL

from .fakes import RULES, FakeRunner

CFG = load_config()
A = FaultAtom


def needs(*required):
    """Test function that fails iff every required atom label is present."""
    calls = []

    def test(atoms):
        calls.append(len(atoms))
        labels = {a.label() for a in atoms}
        return all(r in labels for r in required)

    return test, calls


def test_ddmin_finds_single_culprit():
    atoms = [A("latency", "fx1", 50), A("conn_fault", "fx2", 5), A("pool_limit", "ledger", "half"),
             A("latency", "ledger", 100)]  # fmt: skip
    test, _ = needs("pool_limit(ledger,half)")
    assert ddmin(atoms, test) == [A("pool_limit", "ledger", "half")]


def test_ddmin_result_is_one_minimal():
    atoms = [
        A("stop_replica", "fx-2", "on"),
        A("conn_fault", "ledger", 5),
        A("latency", "fx1", 125),
        A("latency", "ledger", 50),
        A("load", "journey", 1.5),
    ]
    test, _ = needs("stop_replica(fx-2,on)", "latency(fx1,125)")
    result = ddmin(atoms, test)
    assert set(a.label() for a in result) == {"stop_replica(fx-2,on)", "latency(fx1,125)"}
    for i in range(len(result)):  # removing any one atom makes it pass
        assert not test(result[:i] + result[i + 1 :])


def test_ddmin_keeps_a_pair_whose_halves_both_pass():
    pair = [A("stop_replica", "fx-2", "on"), A("latency", "fx1", 125)]
    test, calls = needs("stop_replica(fx-2,on)", "latency(fx1,125)")
    assert ddmin(pair, test) == pair
    assert calls == [1, 1]  # only the two singletons were probed


def test_lower_levels_steps_down_while_failing():
    fs = [A("latency", "fx1", 125), A("load", "journey", 2.0)]

    def test(atoms):
        lat = next(a for a in atoms if a.kind == "latency").level
        load = next(a for a in atoms if a.kind == "load").level
        return lat >= 100 and load >= 2.0

    assert lower_levels(fs, test, CFG.catalogue) == [
        A("latency", "fx1", 100),
        A("load", "journey", 2.0),
    ]


def test_minimise_with_fake_runner_returns_documented_shape():
    runner = FakeRunner(RULES)
    src = runner.run(FaultSet.of([A("stop_replica", "fx-2", "on"), A("latency", "fx1", 125)]))
    assert src.verdict == FAIL
    prober = Prober(runner, "fake", results_dir=None)
    m = minimise(src, prober, CFG.catalogue)
    assert {(f["kind"], f["target"]) for f in m.minimal} == {
        ("stop_replica", "fx-2"),
        ("latency", "fx1"),
    }
    assert {"kind": "latency", "target": "fx1", "level": 100} in m.lowest_levels
    assert m.confirmed


class BorderlineRunner(FakeRunner):
    """One probe fails at latency >= 50, but only latency >= 100 survives a 3-run confirmation."""

    def confirm(self, fault_set):
        self.confirms.append(fault_set.label())
        lat = next(a.level for a in fault_set.atoms if a.kind == "latency")
        fail = lat >= 100
        return fail, []


def test_minimise_backs_off_when_the_lowest_level_does_not_confirm(tmp_path):
    rules = [[{"kind": "stop_replica", "target": ["fx-2"]},
              {"kind": "latency", "target": ["fx1"], "min_level": 50}]]  # fmt: skip
    runner = BorderlineRunner(rules)
    src = runner.run(FaultSet.of([A("stop_replica", "fx-2", "on"), A("latency", "fx1", 125)]))
    prober = Prober(runner, "fake", results_dir=tmp_path)
    m = minimise(src, prober, CFG.catalogue, source_confirmed=True)
    assert {"kind": "latency", "target": "fx1", "level": 100} in m.lowest_levels
    assert m.confirmed
    assert m.unconfirmed_lower == [
        [{"kind": "stop_replica", "target": "fx-2", "level": "on"},
         {"kind": "latency", "target": "fx1", "level": 50}]
    ]  # fmt: skip
    # confirmations are cached on disk, so a rerun repeats no confirmation runs
    again = Prober(runner, "fake", results_dir=tmp_path)
    before = len(runner.confirms)
    minimise(src, again, CFG.catalogue, source_confirmed=True)
    assert len(runner.confirms) == before


def test_minimise_falls_back_to_the_confirmed_source():
    class NeverConfirms(FakeRunner):
        def confirm(self, fault_set):
            self.confirms.append(fault_set.label())
            return False, []

    runner = NeverConfirms(RULES)
    src = runner.run(FaultSet.of([A("stop_replica", "fx-2", "on"), A("latency", "fx1", 125)]))
    m = minimise(src, Prober(runner, "fake", results_dir=None), CFG.catalogue,
                 source_confirmed=True)  # fmt: skip
    assert m.confirmed and m.lowest_levels == src.faults  # the search already confirmed it
    assert len(m.unconfirmed_lower) == 1  # latency 100 did not hold


def test_prober_caches_identical_probes():
    runner = FakeRunner(RULES)
    prober = Prober(runner, "fake", results_dir=None)
    atoms = [A("latency", "fx1", 50)]
    prober(atoms)
    prober(atoms)
    assert len(runner.calls) == 1
    assert prober.log[1].cached
