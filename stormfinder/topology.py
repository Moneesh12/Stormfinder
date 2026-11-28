"""Service topology discovered from Jaeger (CLAUDE.md 4.5, 8.1).

Order of sources: Jaeger's dependencies API; if that is empty (Jaeger v2 in-memory returns nothing),
edges are rebuilt from parent/child spans of recent traces (`/api/v3/traces`, OTLP JSON).
Graph facts used by the planner: journey path, fan-in, redundancy groups and bounded-concurrency
nodes (static metadata from stormfinder.yaml), and which Toxiproxy proxy sits on which edge.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import networkx as nx

from stormfinder import environment
from stormfinder.config import Config

ROOT_SERVICE = "gateway"
TOPOLOGY_CACHE = environment.ROOT / "results" / "topology.json"
TOXIPROXY_CONFIG = environment.ROOT / "config" / "toxiproxy.json"


@dataclass(frozen=True)
class Span:
    trace_id: str
    span_id: str
    parent_id: str | None
    service: str
    instance: str | None
    url: str | None


@dataclass
class Topology:
    graph: nx.DiGraph
    root: str
    source: str  # "dependencies" | "traces" | "cache"
    instance_service: dict[str, str] = field(default_factory=dict)  # fx-1 -> fx
    proxy_instance: dict[str, str] = field(default_factory=dict)  # fx1 -> fx-1
    redundancy_groups: dict[str, list[str]] = field(default_factory=dict)  # fx -> [fx-1, fx-2]
    bounded_concurrency: tuple[str, ...] = ()

    # ------------------------------------------------------------------ graph facts
    def journey_nodes(self) -> set[str]:
        if self.root not in self.graph:
            return set()
        return {self.root} | nx.descendants(self.graph, self.root)

    def fan_in(self, node: str) -> int:
        return self.graph.in_degree(node) if node in self.graph else 0

    def calls_in(self, node: str) -> int:
        return sum(d.get("calls", 0) for _, _, d in self.graph.in_edges(node, data=True))

    def highest_fan_in_node(self) -> str | None:
        """Journey node (not the entry point) with most callers, then most calls, then by name."""
        nodes = sorted(n for n in self.journey_nodes() if n != self.root)
        if not nodes:
            return None
        return max(nodes, key=lambda n: (self.fan_in(n), self.calls_in(n)))  # ties: first by name

    def branch_of(self, node: str) -> str | None:
        """First hop below the root on the shortest path to `node` (None for the root itself)."""
        if node == self.root or node not in self.graph:
            return None
        try:
            path = nx.shortest_path(self.graph, self.root, node)
        except nx.NetworkXNoPath:
            return None
        return path[1] if len(path) > 1 else None

    def independent(self, a: str, b: str) -> bool:
        """True if a and b sit on separate branches that only meet at the entry point."""
        if a == b or self.root in (a, b):
            return False
        if nx.has_path(self.graph, a, b) or nx.has_path(self.graph, b, a):
            return False
        ba, bb = self.branch_of(a), self.branch_of(b)
        return ba is not None and bb is not None and ba != bb

    def node_for_target(self, target: str) -> str | None:
        """Map a fault target (container, proxy or 'journey') to the service node it affects."""
        if target == "journey":
            return self.root
        instance = self.proxy_instance.get(target, target)
        return self.instance_service.get(instance, instance if instance in self.graph else None)

    def group_of(self, instance: str) -> str | None:
        for name, members in self.redundancy_groups.items():
            if instance in members:
                return name
        return None

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        return {
            "root": self.root,
            "source": self.source,
            "nodes": sorted(self.graph.nodes),
            "edges": [
                {
                    "parent": a,
                    "child": b,
                    "calls": d.get("calls", 0),
                    "proxies": sorted(d["proxies"]),
                }
                for a, b, d in sorted(self.graph.edges(data=True))
            ],
            "instance_service": self.instance_service,
            "proxy_instance": self.proxy_instance,
            "redundancy_groups": self.redundancy_groups,
            "bounded_concurrency": list(self.bounded_concurrency),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Topology:
        g = nx.DiGraph()
        g.add_nodes_from(data["nodes"])
        for e in data["edges"]:
            g.add_edge(e["parent"], e["child"], calls=e["calls"], proxies=set(e["proxies"]))
        return cls(
            graph=g,
            root=data["root"],
            source="cache",
            instance_service=dict(data["instance_service"]),
            proxy_instance=dict(data["proxy_instance"]),
            redundancy_groups={k: list(v) for k, v in data["redundancy_groups"].items()},
            bounded_concurrency=tuple(data["bounded_concurrency"]),
        )

    def describe(self) -> list[str]:
        lines = [f"source: {self.source}   entry point: {self.root}"]
        for a, b, d in sorted(self.graph.edges(data=True)):
            via = f" via {', '.join(sorted(d['proxies']))}" if d["proxies"] else ""
            lines.append(f"  {a} -> {b}  ({d.get('calls', 0)} calls{via})")
        lines.append(f"  instances: {self.instance_service}")
        lines.append(f"  redundancy groups: {self.redundancy_groups}")
        lines.append(f"  bounded concurrency: {list(self.bounded_concurrency)}")
        lines.append(f"  highest fan-in on path: {self.highest_fan_in_node()}")
        return lines


# ---------------------------------------------------------------------- building


def proxy_ports(path: Path = TOXIPROXY_CONFIG) -> dict[int, str]:
    """Toxiproxy listen port -> proxy name, from config/toxiproxy.json."""
    proxies = json.loads(path.read_text(encoding="utf-8"))
    return {int(p["listen"].rsplit(":", 1)[1]): p["name"] for p in proxies}


def _port_of(url: str | None) -> int | None:
    if not url:
        return None
    parsed = urllib.parse.urlparse(url)
    return parsed.port


def parse_v3_traces(raw: str) -> list[Span]:
    """Parse Jaeger /api/v3/traces output (one or more JSON documents, OTLP layout)."""
    spans: list[Span] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        doc = json.loads(line)
        body = doc.get("result", doc)
        for rs in body.get("resourceSpans", []):
            res = {a["key"]: a["value"] for a in rs.get("resource", {}).get("attributes", [])}
            service = res.get("service.name", {}).get("stringValue")
            instance = res.get("service.instance.id", {}).get("stringValue")
            if not service:
                continue
            for ss in rs.get("scopeSpans", []):
                for sp in ss.get("spans", []):
                    attrs = {a["key"]: a["value"] for a in sp.get("attributes", [])}
                    url = (attrs.get("url.full") or attrs.get("http.url") or {}).get("stringValue")
                    spans.append(
                        Span(
                            trace_id=sp["traceId"],
                            span_id=sp["spanId"],
                            parent_id=sp.get("parentSpanId") or None,
                            service=service,
                            instance=instance,
                            url=url,
                        )
                    )
    return spans


def build_from_spans(spans: list[Span], config: Config, ports: dict[int, str]) -> Topology:
    """Service edge for every parent/child span pair that crosses a service boundary."""
    by_id = {(s.trace_id, s.span_id): s for s in spans}
    g = nx.DiGraph()
    instance_service: dict[str, str] = {}
    proxy_instance: dict[str, str] = {}
    for s in spans:
        g.add_node(s.service)
        if s.instance:
            instance_service[s.instance] = s.service
        parent = by_id.get((s.trace_id, s.parent_id)) if s.parent_id else None
        if parent is None or parent.service == s.service:
            continue
        if not g.has_edge(parent.service, s.service):
            g.add_edge(parent.service, s.service, calls=0, proxies=set())
        edge = g.edges[parent.service, s.service]
        edge["calls"] += 1
        proxy = ports.get(_port_of(parent.url) or -1)
        if proxy:
            edge["proxies"].add(proxy)
            if s.instance:
                proxy_instance[proxy] = s.instance
    return _finish(g, "traces", config, instance_service, proxy_instance)


def build_from_dependencies(deps: list[dict], config: Config) -> Topology:
    g = nx.DiGraph()
    for d in deps:
        g.add_edge(d["parent"], d["child"], calls=int(d.get("callCount", 0)), proxies=set())
    return _finish(g, "dependencies", config, {}, {})


def _finish(
    g: nx.DiGraph,
    source: str,
    config: Config,
    instance_service: dict[str, str],
    proxy_instance: dict[str, str],
) -> Topology:
    # Static metadata fills what traces cannot show (e.g. a proxy that saw no traffic).
    for proxy, container in config.proxies.items():
        proxy_instance.setdefault(proxy, container)
    for group, members in config.redundancy_groups.items():
        for member in members:
            instance_service.setdefault(member, group)
    for container in config.containers:
        instance_service.setdefault(container, container)
    return Topology(
        graph=g,
        root=ROOT_SERVICE,
        source=source,
        instance_service=instance_service,
        proxy_instance=proxy_instance,
        redundancy_groups=dict(config.redundancy_groups),
        bounded_concurrency=tuple(config.bounded_concurrency),
    )


# ---------------------------------------------------------------------- discovery


def _fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=15) as resp:
        return resp.read().decode()


def fetch_dependencies(lookback_s: int = 3600) -> list[dict]:
    end_ms = int(time.time() * 1000)
    raw = _fetch(
        f"{environment.JAEGER_URL}/api/dependencies?endTs={end_ms}&lookback={lookback_s * 1000}"
    )
    return json.loads(raw).get("data") or []


def fetch_traces(lookback_s: int = 1800, depth: int = 30) -> list[Span]:
    end = datetime.now(UTC)
    start = end - timedelta(seconds=lookback_s)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    query = urllib.parse.urlencode(
        {
            "query.service_name": ROOT_SERVICE,
            "query.start_time_min": start.strftime(fmt),
            "query.start_time_max": (end + timedelta(minutes=1)).strftime(fmt),
            "query.search_depth": depth,
        }
    )
    try:
        return parse_v3_traces(_fetch(f"{environment.JAEGER_URL}/api/v3/traces?{query}"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # no traces in the window
            return []
        raise


def discover(config: Config, generate_traffic: bool = True, save: bool = True) -> Topology:
    """Build the topology from Jaeger. If Jaeger has no traces, send 5 s of synthetic load first."""
    deps = fetch_dependencies()
    if deps:
        topo = build_from_dependencies(deps, config)
    else:
        spans = fetch_traces()
        if not spans and generate_traffic:
            from stormfinder.load import run_k6

            run_k6(config.base_rps, 0, 5)
            time.sleep(6)  # let the batch span processors export
            spans = fetch_traces()
        if not spans:
            raise RuntimeError("Jaeger has no traces; is the stack up (python tasks.py up)?")
        topo = build_from_spans(spans, config, proxy_ports())
    if save:
        TOPOLOGY_CACHE.parent.mkdir(parents=True, exist_ok=True)
        TOPOLOGY_CACHE.write_text(json.dumps(topo.to_dict(), indent=2), encoding="utf-8")
    return topo


def load_or_discover(config: Config, refresh: bool = False) -> Topology:
    if TOPOLOGY_CACHE.exists() and not refresh:
        return Topology.from_dict(json.loads(TOPOLOGY_CACHE.read_text(encoding="utf-8")))
    return discover(config)
