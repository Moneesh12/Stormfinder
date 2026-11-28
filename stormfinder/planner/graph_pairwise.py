"""Graph-guided pairwise search (CLAUDE.md 8.2).

Every valid pair of atoms is scored from the dependency graph and stormfinder.yaml metadata only:
  +3 redundancy cut: one atom removes a member of a redundancy group and the other slows or drops
     the hop of a remaining member
  +2 both atoms affect nodes on the measured journey path
  +2 one atom is extra load and the other affects a bounded-concurrency node
  +1 an atom targets the highest fan-in node on the path
  -2 the atoms sit on independent branches that only meet at the entry point
Ties: higher levels first, then a deterministic order. Already-tested pairs are skipped.
"""

from __future__ import annotations

from collections.abc import Sequence

from stormfinder.config import Config
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.faults.catalogue import valid_pairs
from stormfinder.models import ExperimentResult
from stormfinder.planner.base import Candidate, fault_key, tested_keys
from stormfinder.topology import Topology

HOP_FAULTS = {"latency", "conn_fault"}


class GraphPairwise:
    name = "graph"

    def __init__(self, atoms: list[FaultAtom], topology: Topology, config: Config) -> None:
        self.topology = topology
        self.config = config
        scored = [self.score(p) for p in valid_pairs(atoms)]
        scored.sort(key=lambda c: (-c.score, -self._level_rank(c.fault_set), c.fault_set.label()))
        self._order = scored

    # ------------------------------------------------------------------ scoring
    def _level_rank(self, fs: FaultSet) -> float:
        """0..1 per atom: position of its level within the catalogue's levels for that kind."""
        total = 0.0
        for atom in fs.atoms:
            levels = self.config.catalogue[atom.kind]["levels"]
            if len(levels) > 1 and atom.level in levels:
                total += levels.index(atom.level) / (len(levels) - 1)
            else:
                total += 1.0
        return total

    def _node(self, atom: FaultAtom) -> str | None:
        return self.topology.node_for_target(atom.target)

    def _redundancy_cut(self, a: FaultAtom, b: FaultAtom) -> str | None:
        for stop, hop in ((a, b), (b, a)):
            if stop.kind != "stop_replica" or hop.kind not in HOP_FAULTS:
                continue
            group = self.topology.group_of(stop.target)
            hop_instance = self.topology.proxy_instance.get(hop.target)
            if group and hop_instance and hop_instance != stop.target:
                if self.topology.group_of(hop_instance) == group:
                    verb = "slowed" if hop.kind == "latency" else "losing connections"
                    return (
                        f"redundancy cut on {group}: {stop.target} removed and the remaining "
                        f"replica {hop_instance} is {verb}"
                    )
        return None

    def score(self, fs: FaultSet) -> Candidate:
        a, b = fs.ordered()
        topo = self.topology
        journey = topo.journey_nodes()
        na, nb = self._node(a), self._node(b)
        score = 0.0
        reasons: list[str] = []

        cut = self._redundancy_cut(a, b)
        if cut:
            score += 3
            reasons.append(cut)
        if na in journey and nb in journey:
            score += 2
            reasons.append("both faults are on the payment journey path")
        for load, other in ((a, b), (b, a)):
            node = self._node(other)
            if load.kind == "load" and other.kind != "load" and node in topo.bounded_concurrency:
                score += 2
                reasons.append(f"extra load on a bounded-concurrency node ({node})")
                break
        hub = topo.highest_fan_in_node()
        if hub and any(x.kind != "load" and self._node(x) == hub for x in (a, b)):
            score += 1
            reasons.append(f"targets the highest fan-in node on the path ({hub})")
        if na and nb and topo.independent(na, nb):
            score -= 2
            reasons.append(f"{na} and {nb} are on independent branches")
        if not reasons:
            reasons.append("no graph signal")
        return Candidate(fs, score, tuple(reasons))

    # ------------------------------------------------------------------ strategy
    def ranked(self) -> list[Candidate]:
        return list(self._order)

    def next_candidates(
        self, history: Sequence[ExperimentResult], remaining_budget: int
    ) -> list[Candidate]:
        done = tested_keys(history)
        return [c for c in self._order if fault_key(c.fault_set) not in done]
