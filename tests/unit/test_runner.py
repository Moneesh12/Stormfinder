"""Runner protocol tests with fakes: no Docker. Focus on cleanup, early stop and INVALID."""

import pytest

from stormfinder.config import load_config
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.load import LoadRunError
from stormfinder.models import FAIL, INVALID, PASS, RunMetrics
from stormfinder.runner import CleanupError, Runner
from stormfinder.slo import compute_slo

CFG = load_config()


def metrics(p95: float, err: float = 0.0) -> RunMetrics:
    s = compute_slo(p95, err)
    return RunMetrics(p95, err, 400, round(s.margin, 3), s.breach)


class Events:
    def __init__(self):
        self.log: list[str] = []


class FakeInjector:
    def __init__(self, ev: Events, fail_apply: bool = False, fail_revert: bool = False):
        self.ev, self.fail_apply, self.fail_revert = ev, fail_apply, fail_revert

    def apply(self, atom):
        self.ev.log.append(f"apply {atom.label()}")
        if self.fail_apply:
            raise RuntimeError("boom")

    def revert(self, atom):
        self.ev.log.append(f"revert {atom.label()}")
        if self.fail_revert:
            raise RuntimeError("revert boom")


def make_runner(tmp_path, ev, load_script, injector=None, reset_fn=None):
    """load_script: list of RunMetrics / Exception returned in order by the fake k6."""
    calls = iter(load_script)

    def load_fn(rate, warmup, duration):
        ev.log.append(f"k6 rate={rate} warmup={warmup} dur={duration}")
        item = next(calls)
        if isinstance(item, BaseException):
            raise item
        return item

    inj = injector or FakeInjector(ev)
    return Runner(
        CFG,
        reset_fn=reset_fn or (lambda: ev.log.append("reset")),
        injectors={"latency": inj, "stop_replica": inj, "pool_limit": inj, "conn_fault": inj},
        load_fn=load_fn,
        results_dir=tmp_path,
    )


FS = FaultSet.of([FaultAtom("stop_replica", "fx-2", "on"), FaultAtom("latency", "fx1", 200)])
GOOD, BAD = metrics(100), metrics(500)


def test_protocol_order_and_early_stop(tmp_path):
    ev = Events()
    # repeat = steady + measured; two agreeing FAIL repeats -> third repeat skipped
    runner = make_runner(tmp_path, ev, [GOOD, BAD, GOOD, BAD])
    result = runner.run(FS)
    assert result.verdict == FAIL
    assert len(result.runs) == 2
    first = ev.log[: ev.log.index("revert latency(fx1,200)") + 3]
    assert first[0] == "reset"
    assert first[1].startswith("k6 rate=20 warmup=0 dur=10")  # steady state at 1.0x
    assert first[2] == "apply stop_replica(fx-2,on)"  # stop_replica before toxics
    assert first[3] == "apply latency(fx1,200)"
    assert first[4].startswith("k6 rate=20 warmup=5 dur=20")  # measured run
    assert first[5] == "revert latency(fx1,200)"  # reverse order
    assert first[6] == "revert stop_replica(fx-2,on)"
    assert first[7] == "reset"


def test_third_run_decides_a_split(tmp_path):
    ev = Events()
    runner = make_runner(tmp_path, ev, [GOOD, BAD, GOOD, GOOD, GOOD, GOOD])
    result = runner.run(FS)
    assert len(result.runs) == 3
    assert result.verdict == PASS  # 1 breach out of 3


def test_load_atom_sets_the_arrival_rate(tmp_path):
    ev = Events()
    runner = make_runner(tmp_path, ev, [GOOD, GOOD, GOOD, GOOD])
    runner.run(FaultSet.of([FaultAtom("load", "journey", 2.0)]))
    assert any(line.startswith("k6 rate=40 warmup=5") for line in ev.log)


def test_invalid_when_steady_state_breaches(tmp_path):
    ev = Events()
    runner = make_runner(tmp_path, ev, [BAD])
    result = runner.run(FS)
    assert result.verdict == INVALID
    assert "steady state" in result.invalid_reason
    assert not any(line.startswith("apply") for line in ev.log)  # nothing injected
    assert ev.log[-1] == "reset"


def test_invalid_when_k6_gives_no_data(tmp_path):
    ev = Events()
    runner = make_runner(tmp_path, ev, [GOOD, LoadRunError("no summary")])
    result = runner.run(FS)
    assert result.verdict == INVALID
    assert ev.log[-1] == "reset"
    assert "revert stop_replica(fx-2,on)" in ev.log


def test_revert_and_reset_happen_when_apply_fails(tmp_path):
    ev = Events()
    runner = make_runner(tmp_path, ev, [GOOD], injector=FakeInjector(ev, fail_apply=True))
    with pytest.raises(RuntimeError, match="boom"):
        runner.run(FS)
    assert ev.log[-1] == "reset"  # reset still ran in the finally block
    assert "revert stop_replica(fx-2,on)" in ev.log  # even the half-applied atom is reverted


def test_reset_runs_on_ctrl_c(tmp_path):
    ev = Events()
    runner = make_runner(tmp_path, ev, [GOOD, KeyboardInterrupt()])
    with pytest.raises(KeyboardInterrupt):
        runner.run(FS)
    assert "revert latency(fx1,200)" in ev.log
    assert "revert stop_replica(fx-2,on)" in ev.log
    assert ev.log[-1] == "reset"


def test_failed_revert_is_recovered_by_a_successful_reset(tmp_path, caplog):
    ev = Events()
    runner = make_runner(
        tmp_path, ev, [GOOD, BAD, GOOD, BAD], injector=FakeInjector(ev, fail_revert=True)
    )
    result = runner.run(FS)
    assert result.verdict == FAIL
    assert ev.log[-1] == "reset"  # reset still ran after the failed revert
    assert "recovered by reset" in caplog.text  # logged, not silent


def test_cleanup_failure_is_not_silent(tmp_path):
    ev = Events()

    def broken_reset():
        ev.log.append("reset")
        if sum(line == "reset" for line in ev.log) > 1:
            raise RuntimeError("replica not healthy")

    runner = make_runner(
        tmp_path, ev, [GOOD, BAD], injector=FakeInjector(ev, fail_revert=True),
        reset_fn=broken_reset,
    )  # fmt: skip
    with pytest.raises(CleanupError, match="reset: replica not healthy"):
        runner.run(FS)
    assert ev.log[-1] == "reset"  # reset still attempted after a failed revert


def test_result_is_saved_in_section_9_format(tmp_path):
    ev = Events()
    runner = make_runner(tmp_path, ev, [GOOD, BAD, GOOD, BAD])
    result = runner.run(FS, strategy="graph", reasons=["redundancy cut on fx"])
    saved = list(tmp_path.glob("exp-*.json"))
    assert len(saved) == 1
    text = saved[0].read_text(encoding="utf-8")
    for key in ("strategy", "faults", "runs", "verdict", "confirmed", "reasons", "config_hash"):
        assert f'"{key}"' in text
    assert result.id.startswith("exp-") and result.id.endswith("-0001")
    assert result.faults[0]["kind"] == "stop_replica"


def test_confirm_needs_two_of_three(tmp_path):
    ev = Events()
    ok, runs = make_runner(tmp_path, ev, [GOOD, BAD, GOOD, BAD, GOOD, GOOD]).confirm(FS)
    assert ok and len(runs) == 3
    ok, _ = make_runner(tmp_path, ev, [GOOD, BAD, GOOD, GOOD, GOOD, GOOD]).confirm(FS)
    assert not ok
