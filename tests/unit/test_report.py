import re

from demopay.common.banner import BANNER, DISCLAIMER
from stormfinder.evaluation import SearchSummary
from stormfinder.report.graph_svg import failure_path, render_svg
from stormfinder.report.html import LIMITATIONS, FindingView, ReportData, render_report

from .test_planner import hand_made_topology

LOW = [
    {"kind": "stop_replica", "target": "fx-2", "level": "on"},
    {"kind": "latency", "target": "fx1", "level": 50},
]
BASE_ROW = {"label": "latency(fx1,50)", "p95_ms": 120.0, "error_rate": 0.0, "margin": 0.6,
            "verdict": "PASS"}  # fmt: skip


def finding() -> FindingView:
    return FindingView(
        minimal=LOW,
        lowest_levels=LOW,
        confirmed=True,
        probes=4,
        weak_spot="WS1",
        reliable=True,
        reasons=["redundancy cut on fx"],
        runs=[{"p95_ms": 1038.8, "error_rate": 0.99, "margin": -2.5, "breach": True}],
        recipe="../recipes/ws1-failover-capacity.yaml",
    )


def searches() -> list[SearchSummary]:
    return [
        SearchSummary("g", "graph", 42, 30, 2, 15, 2, {"WS1": 2}),
        SearchSummary("r1", "random", 1, 30, 9, 4, 0, {"WS2": 9}),
        SearchSummary("r2", "random", 2, 30, 4, 4, 0, {"WS1": 4}),
        SearchSummary("r3", "random", 3, 30, None, 0, 0),
    ]


def sample(findings=None, comparison=None, baseline=None) -> ReportData:
    return ReportData(
        search_id="search-test-001-graph",
        topology=hand_made_topology(),
        findings=[finding()] if findings is None else findings,
        baseline=[BASE_ROW] if baseline is None else baseline,
        comparison=searches() if comparison is None else comparison,
        budget=30,
        generated_at="2026-11-28T20:00:00+05:30",
        git_commit="abc1234",
    )


def test_report_has_banner_and_exact_disclaimer():
    html = render_report(sample())
    assert BANNER in html
    assert DISCLAIMER in html


def test_report_is_fully_offline():
    html = render_report(sample())
    assert "<script" not in html.lower()
    assert not re.search(r"""(src|href)=["'](https?:)?//""", html)
    assert "@import" not in html and "url(http" not in html
    refs = re.findall(r"""(?:src|href)=["']([^"']+)""", html)
    assert refs and all(r.startswith("../recipes/") for r in refs)  # only local recipe links


def test_report_has_every_required_section():
    html = render_report(sample())
    for heading in ("Dependency graph", "Single-fault baseline", "Findings",
                    "Graph-guided vs random search", "Limitations"):  # fmt: skip
        assert f"<h2>{heading}</h2>" in html
    for item in LIMITATIONS:
        assert item[:40] in html


def test_failure_path_highlights_route_from_the_entry_point():
    nodes, edges = failure_path(hand_made_topology(), {"fx"})
    assert nodes == {"gateway", "payments", "fx"}
    assert edges == {("gateway", "payments"), ("payments", "fx")}
    svg = render_svg(hand_made_topology(), {"fx"})
    assert svg.count('class="edge hot"') == 2
    assert svg.count('class="node hot"') == 3
    assert svg.startswith("<svg") and svg.endswith("</svg>")


def test_report_shows_the_counterfactual_root_cause():
    f = finding()
    f.root_cause = "cured by WS1 (WS1: the fx client pool is too small)"
    f.trials = [
        {"fixes": ["WS1"], "verdict": "PASS", "p95_ms": 166.1, "error_rate": 0.0},
        {"fixes": ["WS2"], "verdict": "FAIL", "p95_ms": 595.0, "error_rate": 0.203},
    ]
    html = render_report(sample(findings=[f]))
    assert "Root cause (counterfactual fixes)" in html
    assert "cured by WS1" in html and "595.0" in html
    assert "Root cause" not in render_report(sample())  # absent until `attribute` has run


def test_report_html_escapes_untrusted_text():
    bad = FindingView(LOW, LOW, True, 1, None, False, reasons=["<b>x</b>"])
    html = render_report(sample(findings=[bad]))
    assert "<b>x</b>" not in html and "&lt;b&gt;x&lt;/b&gt;" in html


def test_comparison_states_the_median_and_who_needed_fewer_experiments():
    html = render_report(sample())
    assert "graph <strong>2</strong>" in html
    assert "random <strong>9</strong>" in html  # seeds 1-3: 9, 4, none -> median 9
    assert "needed fewer experiments than random" in html


def test_baseline_rows_accept_single_fault_results_from_any_command(tmp_path):
    from stormfinder import results
    from stormfinder.config import load_config
    from stormfinder.faults.base import FaultAtom, FaultSet
    from stormfinder.models import PASS, ExperimentResult
    from stormfinder.report import _baseline_rows

    cfg = load_config()

    def save(n, atoms, strategy, **kw):
        fs = FaultSet.of(atoms)
        r = ExperimentResult(f"exp-{n}", strategy, fs.to_list(), [], PASS, 0.5, 120.0, 0.0, False,
                             [], "", "", "x", cfg.config_hash, **kw)  # fmt: skip
        results.save(r, tmp_path)

    save(1, [FaultAtom("latency", "fx1", 50)], "minimize")  # a minimiser probe counts
    save(2, [FaultAtom("latency", "fx2", 50)], "baseline", extra={"fix": "WS1 off"})  # does not
    save(3, [FaultAtom("latency", "fx1", 100), FaultAtom("load", "journey", 2.0)], "graph")  # pair
    assert [r["label"] for r in _baseline_rows(cfg, tmp_path)] == ["latency(fx1,50)"]


def test_report_without_findings_or_baseline_still_renders():
    html = render_report(sample(findings=[], comparison=[], baseline=[]))
    assert "No confirmed findings" in html
    assert "No single-fault baseline results" in html
    assert "No finished searches" in html
