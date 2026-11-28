import pytest

from stormfinder.config import load_config
from stormfinder.faults.base import FaultAtom
from stormfinder.faults.docker_stop import DockerStop
from stormfinder.faults.toxiproxy import ToxiproxyFault
from stormfinder.safety import TargetNotAllowedError, assert_target_allowed

CFG = load_config()


def labelled(_: str) -> bool:
    return True


def unlabelled(_: str) -> bool:
    return False


@pytest.mark.parametrize("name", ["gateway", "auth", "payments", "toxiproxy", "jaeger", "evil-box"])
def test_targets_outside_the_allow_list_are_refused(name):
    with pytest.raises(TargetNotAllowedError):
        assert_target_allowed(name, CFG, labelled)


@pytest.mark.parametrize("name", ["fx-1", "fx-2", "ledger", "fx1", "fx2", "journey"])
def test_allowed_targets_pass_when_labelled(name):
    assert_target_allowed(name, CFG, labelled)


def test_allowed_name_without_the_docker_label_is_refused():
    with pytest.raises(TargetNotAllowedError, match="label"):
        assert_target_allowed("fx-1", CFG, unlabelled)


def test_proxy_is_judged_by_the_container_it_fronts():
    seen = []

    def check(container: str) -> bool:
        seen.append(container)
        return True

    assert_target_allowed("fx1", CFG, check)
    assert seen == ["fx-1"]


def test_journey_needs_no_container_label():
    assert_target_allowed("journey", CFG, unlabelled)


def test_injectors_refuse_before_touching_anything():
    # Targets are checked first, so no docker/toxiproxy call is made for a disallowed target.
    with pytest.raises(TargetNotAllowedError):
        DockerStop(CFG, labelled).apply(FaultAtom("stop_replica", "gateway", "on"))
    with pytest.raises(TargetNotAllowedError):
        ToxiproxyFault(CFG, labelled).apply(FaultAtom("latency", "auth", 100))
    with pytest.raises(TargetNotAllowedError):
        DockerStop(CFG, unlabelled).apply(FaultAtom("stop_replica", "fx-1", "on"))
