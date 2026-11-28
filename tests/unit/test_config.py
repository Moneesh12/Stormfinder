from pathlib import Path

import pytest
import yaml

from stormfinder.config import ConfigError, load_config, parse_config

ROOT = Path(__file__).resolve().parents[2]
RAW = (ROOT / "stormfinder.yaml").read_bytes()


def data() -> dict:
    return yaml.safe_load(RAW)


def parse(d: dict):
    return parse_config(d, Path("x.yaml"), RAW)


def test_real_config_loads():
    cfg = load_config()
    assert cfg.base_rps == 20
    assert cfg.repeats == 3
    assert cfg.config_hash.startswith("sha256:")
    assert "fx-1" in cfg.allowed_targets


def test_unquoted_on_level_is_read_as_the_string_on():
    d = data()
    d["catalogue"]["stop_replica"]["levels"] = [True]  # what YAML gives for a bare `on`
    assert parse(d).catalogue["stop_replica"]["levels"] == ["on"]
    assert load_config().catalogue["stop_replica"]["levels"] == ["on"]


def test_missing_key_is_rejected():
    d = data()
    del d["base_rps"]
    with pytest.raises(ConfigError, match="base_rps"):
        parse(d)


def test_target_outside_allow_list_is_rejected():
    d = data()
    d["catalogue"]["latency"]["targets"].append("auth")
    with pytest.raises(ConfigError, match="allowed_targets"):
        parse(d)


def test_unknown_fault_kind_is_rejected():
    d = data()
    d["catalogue"]["wipe_disk"] = {"targets": ["fx-1"], "levels": ["on"]}
    with pytest.raises(ConfigError, match="unknown fault kind"):
        parse(d)


def test_non_positive_level_is_rejected():
    d = data()
    d["catalogue"]["latency"]["levels"] = [0]
    with pytest.raises(ConfigError, match="positive"):
        parse(d)


def test_proxy_must_front_a_known_container():
    d = data()
    d["proxies"]["fx1"] = "mystery"
    with pytest.raises(ConfigError, match="unknown container"):
        parse(d)


def test_slo_cannot_be_tuned():
    d = data()
    d["slo"]["p95_ms"] = 500
    with pytest.raises(ConfigError, match="fixed"):
        parse(d)
