"""Static checks of docker-compose.yml against CLAUDE.md Section 2.4 / 2.5."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
DEMOPAY = ["gateway", "auth", "payments", "fx-1", "fx-2", "ledger"]
ALLOWED_PUBLISHED = {"127.0.0.1:8080:8080", "127.0.0.1:16686:16686", "127.0.0.1:8474:8474"}


def test_only_allowed_ports_are_published_on_loopback():
    published = {p for svc in SERVICES.values() for p in svc.get("ports", [])}
    assert published == ALLOWED_PUBLISHED
    assert all(p.startswith("127.0.0.1:") for p in published)


def test_no_host_network_or_privileged():
    for name, svc in SERVICES.items():
        assert svc.get("network_mode") != "host", name
        assert not svc.get("privileged"), name


def test_demopay_services_carry_target_label():
    for name in DEMOPAY:
        assert SERVICES[name]["labels"]["stormfinder.target"] == "demopay", name


def test_infrastructure_services_are_not_fault_targets():
    for name in ("toxiproxy", "jaeger", "k6"):
        assert "stormfinder.target" not in (SERVICES[name].get("labels") or {}), name


def test_images_are_pinned_not_latest():
    for name, svc in SERVICES.items():
        image = svc.get("image")
        if image:
            assert ":" in image and not image.endswith(":latest"), name


def test_ledger_admin_token_comes_from_env_not_literal():
    assert "${ADMIN_TOKEN" in SERVICES["ledger"]["environment"]["ADMIN_TOKEN"]


def test_toxiproxy_proxies_cover_fx_and_ledger():
    import json

    proxies = json.loads((ROOT / "config" / "toxiproxy.json").read_text(encoding="utf-8"))
    assert {p["name"] for p in proxies} == {"fx1", "fx2", "ledger"}
