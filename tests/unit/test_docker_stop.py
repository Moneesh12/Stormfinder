from stormfinder import environment
from stormfinder.config import load_config
from stormfinder.faults.base import FaultAtom
from stormfinder.faults.docker_stop import DockerStop

CFG = load_config()
ATOM = FaultAtom("stop_replica", "fx-2", "on")


def record(monkeypatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(
        environment, "compose", lambda *a, **k: calls.append("compose " + " ".join(a))
    )
    monkeypatch.setattr(environment, "wait_healthy", lambda s, **k: calls.append(f"wait {s}"))
    monkeypatch.setattr(
        environment, "toxiproxy_set_enabled", lambda p, e: calls.append(f"proxy {p} enabled={e}")
    )
    return calls


def test_apply_stops_container_and_disables_its_proxy(monkeypatch):
    calls = record(monkeypatch)
    DockerStop(CFG, lambda _: True).apply(ATOM)
    assert calls == ["compose stop fx-2", "proxy fx2 enabled=False"]


def test_revert_starts_waits_then_enables_proxy(monkeypatch):
    calls = record(monkeypatch)
    DockerStop(CFG, lambda _: True).revert(ATOM)
    assert calls == ["compose start fx-2", "wait ['fx-2']", "proxy fx2 enabled=True"]
