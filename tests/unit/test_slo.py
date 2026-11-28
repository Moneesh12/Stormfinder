import json

import pytest

from stormfinder.slo import InvalidSummaryError, compute_slo, load_summary


def test_healthy_run_passes_with_positive_margin():
    res = compute_slo(p95_ms=60, error_rate=0.0)
    assert not res.breach
    assert res.margin == pytest.approx(0.8)


def test_latency_breach_is_negative_margin():
    res = compute_slo(p95_ms=412.3, error_rate=0.0)
    assert res.breach
    assert res.margin < 0


def test_error_rate_breach():
    res = compute_slo(p95_ms=50, error_rate=0.02)
    assert res.breach
    assert res.margin == pytest.approx(-1.0)


def test_margin_is_the_smaller_of_the_two():
    res = compute_slo(p95_ms=150, error_rate=0.008)
    assert res.margin == pytest.approx(min(0.5, 0.2))


def test_boundary_is_a_breach_because_slo_is_strict():
    assert compute_slo(300, 0.0).breach
    assert compute_slo(50, 0.01).breach
    assert not compute_slo(299.9, 0.0099).breach


def test_load_summary_reads_file(tmp_path):
    f = tmp_path / "last.json"
    f.write_text(json.dumps({"p95_ms": 80.0, "error_rate": 0.0, "requests": 400}))
    assert not load_summary(f).breach


def test_load_summary_rejects_missing_data(tmp_path):
    f = tmp_path / "last.json"
    f.write_text(json.dumps({"p95_ms": None, "error_rate": None, "requests": 0}))
    with pytest.raises(InvalidSummaryError):
        load_summary(f)
