"""pool_limit: shrink the simulated ledger DB connection pool (internal admin endpoint)."""

from __future__ import annotations

from collections.abc import Callable

from stormfinder import environment
from stormfinder.config import Config, load_config
from stormfinder.faults.base import FaultAtom
from stormfinder.safety import assert_target_allowed, container_has_target_label


class PoolLimit:
    def __init__(
        self,
        config: Config | None = None,
        label_check: Callable[[str], bool] = container_has_target_label,
    ) -> None:
        self.config = config or load_config()
        self.label_check = label_check

    def apply(self, atom: FaultAtom) -> None:
        assert_target_allowed(atom.target, self.config, self.label_check)
        environment.set_ledger_pool(str(atom.level))  # "half"

    def revert(self, atom: FaultAtom) -> None:
        assert_target_allowed(atom.target, self.config, self.label_check)
        environment.set_ledger_pool("default")
