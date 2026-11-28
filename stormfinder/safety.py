"""Safety checks: StormFinder may only touch DemoPay targets listed in stormfinder.yaml.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
CLAUDE.md 2.5: targets must be in `allowed_targets` AND the container must carry the Docker label
`stormfinder.target=demopay`. Anything else raises TargetNotAllowedError and stops the run.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable

from stormfinder.config import Config, load_config

LABEL = "stormfinder.target=demopay"


class TargetNotAllowedError(RuntimeError):
    """A fault was requested against something that is not an allowed DemoPay target."""


def container_has_target_label(service: str) -> bool:
    """True if a compose service of that name exists with the demopay target label."""
    try:
        out = subprocess.run(
            [
                "docker", "ps", "-a",
                "--filter", f"label={LABEL}",
                "--filter", f"label=com.docker.compose.service={service}",
                "--format", "{{.Names}}",
            ],
            capture_output=True, text=True, check=True, encoding="utf-8",
        ).stdout  # fmt: skip
    except (OSError, subprocess.CalledProcessError) as exc:
        raise TargetNotAllowedError(f"cannot verify Docker label for {service!r}: {exc}") from exc
    return bool(out.strip())


def assert_target_allowed(
    name: str,
    config: Config | None = None,
    label_check: Callable[[str], bool] = container_has_target_label,
) -> None:
    """Raise TargetNotAllowedError unless `name` is an allowed, correctly labelled target."""
    cfg = config or load_config()
    if name not in cfg.allowed_targets:
        raise TargetNotAllowedError(f"target {name!r} is not in allowed_targets")
    container = cfg.proxies.get(name, name)  # a proxy is judged by the container it fronts
    if container in cfg.containers and not label_check(container):
        raise TargetNotAllowedError(
            f"container {container!r} does not carry the label {LABEL}; refusing"
        )
