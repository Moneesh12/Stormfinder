"""Simulation banner and required disclaimer (exact wording from CLAUDE.md Section 2)."""

BANNER = "SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS"

DISCLAIMER = (
    "DemoPay is a fictional software reliability simulation created for educational and "
    "engineering research purposes. It does not process real payments, connect to financial "
    "institutions or represent a real banking service."
)


def status_payload(service: str) -> dict:
    """Body returned by GET / and GET /healthz on every service."""
    return {
        "service": service,
        "status": "ok",
        "banner": BANNER,
        "disclaimer": DISCLAIMER,
    }
