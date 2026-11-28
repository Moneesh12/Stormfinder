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
