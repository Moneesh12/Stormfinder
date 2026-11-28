from pathlib import Path

from demopay.common.banner import BANNER, DISCLAIMER, status_payload

ROOT = Path(__file__).resolve().parents[2]
SERVICES = ["gateway", "auth", "payments", "fx", "ledger"]
EXPECTED_DISCLAIMER = (
    "DemoPay is a fictional software reliability simulation created for educational and "
    "engineering research purposes. It does not process real payments, connect to financial "
    "institutions or represent a real banking service."
)


def test_banner_text():
    assert BANNER == "SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS"


def test_disclaimer_is_exact():
    assert DISCLAIMER == EXPECTED_DISCLAIMER


def test_status_payload_has_banner_and_ok():
    body = status_payload("auth")
    assert body["status"] == "ok"
    assert body["banner"] == BANNER


def test_every_service_serves_banner_on_root_and_healthz():
    for svc in SERVICES:
        src = (ROOT / "demopay" / svc / "app.py").read_text(encoding="utf-8")
        assert "status_payload" in src, svc
        assert '@app.get("/")' in src, svc
        assert '@app.get("/healthz")' in src, svc


def test_readme_has_banner_and_exact_disclaimer():
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert BANNER in readme
    assert EXPECTED_DISCLAIMER in readme
