"""Switch planted weak spots' fix flags on, locally, and always restore the defaults.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
A fix recreates the one local DemoPay container that reads the flag with the flag set to "off" (the
flaw removed). No network is involved beyond the local Docker daemon.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager

from stormfinder import environment

# weak spot -> (compose environment flag, the one service that reads it)
FIXES: dict[str, tuple[str, str]] = {
    "WS1": ("WS1_FAILOVER_CAPACITY", "payments"),
    "WS2": ("WS2_RETRY_STORM", "payments"),
    "WS3": ("WS3_POOL_LEAK", "ledger"),
}
FLAG_NAMES = tuple(flag for flag, _ in FIXES.values())


class FixError(RuntimeError):
    """The requested fix is unknown or the container could not be recreated."""


def _recreate(service: str, flags: dict[str, str]) -> None:
    """Recreate one service with the given flag values (everything else from .env / defaults)."""
    env = {k: v for k, v in os.environ.items() if k not in FLAG_NAMES}
    env.update(flags)
    try:
        subprocess.run(
            ["docker", "compose", "up", "-d", "--no-deps", "--force-recreate", service],
            cwd=environment.ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise FixError(f"could not recreate {service}: {exc}") from exc
    environment.wait_healthy([service])


@contextmanager
def fix_enabled(*weak_spots: str) -> Iterator[str]:
    """Run the body with every named weak spot's flag set to "off"; defaults are restored on exit.

    Several fixes at once are grouped per service, so each container is recreated only once.
    """
    if not weak_spots:
        raise FixError("name at least one weak spot to fix")
    unknown = [ws for ws in weak_spots if ws not in FIXES]
    if unknown:
        raise FixError(f"unknown weak spot {unknown[0]!r}; choose from {', '.join(FIXES)}")
    per_service: dict[str, dict[str, str]] = {}
    for ws in weak_spots:
        flag, service = FIXES[ws]
        per_service.setdefault(service, {})[flag] = "off"
    done: list[str] = []
    try:
        for service, flags in per_service.items():
            done.append(service)  # restore it even if recreating it failed half way
            _recreate(service, flags)
        yield ", ".join(f"{flag}=off on {svc}" for svc, fl in per_service.items() for flag in fl)
    finally:
        for service in done:
            _recreate(service, {})  # back to the configured value (.env, default "on")
        environment.reset(verbose=False)
