import pytest

from stormfinder.models import FAIL, PASS, RunMetrics
from stormfinder.oracle import Oracle
from stormfinder.slo import compute_slo


def run(p95: float, err: float = 0.0) -> RunMetrics:
    s = compute_slo(p95, err)
    return RunMetrics(p95, err, 400, round(s.margin, 3), s.breach)


GOOD, BAD = run(100), run(500)


def test_two_agreeing_runs_decide_early():
    o = Oracle()
    assert o.decided([GOOD, GOOD])
    assert o.decided([BAD, BAD])
    assert not o.decided([GOOD, BAD])
    assert not o.decided([GOOD])


def test_fail_needs_two_of_three_breaches():
    o = Oracle()
    assert o.evaluate([BAD, BAD]).kind == FAIL
    assert o.evaluate([BAD, GOOD, BAD]).kind == FAIL
    assert o.evaluate([GOOD, BAD, GOOD]).kind == PASS
    assert o.evaluate([GOOD, GOOD]).kind == PASS


def test_verdict_reports_median_metrics():
    v = Oracle().evaluate([run(100), run(120), run(400)])
    assert v.p95_ms == 120
    assert v.kind == PASS


def test_a_single_run_is_not_enough():
    with pytest.raises(ValueError):
        Oracle().evaluate([GOOD])
