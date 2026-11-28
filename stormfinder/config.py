"""Load and validate stormfinder.yaml."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from stormfinder.slo import ERROR_LIMIT, P95_LIMIT_MS

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "stormfinder.yaml"

KNOWN_KINDS = {"stop_replica", "latency", "conn_fault", "load", "pool_limit"}
NUMERIC_KINDS = {"latency", "conn_fault", "load"}


class ConfigError(ValueError):
    """stormfinder.yaml is missing something or contains an unsafe/invalid value."""


@dataclass(frozen=True)
class Config:
    allowed_targets: frozenset[str]
    containers: tuple[str, ...]
    proxies: dict[str, str]
    catalogue: dict[str, dict[str, list]]
    base_rps: int
    steady_state_s: int
    steady_state_warmup_s: int
    warmup_s: int
    duration_s: int
    repeats: int
    budget: int
    redundancy_groups: dict[str, list[str]]
    bounded_concurrency: tuple[str, ...]
    path: Path
    config_hash: str


def _require(data: dict, key: str) -> Any:
    if key not in data:
        raise ConfigError(f"missing required key: {key}")
    return data[key]


def _positive_int(data: dict, key: str, minimum: int = 1) -> int:
    value = _require(data, key)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ConfigError(f"{key} must be an integer >= {minimum}, got {value!r}")
    return value


def parse_config(data: dict, path: Path, raw: bytes) -> Config:
    allowed = _require(data, "allowed_targets")
    if not isinstance(allowed, list) or not allowed:
        raise ConfigError("allowed_targets must be a non-empty list")
    containers = _require(data, "containers")
    proxies = _require(data, "proxies")
    for container in containers:
        if container not in allowed:
            raise ConfigError(f"container {container!r} is not in allowed_targets")
    for proxy, container in proxies.items():
        if proxy not in allowed:
            raise ConfigError(f"proxy {proxy!r} is not in allowed_targets")
        if container not in containers:
            raise ConfigError(f"proxy {proxy!r} fronts unknown container {container!r}")

    catalogue = _require(data, "catalogue")
    for spec in catalogue.values():  # YAML 1.1 reads an unquoted `on` as True
        spec["levels"] = ["on" if lvl is True else lvl for lvl in spec.get("levels", [])]
    for kind, spec in catalogue.items():
        if kind not in KNOWN_KINDS:
            raise ConfigError(f"unknown fault kind {kind!r}")
        if not spec.get("targets") or not spec.get("levels"):
            raise ConfigError(f"{kind}: targets and levels must be non-empty")
        for target in spec["targets"]:
            if target not in allowed:
                raise ConfigError(f"{kind}: target {target!r} is not in allowed_targets")
        if kind in NUMERIC_KINDS:
            for level in spec["levels"]:
                if isinstance(level, bool) or not isinstance(level, (int, float)) or level <= 0:
                    raise ConfigError(f"{kind}: level {level!r} must be a positive number")

    slo = _require(data, "slo")
    if slo.get("p95_ms") != P95_LIMIT_MS or slo.get("error_rate") != ERROR_LIMIT:
        raise ConfigError(
            f"SLO is fixed at p95 < {P95_LIMIT_MS:g} ms and error rate < {ERROR_LIMIT} "
            "(CLAUDE.md 4.6); it must not be tuned"
        )

    # Hash the meaning, not the bytes: comments or quoting changes keep cached results valid.
    semantic = {k: v for k, v in data.items()}
    semantic["catalogue"] = catalogue
    config_hash = (
        "sha256:"
        + hashlib.sha256(json.dumps(semantic, sort_keys=True, default=str).encode()).hexdigest()
    )

    return Config(
        allowed_targets=frozenset(allowed),
        containers=tuple(containers),
        proxies=dict(proxies),
        catalogue={
            k: {"targets": list(v["targets"]), "levels": list(v["levels"])}
            for k, v in catalogue.items()
        },
        base_rps=_positive_int(data, "base_rps"),
        steady_state_s=_positive_int(data, "steady_state_s"),
        steady_state_warmup_s=_positive_int(data, "steady_state_warmup_s", minimum=0),
        warmup_s=_positive_int(data, "warmup_s", minimum=0),
        duration_s=_positive_int(data, "duration_s"),
        repeats=_positive_int(data, "repeats", minimum=2),
        budget=_positive_int(data, "budget"),
        redundancy_groups={k: list(v) for k, v in _require(data, "redundancy_groups").items()},
        bounded_concurrency=tuple(_require(data, "bounded_concurrency")),
        path=path,
        config_hash=config_hash,
    )


def load_config(path: Path | None = None) -> Config:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    raw = path.read_bytes()
    data = yaml.safe_load(raw)
    if not isinstance(data, dict):
        raise ConfigError(f"{path} is not a YAML mapping")
    return parse_config(data, path, raw)
