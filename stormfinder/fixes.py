"""Switch a planted weak spot's fix flag on, locally, and always restore the defaults.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
A fix recreates one local DemoPay container with the weak spot's flag set to "off" (the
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
def fix_enabled(weak_spot: str) -> Iterator[str]:
    """Run the body with `weak_spot`'s flag set to "off"; defaults are restored on exit."""
    if weak_spot not in FIXES:
        raise FixError(f"unknown weak spot {weak_spot!r}; choose one of {', '.join(FIXES)}")
    flag, service = FIXES[weak_spot]
    _recreate(service, {flag: "off"})
    try:
        yield f"{flag}=off on {service}"
    finally:
        _recreate(service, {})  # back to the configured value (.env, default "on")
        environment.reset(verbose=False)
