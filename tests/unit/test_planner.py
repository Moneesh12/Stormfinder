import re
from pathlib import Path

import networkx as nx

from stormfinder.config import load_config
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.faults.catalogue import build_atoms, valid_pairs
from stormfinder.planner import GraphPairwise, RandomSearch, fault_key
from stormfinder.topology import Topology

from .fakes import FakeRunner

CFG = load_config()
ATOMS = build_atoms(CFG)
ROOT = Path(__file__).resolve().parents[2]


def hand_made_topology() -> Topology:
    g = nx.DiGraph()
    for a, b in [("gateway", "auth"), ("gateway", "payments"), ("payments", "fx"),
                 ("payments", "ledger")]:  # fmt: skip
        g.add_edge(a, b, calls=10, proxies=set())
    return Topology(
        graph=g,
        root="gateway",
        source="test",
        instance_service={"fx-1": "fx", "fx-2": "fx", "ledger": "ledger"},
        proxy_instance={"fx1": "fx-1", "fx2": "fx-2", "ledger": "ledger"},
        redundancy_groups={"fx": ["fx-1", "fx-2"]},
        bounded_concurrency=("fx", "ledger"),
    )


def test_graph_ranks_a_redundancy_cut_pair_first():
    top = GraphPairwise(ATOMS, hand_made_topology(), CFG).ranked()[0]
    kinds = {a.kind for a in top.fault_set.atoms}
    assert kinds in ({"stop_replica", "latency"}, {"stop_replica", "conn_fault"})
    stop = next(a for a in top.fault_set.atoms if a.kind == "stop_replica")
    hop = next(a for a in top.fault_set.atoms if a.kind != "stop_replica")
    assert {"fx-1": "fx2", "fx-2": "fx1"}[stop.target] == hop.target  # the *other* replica
    assert any("redundancy cut" in r for r in top.reasons)
    assert top.score == 5


def test_stopping_a_replica_and_slowing_the_same_one_is_not_a_cut():
    g = GraphPairwise(ATOMS, hand_made_topology(), CFG)
    same = g.score(
        FaultSet.of([FaultAtom("stop_replica", "fx-1", "on"), FaultAtom("latency", "fx1", 125)])
    )
    assert not any("redundancy cut" in r for r in same.reasons)


def test_load_on_bounded_node_scores_above_plain_pairs():
    g = GraphPairwise(ATOMS, hand_made_topology(), CFG)
    load = g.score(
        FaultSet.of([FaultAtom("latency", "ledger", 50), FaultAtom("load", "journey", 2.0)])
    )
    plain = g.score(
        FaultSet.of([FaultAtom("latency", "ledger", 50), FaultAtom("conn_fault", "fx1", 5)])
    )
    assert load.score == 4 and plain.score == 2


def test_independent_branches_are_penalised():
    topo = hand_made_topology()
    topo.graph.add_edge("gateway", "audit", calls=1, proxies=set())  # a separate branch
    topo.instance_service["audit"] = "audit"
    assert topo.independent("audit", "ledger")
    assert not topo.independent("fx", "ledger")  # both under payments


def test_ties_prefer_higher_levels():
    ranked = GraphPairwise(ATOMS, hand_made_topology(), CFG).ranked()
    cuts = [c for c in ranked if c.score == 5]
    first_latency = next(c for c in cuts if any(a.kind == "latency" for a in c.fault_set.atoms))
    assert any(a.level == 125 for a in first_latency.fault_set.atoms)


def test_graph_ranking_is_complete_and_skips_tested_pairs():
    g = GraphPairwise(ATOMS, hand_made_topology(), CFG)
    ranked = g.ranked()
    assert len(ranked) == len(valid_pairs(ATOMS)) == 176
    runner = FakeRunner([])
    done = [runner.run(ranked[0].fault_set)]
    nxt = g.next_candidates(done, 29)
    assert fault_key(ranked[0].fault_set) not in {fault_key(c.fault_set) for c in nxt}
    assert len(nxt) == 175


def test_random_search_is_seeded_and_never_repeats():
    a = [fault_key(c.fault_set) for c in RandomSearch(ATOMS, 42).next_candidates([], 30)]
    b = [fault_key(c.fault_set) for c in RandomSearch(ATOMS, 42).next_candidates([], 30)]
    c = [fault_key(c.fault_set) for c in RandomSearch(ATOMS, 7).next_candidates([], 30)]
    assert a == b and a != c
    assert len(set(a)) == len(a) == 176


def test_planner_and_search_never_read_the_ground_truth():
    pkg = ROOT / "stormfinder"
    sources = [*(pkg / "planner").glob("*.py"), pkg / "search.py", pkg / "topology.py"]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        code = re.sub(r'""".*?"""', "", text, flags=re.S)  # docstrings may mention the rule
        for banned in ("weak-spots", "weak_spots", "ground-truth", "ground_truth", "evaluation"):
            assert banned not in code, f"{path.name} references {banned}"
