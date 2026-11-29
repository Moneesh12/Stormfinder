from stormfinder.evaluation import classify


def f(kind, target, level):
    return {"kind": kind, "target": target, "level": level}


def test_documented_pairs_are_classified():
    assert classify([f("stop_replica", "fx-2", "on"), f("latency", "fx1", 125)]) == ("WS1", True)
    assert classify([f("latency", "fx2", 50), f("load", "journey", 2.0)]) == ("WS2", True)
    assert classify([f("conn_fault", "ledger", 10), f("pool_limit", "ledger", "half")]) == (
        "WS3",
        True,
    )


def test_flaky_pattern_is_reported_but_not_reliable():
    assert classify([f("conn_fault", "ledger", 10), f("load", "journey", 2.0)]) == ("WS3", False)


def test_non_matches():
    assert classify([f("stop_replica", "fx-2", "on"), f("latency", "fx2", 125)]) == (None, False)
    assert classify([f("stop_replica", "fx-2", "on"), f("latency", "fx1", 50)]) == (None, False)
    assert classify([f("latency", "fx1", 125)]) == (None, False)


def test_shape_only_ignores_levels_but_not_kinds_or_targets():
    low = [f("stop_replica", "fx-2", "on"), f("latency", "fx1", 50)]
    assert classify(low, shape_only=True) == ("WS1", True)
    assert classify([f("stop_replica", "fx-2", "on"), f("load", "journey", 2.0)],
                    shape_only=True) == (None, False)  # fmt: skip
    assert classify([f("latency", "fx2", 100), f("load", "journey", 1.5)],
                    shape_only=True) == ("WS2", True)  # fmt: skip


def _record(sid, strategy, seed, first, budget=30, finished="t", config="h"):
    from stormfinder.search import SearchRecord, SearchStep

    rec = SearchRecord(sid, strategy, seed, budget, config, "s", finished)
    pair = [f("stop_replica", "fx-2", "on"), f("latency", "fx1", 100)]
    other = [f("latency", "fx1", 100), f("conn_fault", "fx2", 10)]
    for i in range(1, 4):
        hit = first is not None and i >= first
        rec.steps.append(SearchStep(i, f"e{i}", pair if i == first else other, 0.0, [],
                                    "FAIL" if hit else "PASS", hit, False))  # fmt: skip
    return rec


def test_summarise_counts_weak_spots_unplanned_and_first_hit():
    from stormfinder.evaluation import summarise

    s = summarise(_record("s", "graph", None, 2))
    assert (s.first_finding, s.experiments) == (2, 3)
    assert s.reliable == {"WS1": 2}
    assert s.unplanned == 1  # step 3 is the confirmed non-weak-spot pair
    assert summarise(_record("s", "random", 1, None)).first_finding is None


def test_median_counts_a_search_that_found_nothing_as_infinite():
    from stormfinder.evaluation import median_first_finding, summarise

    rows = [summarise(_record(f"s{i}", "random", i, first)) for i, first in enumerate([3, 1, None])]
    assert median_first_finding(rows) == 3
    assert median_first_finding(rows[:1] + rows[2:]) == float("inf")
    assert median_first_finding([]) is None


def test_collect_searches_keeps_latest_graph_and_latest_per_seed(tmp_path):
    from stormfinder.evaluation import collect_searches
    from stormfinder.search import save_search

    for sid, strat, seed, kw in [
        ("search-1-graph", "graph", 42, {}),
        ("search-2-graph", "graph", 42, {}),  # newer graph search wins
        ("search-3-random", "random", 2, {}),
        ("search-4-random", "random", 1, {}),
        ("search-5-random", "random", 1, {}),  # newer, same seed
        ("search-6-random", "random", 3, {"finished": ""}),  # unfinished: ignored
        ("search-7-random", "random", 4, {"config": "other"}),  # other config: ignored
        ("search-8-random", "random", 5, {"budget": 10}),  # other budget: ignored
    ]:
        save_search(_record(sid, strat, seed, 1, **kw), tmp_path)
    got = [r.id for r in collect_searches(tmp_path, "h", 30)]
    assert got == ["search-2-graph", "search-5-random", "search-3-random"]


def test_unique_shapes_keeps_the_highest_levels():
    from types import SimpleNamespace

    from stormfinder.cli import unique_shapes
    from stormfinder.config import load_config

    cat = load_config().catalogue
    srcs = [SimpleNamespace(id=i, faults=fs) for i, fs in enumerate([
        [f("latency", "fx1", 100), f("load", "journey", 2.0)],
        [f("latency", "fx1", 125), f("load", "journey", 2.0)],
        [f("latency", "fx1", 125), f("load", "journey", 1.5)],
        [f("stop_replica", "fx-2", "on"), f("latency", "fx1", 50)],
    ])]  # fmt: skip
    assert [s.id for s in unique_shapes(srcs, cat)] == [1, 3]
