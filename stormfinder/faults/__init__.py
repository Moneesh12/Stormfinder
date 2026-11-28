"""Fault injectors. `default_injectors()` maps each injectable kind to its implementation."""

from __future__ import annotations

from stormfinder.config import Config, load_config
from stormfinder.faults.base import FaultAtom, FaultInjector, FaultSet
from stormfinder.faults.docker_stop import DockerStop
from stormfinder.faults.pool_limit import PoolLimit
from stormfinder.faults.toxiproxy import ToxiproxyFault

__all__ = ["FaultAtom", "FaultInjector", "FaultSet", "default_injectors"]


def default_injectors(config: Config | None = None) -> dict[str, FaultInjector]:
    cfg = config or load_config()
    toxic = ToxiproxyFault(cfg)
    return {
        "stop_replica": DockerStop(cfg),
        "pool_limit": PoolLimit(cfg),
        "latency": toxic,
        "conn_fault": toxic,
    }
