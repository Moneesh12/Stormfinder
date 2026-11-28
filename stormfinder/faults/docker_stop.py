"""stop_replica: stop a local DemoPay container and take its Toxiproxy proxy offline.

Stopping the container alone is not enough: Toxiproxy keeps accepting client connections and then
hangs for about 3 s on a failed DNS lookup of the dead upstream, so clients see a hang instead of
the instant "connection refused" a stopped replica would give. Disabling the proxy makes the stop
behave like a real one (immediate connection error, so the client can fail over).
"""

from __future__ import annotations

from collections.abc import Callable

from stormfinder import environment
from stormfinder.config import Config, load_config
from stormfinder.faults.base import FaultAtom
from stormfinder.safety import assert_target_allowed, container_has_target_label


class DockerStop:
    def __init__(
        self,
        config: Config | None = None,
        label_check: Callable[[str], bool] = container_has_target_label,
    ) -> None:
        self.config = config or load_config()
        self.label_check = label_check

    def _proxies_for(self, container: str) -> list[str]:
        return [p for p, c in self.config.proxies.items() if c == container]

    def _check(self, atom: FaultAtom) -> list[str]:
        assert_target_allowed(atom.target, self.config, self.label_check)
        proxies = self._proxies_for(atom.target)
        for proxy in proxies:
            assert_target_allowed(proxy, self.config, self.label_check)
        return proxies

    def apply(self, atom: FaultAtom) -> None:
        proxies = self._check(atom)
        environment.compose("stop", atom.target, capture=True)
        for proxy in proxies:
            environment.toxiproxy_set_enabled(proxy, False)

    def revert(self, atom: FaultAtom) -> None:
        proxies = self._check(atom)
        environment.compose("start", atom.target, capture=True)
        environment.wait_healthy([atom.target])
        for proxy in proxies:
            environment.toxiproxy_set_enabled(proxy, True)
