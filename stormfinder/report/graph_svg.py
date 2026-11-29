"""Dependency graph as inline SVG (no external CSS, fonts or JavaScript).

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
Layout: one column per distance from the entry point, nodes stacked within a column. Styling
comes from CSS classes defined by the report page (`.node`, `.node.hot`, `.edge`, `.edge.hot`).
"""

from __future__ import annotations

from html import escape

import networkx as nx

from stormfinder.topology import Topology

NODE_W, NODE_H = 150, 54
COL_GAP, ROW_GAP, PAD = 80, 28, 24


def failure_path(topology: Topology, nodes: set[str]) -> tuple[set[str], set[tuple[str, str]]]:
    """Nodes and edges on the shortest paths from the entry point to each affected node."""
    hot_nodes: set[str] = set()
    hot_edges: set[tuple[str, str]] = set()
    for node in nodes:
        if node not in topology.graph:
            continue
        if node == topology.root:
            hot_nodes.add(node)
            continue
        try:
            path = nx.shortest_path(topology.graph, topology.root, node)
        except nx.NetworkXNoPath:
            hot_nodes.add(node)
            continue
        hot_nodes.update(path)
        hot_edges.update(zip(path, path[1:], strict=False))
    return hot_nodes, hot_edges


def _layers(topology: Topology) -> list[list[str]]:
    depth = {topology.root: 0}
    if topology.root in topology.graph:
        depth = nx.single_source_shortest_path_length(topology.graph, topology.root)
    for node in topology.graph.nodes:  # nodes unreachable from the entry point go last
        depth.setdefault(node, max(depth.values(), default=0) + 1)
    layers: dict[int, list[str]] = {}
    for node, d in depth.items():
        layers.setdefault(d, []).append(node)
    return [sorted(layers[d]) for d in sorted(layers)]


def render_svg(topology: Topology, affected_nodes: set[str] | None = None) -> str:
    """Return an <svg> element; nodes and edges on the failure path get the `hot` class."""
    hot_nodes, hot_edges = failure_path(topology, affected_nodes or set())
    layers = _layers(topology)
    rows = max((len(layer) for layer in layers), default=1)
    height = PAD * 2 + rows * NODE_H + (rows - 1) * ROW_GAP
    width = PAD * 2 + len(layers) * NODE_W + (len(layers) - 1) * COL_GAP
    pos: dict[str, tuple[float, float]] = {}
    for col, layer in enumerate(layers):
        block = len(layer) * NODE_H + (len(layer) - 1) * ROW_GAP
        top = (height - block) / 2
        for row, node in enumerate(layer):
            pos[node] = (PAD + col * (NODE_W + COL_GAP), top + row * (NODE_H + ROW_GAP))

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="DemoPay service dependency graph" class="graph">',
        "<title>DemoPay service dependency graph</title>",
        '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
        'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
        'class="arrowhead"/></marker></defs>',
    ]
    for a, b, data in topology.graph.edges(data=True):
        if a not in pos or b not in pos:
            continue
        x1, y1 = pos[a][0] + NODE_W, pos[a][1] + NODE_H / 2
        x2, y2 = pos[b][0], pos[b][1] + NODE_H / 2
        hot = " hot" if (a, b) in hot_edges else ""
        parts.append(
            f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2 - 2:.0f}" y2="{y2:.0f}" '
            f'class="edge{hot}" marker-end="url(#arrow)"/>'
        )
        proxies = sorted(data.get("proxies", ()))
        if proxies:
            parts.append(
                f'<text x="{(x1 + x2) / 2:.0f}" y="{(y1 + y2) / 2 - 6:.0f}" class="edge-label" '
                f'text-anchor="middle">via {escape(", ".join(proxies))}</text>'
            )
    for node, (x, y) in pos.items():
        hot = " hot" if node in hot_nodes else ""
        members = next((m for g, m in topology.redundancy_groups.items() if g == node), [])
        sub = " · ".join(members) if members else (
            "bounded concurrency" if node in topology.bounded_concurrency else ""
        )  # fmt: skip
        parts.append(
            f'<rect x="{x:.0f}" y="{y:.0f}" width="{NODE_W}" height="{NODE_H}" rx="8" '
            f'class="node{hot}"/>'
            f'<text x="{x + NODE_W / 2:.0f}" y="{y + (24 if sub else 32):.0f}" class="node-name" '
            f'text-anchor="middle">{escape(node)}</text>'
        )
        if sub:
            parts.append(
                f'<text x="{x + NODE_W / 2:.0f}" y="{y + 42:.0f}" class="node-sub" '
                f'text-anchor="middle">{escape(sub)}</text>'
            )
    parts.append("</svg>")
    return "\n".join(parts)
