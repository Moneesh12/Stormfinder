"""Integration tests: need the DemoPay stack running (python tasks.py up). Marked `integration`.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
"""

import json

import pytest

from stormfinder import environment
from stormfinder.config import load_config
from stormfinder.faults import default_injectors
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.runner import Runner

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def stack_up():
    try:
        health = environment.service_health()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Docker stack not available: {exc}")
    if not all(health.get(s) == "healthy" for s in environment.DEMOPAY_SERVICES):
        pytest.skip("DemoPay stack is not healthy; run `python tasks.py up`")
    environment.reset(verbose=False)
    yield
    environment.reset(verbose=False)


def test_all_services_healthy():
    health = environment.service_health()
    assert all(health[s] == "healthy" for s in environment.DEMOPAY_SERVICES)


def test_latency_toxic_applies_and_reverts():
    inj = default_injectors()["latency"]
    atom = FaultAtom("latency", "fx1", 100)
    inj.apply(atom)
    toxics = environment.toxiproxy_toxics("fx1")
    assert [t["name"] for t in toxics] == ["sf-latency"]
    inj.revert(atom)
    assert environment.toxiproxy_toxics("fx1") == []


def test_conn_fault_toxic_applies_and_reverts():
    inj = default_injectors()["conn_fault"]
    atom = FaultAtom("conn_fault", "ledger", 5)
    inj.apply(atom)
    assert environment.toxiproxy_toxics("ledger")[0]["type"] == "limit_data"
    inj.revert(atom)
    assert environment.toxiproxy_toxics("ledger") == []


def test_stop_replica_applies_and_reverts():
    inj = default_injectors()["stop_replica"]
    atom = FaultAtom("stop_replica", "fx-2", "on")
    inj.apply(atom)
    assert "fx-2" not in environment.service_health()
    inj.revert(atom)
    assert environment.service_health()["fx-2"] == "healthy"


def test_pool_limit_applies_and_reverts():
    inj = default_injectors()["pool_limit"]
    atom = FaultAtom("pool_limit", "ledger", "half")
    inj.apply(atom)
    inj.revert(atom)  # no exception: both calls reached the admin endpoint


def test_reset_leaves_clean_state():
    environment.toxiproxy_add_toxic(
        "fx1",
        {"name": "x", "type": "latency", "stream": "downstream", "attributes": {"latency": 50}},
    )
    environment.compose("stop", "fx-1", capture=True)
    environment.reset(verbose=False)
    assert all(environment.toxiproxy_toxics(p) == [] for p in environment.PROXIES)
    health = environment.service_health()
    assert health["fx-1"] == health["fx-2"] == "healthy"


def test_one_real_experiment_writes_valid_json(tmp_path):
    runner = Runner(load_config(), results_dir=tmp_path)
    result = runner.run(FaultSet.of([FaultAtom("latency", "fx1", 100)]), strategy="manual")
    saved = json.loads((tmp_path / f"{result.id}.json").read_text(encoding="utf-8"))
    assert saved["verdict"] in {"PASS", "FAIL", "INVALID"}
    assert saved["faults"][0]["kind"] == "latency"
    assert saved["config_hash"].startswith("sha256:")
    assert all(environment.toxiproxy_toxics(p) == [] for p in environment.PROXIES)
