from stormfinder.config import load_config
from stormfinder.faults.catalogue import build_atoms
from stormfinder.planner import GraphPairwise, RandomSearch
from stormfinder.search import SearchRecord, run_search

from .fakes import RULES, FakeRunner
from .test_planner import hand_made_topology

CFG = load_config()
ATOMS = build_atoms(CFG)


def test_graph_search_end_to_end_with_fake_runner():
    runner = FakeRunner(RULES)
    strategy = GraphPairwise(ATOMS, hand_made_topology(), CFG)
    rec = run_search(strategy, runner, 30, "fake", results_dir=None)
    assert len(rec.steps) == 30
    assert len(runner.calls) == 30  # confirmations are not budgeted experiments
    assert len(runner.confirms) == len(rec.findings) > 0
    assert rec.first_finding_index <= 3  # a redundancy cut that fails comes first
    found = {s.faults[0]["kind"] + "+" + s.faults[1]["kind"] for s in rec.findings}
    assert "stop_replica+latency" in found and "latency+load" in found


def test_graph_beats_random_to_first_finding_on_fake_system():
    graph = run_search(GraphPairwise(ATOMS, hand_made_topology(), CFG), FakeRunner(RULES), 30, "f",
                       results_dir=None)  # fmt: skip
    firsts = []
    for seed in (1, 2, 3):
        rec = run_search(RandomSearch(ATOMS, seed), FakeRunner(RULES), 30, "f", results_dir=None)
        firsts.append(rec.first_finding_index or 31)
    assert graph.first_finding_index < sorted(firsts)[1]  # median of 3 seeds


def test_unconfirmed_fail_is_not_a_finding():
    runner = FakeRunner(RULES, flaky_confirm=True)
    rec = run_search(
        GraphPairwise(ATOMS, hand_made_topology(), CFG), runner, 5, "f", results_dir=None
    )
    assert any(s.verdict == "FAIL" for s in rec.steps)
    assert rec.findings == [] and rec.first_finding_index is None


def test_budget_is_respected_and_no_pair_repeats():
    rec = run_search(RandomSearch(ATOMS, 42), FakeRunner([]), 12, "f", results_dir=None)
    keys = [tuple(sorted(str(f) for f in s.faults)) for s in rec.steps]
    assert len(keys) == 12 == len(set(keys))


def test_search_record_round_trip(tmp_path):
    rec = run_search(RandomSearch(ATOMS, 1), FakeRunner(RULES), 4, "f", results_dir=tmp_path)
    saved = list(tmp_path.glob("search-*.json"))
    assert len(saved) == 1
    import json

    back = SearchRecord.from_dict(json.loads(saved[0].read_text(encoding="utf-8")))
    assert back.id == rec.id and len(back.steps) == 4
