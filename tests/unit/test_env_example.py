from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def parse_env(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            out[key] = value
    return out


def test_env_example_has_placeholders_only_and_flags_off_on_day1():
    env = parse_env(ROOT / ".env.example")
    assert env["ADMIN_TOKEN"].startswith("replace-me")
    for flag in ("WS1_FAILOVER_CAPACITY", "WS2_RETRY_STORM", "WS3_POOL_LEAK"):
        assert env[flag] == "off"


def test_env_is_git_ignored():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in lines
    assert "results/" in lines
