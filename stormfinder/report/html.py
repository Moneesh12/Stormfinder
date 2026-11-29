"""Render the static, fully offline HTML report (CLAUDE.md Section 14).

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
One self-contained file: inline CSS, inline SVG, no JavaScript, no external fonts, images or links.
Only the relative links to recipe files point outside the page.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

from demopay.common.banner import BANNER, DISCLAIMER
from stormfinder.evaluation import SearchSummary, median_first_finding
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.report.graph_svg import render_svg
from stormfinder.topology import Topology

LIMITATIONS = [
    "A small lab system, not a production environment. Results demonstrate the method, not "
    "real-world coverage.",
    "Packet loss is simulated by dropping a share of connections mid-request (Toxiproxy has no "
    "true packet-loss toxic).",
    "Three planted weak spots; real systems have unknown ones.",
    "Simple statistics: a failure needs at least 2 of up to 3 breaching runs, then 3 confirmation "
    "runs. Stronger statistics are a planned upgrade.",
    "No claim of regulatory compliance, certification or production readiness.",
]

MEDIAN_SEEDS = (1, 2, 3)  # the random seeds that count towards the median (CLAUDE.md Section 13)

CSS = """
:root{--bg:#fff;--fg:#1d2330;--muted:#5b6475;--line:#d5d9e2;--card:#f5f7fa;--bad:#b3261e;
--good:#1b6e3c;--warn:#8a5a00;--accent:#2a5bd7;--banner:#fff3cd;--banner-fg:#5c4400}
@media (prefers-color-scheme:dark){:root{--bg:#14171f;--fg:#e6e9f0;--muted:#a0a8b8;--line:#2f3544;
--card:#1c212c;--bad:#ff8a80;--good:#7ddc9c;--warn:#ffcc66;--accent:#8ab4ff;--banner:#3b3000;
--banner-fg:#ffe9a0}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,Segoe UI,sans-serif}
main{max-width:980px;margin:0 auto;padding:0 16px 48px}
.banner{background:var(--banner);color:var(--banner-fg);padding:12px 16px;border-bottom:1px solid
var(--line)}
.banner strong{display:block;letter-spacing:.04em}
.banner p{margin:4px 0 0;font-size:13px}
h1{font-size:26px;margin:24px 0 4px}h2{font-size:19px;margin:36px 0 10px;border-bottom:1px solid
var(--line);padding-bottom:4px}h3{font-size:16px;margin:0 0 6px}
.meta{color:var(--muted);font-size:13px}
table{width:100%;border-collapse:collapse;font-size:14px;display:block;overflow-x:auto}
th,td{text-align:left;padding:6px 10px;border-bottom:1px solid var(--line);white-space:nowrap}
th{color:var(--muted);font-weight:600}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.pass{color:var(--good);font-weight:600}.fail{color:var(--bad);font-weight:600}
.warn{color:var(--warn);font-weight:600}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;
margin:12px 0}
code{font:13px ui-monospace,Consolas,monospace}
.tag{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:0 8px;
font-size:12px;margin-right:6px;color:var(--muted)}
svg.graph{width:100%;max-width:760px;height:auto;display:block;margin:8px 0}
.node{fill:var(--card);stroke:var(--line);stroke-width:1.5}
.node.hot{stroke:var(--bad);stroke-width:2.5}
.node-name{fill:var(--fg);font:600 15px system-ui,sans-serif}
.node-sub{fill:var(--muted);font:11px system-ui,sans-serif}
.edge{stroke:var(--muted);stroke-width:1.5}.edge.hot{stroke:var(--bad);stroke-width:3}
.arrowhead{fill:var(--muted)}
.edge-label{fill:var(--muted);font:11px system-ui,sans-serif}
ul{padding-left:20px}
a{color:var(--accent)}
"""


@dataclass
class FindingView:
    """One minimised finding, ready to render."""

    minimal: list[dict]
    lowest_levels: list[dict]
    confirmed: bool
    probes: int
    weak_spot: str | None
    reliable: bool
    reasons: list[str] = field(default_factory=list)
    runs: list[dict] = field(default_factory=list)
    recipe: str | None = None  # relative path to the recipe file
    borderline: list[list[dict]] = field(default_factory=list)
    root_cause: str | None = None  # from `stormfinder attribute`
    trials: list[dict] = field(default_factory=list)  # fixes, verdict, p95_ms, error_rate


@dataclass
class ReportData:
    search_id: str
    topology: Topology
    findings: list[FindingView]
    baseline: list[dict]  # {"label", "p95_ms", "error_rate", "margin", "verdict"}
    comparison: list[SearchSummary]
    budget: int
    generated_at: str
    git_commit: str


def _label(faults: list[dict]) -> str:
    return FaultSet.of(FaultAtom.from_dict(f) for f in faults).label()


def _num(value, spec: str) -> str:
    return "-" if value is None else format(value, spec)


def _verdict(v: str) -> str:
    cls = {"PASS": "pass", "FAIL": "fail"}.get(v, "warn")
    return f'<span class="{cls}">{escape(v)}</span>'


def _banner() -> str:
    return (
        f'<div class="banner" role="note"><strong>{escape(BANNER)}</strong>'
        f"<p>{escape(DISCLAIMER)}</p></div>"
    )


def _baseline_section(rows: list[dict]) -> str:
    if not rows:
        return (
            "<p>No single-fault baseline results found. "
            "Run <code>python tasks.py baseline</code>.</p>"
        )
    body = "".join(
        f"<tr><td><code>{escape(r['label'])}</code></td>"
        f"<td class='n'>{_num(r['p95_ms'], '.1f')}</td>"
        f"<td class='n'>{_num(r['error_rate'], '.4f')}</td>"
        f"<td class='n'>{_num(r['margin'], '.3f')}</td>"
        f"<td>{_verdict(r['verdict'])}</td></tr>"
        for r in rows
    )
    passing = sum(r["verdict"] == "PASS" for r in rows)
    return (
        f"<p>{passing} of {len(rows)} single faults pass the SLO on their own "
        "(p95 &lt; 300 ms and error rate &lt; 1%). Margin is the distance from a breach; "
        "negative means a breach.</p>"
        "<table><thead><tr><th>Fault</th><th class='n'>p95 (ms)</th><th class='n'>Error rate</th>"
        f"<th class='n'>Margin</th><th>Verdict</th></tr></thead><tbody>{body}</tbody></table>"
    )


def _finding_card(f: FindingView, number: int) -> str:
    tags = []
    if f.weak_spot:
        kind = "documented weak spot" if f.reliable else "documented flaky pattern"
        tags.append(f'<span class="tag">{escape(f.weak_spot)} · {kind}</span>')
    else:
        tags.append('<span class="tag">not a documented weak spot</span>')
    tags.append(
        f'<span class="tag">{"confirmed (3 runs)" if f.confirmed else "NOT confirmed"}</span>'
    )
    runs = "".join(
        f"<tr><td class='n'>{i}</td><td class='n'>{_num(r.get('p95_ms'), '.1f')}</td>"
        f"<td class='n'>{_num(r.get('error_rate'), '.4f')}</td>"
        f"<td class='n'>{_num(r.get('margin'), '.3f')}</td>"
        f"<td>{'breach' if r.get('breach') else 'ok'}</td></tr>"
        for i, r in enumerate(f.runs, 1)
    )
    reasons = "".join(f"<li>{escape(r)}</li>" for r in f.reasons) or "<li>(none recorded)</li>"
    recipe = (
        f'<p>Recipe: <a href="{escape(f.recipe)}">{escape(f.recipe)}</a></p>' if f.recipe else ""
    )
    cause_html = ""
    if f.root_cause:
        trial_rows = "".join(
            f"<tr><td>{escape(' + '.join(t['fixes']))}</td><td>{_verdict(t['verdict'])}</td>"
            f"<td class='n'>{_num(t.get('p95_ms'), '.1f')}</td>"
            f"<td class='n'>{_num(t.get('error_rate'), '.4f')}</td></tr>"
            for t in f.trials
        )
        cause_html = (
            f"<p><strong>Root cause (counterfactual fixes):</strong> {escape(f.root_cause)}</p>"
            "<table><thead><tr><th>Fix switched on</th><th>Verdict</th><th class='n'>p95 (ms)</th>"
            f"<th class='n'>Error rate</th></tr></thead><tbody>{trial_rows}</tbody></table>"
        )
    border = "".join(f"<li><code>{escape(_label(b))}</code></li>" for b in f.borderline)
    border_html = (
        f"<p class='meta'>Lower levels that failed one probe but did not confirm "
        f"(not reported as findings):</p><ul>{border}</ul>"
        if border
        else ""
    )
    return (
        f'<div class="card"><h3>Finding {number}: <code>{escape(_label(f.minimal))}</code></h3>'
        f"<p>{''.join(tags)}</p>"
        f"<p>Lowest confirmed levels: <code>{escape(_label(f.lowest_levels))}</code> "
        f"<span class='meta'>({f.probes} minimiser probes)</span></p>"
        f"{cause_html}"
        f"<p>Why it was tried early:</p><ul>{reasons}</ul>"
        "<table><thead><tr><th class='n'>Run</th><th class='n'>p95 (ms)</th>"
        "<th class='n'>Error rate</th><th class='n'>Margin</th><th>SLO</th></tr></thead>"
        f"<tbody>{runs}</tbody></table>{border_html}{recipe}</div>"
    )


def _comparison_section(data: ReportData) -> str:
    if not data.comparison:
        return "<p>No finished searches to compare.</p>"
    rows = []
    for s in data.comparison:
        spots = ", ".join(f"{ws} (#{i})" for ws, i in sorted(s.reliable.items())) or "none"
        if s.flaky:
            spots += " + flaky " + ", ".join(f"{ws} (#{i})" for ws, i in sorted(s.flaky.items()))
        seed = "-" if s.seed is None or s.strategy == "graph" else str(s.seed)
        rows.append(
            f"<tr><td>{escape(s.strategy)}</td><td class='n'>{seed}</td>"
            f"<td class='n'>{s.experiments}</td>"
            f"<td class='n'>{_num(s.first_finding, 'd')}</td><td class='n'>{s.findings}</td>"
            f"<td>{escape(spots)}</td></tr>"
        )
    graph = [s for s in data.comparison if s.strategy == "graph"]
    random_ = [s for s in data.comparison if s.strategy == "random" and s.seed in MEDIAN_SEEDS]
    summary = ""
    if graph and random_:
        g = median_first_finding(graph)
        r = median_first_finding(random_)
        verdict = "fewer" if g is not None and r is not None and g < r else "not fewer"
        summary = (
            f"<p>Median experiments to the first finding: graph <strong>{g:g}</strong>, "
            f"random <strong>{r:g}</strong> over random seeds "
            f"{', '.join(str(s.seed) for s in random_)}. Graph search needed "
            f"{verdict} experiments than random search.</p>"
        )
    return (
        f"{summary}<table><thead><tr><th>Strategy</th><th class='n'>Seed</th>"
        f"<th class='n'>Experiments</th><th class='n'>First finding</th>"
        f"<th class='n'>Findings</th><th>Documented weak spots (experiment of first hit)</th></tr>"
        f"</thead><tbody>{''.join(rows)}</tbody></table>"
        f"<p class='meta'>Budget {data.budget} experiments per search. A finding is a confirmed "
        "SLO breach by a pair of faults; weak spots are matched by fault kind and target.</p>"
    )


def render_report(data: ReportData) -> str:
    affected = {
        node
        for finding in data.findings
        for atom in finding.lowest_levels
        if (node := data.topology.node_for_target(atom["target"]))
    }
    cards = "".join(_finding_card(f, i) for i, f in enumerate(data.findings, 1)) or (
        "<p>No confirmed findings in this search.</p>"
    )
    limits = "".join(f"<li>{escape(item)}</li>" for item in LIMITATIONS)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>StormFinder report {escape(data.search_id)}</title>
<style>{CSS}</style>
</head>
<body>
{_banner()}
<main>
<h1>StormFinder Lite report</h1>
<p class="meta">Search <code>{escape(data.search_id)}</code> · generated {escape(data.generated_at)}
 · code {escape(data.git_commit)}</p>

<h2>Dependency graph</h2>
<p>Services discovered from Jaeger traces. The red path leads to the services involved in the
minimised findings below.</p>
{render_svg(data.topology, affected)}

<h2>Single-fault baseline</h2>
{_baseline_section(data.baseline)}

<h2>Findings</h2>
<p>Each finding is the smallest set of faults that still breaks the SLO, at the lowest levels that
still break it, confirmed with 3 further runs.</p>
{cards}

<h2>Graph-guided vs random search</h2>
{_comparison_section(data)}

<h2>Limitations</h2>
<ul>{limits}</ul>

<p class="meta">{escape(BANNER)}. {escape(DISCLAIMER)}</p>
</main>
</body>
</html>
"""
