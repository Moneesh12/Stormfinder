"""payments: orchestrates a payment. FX quote (round-robin with failover), then a ledger write.

fx-1, fx-2 and the ledger are reached ONLY through Toxiproxy proxies, using a fresh HTTP connection
for every request so Toxiproxy's per-connection toxicity acts as a share of requests.
Weak-spot flags are read here; the flawed behaviours are added on Day 2 (flags stay off today).
"""

from __future__ import annotations

import itertools
import os

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from demopay.common.banner import status_payload
from demopay.common.config import env_flag, env_float
from demopay.common.logging_setup import configure_logging
from demopay.common.telemetry import setup_telemetry

SERVICE = "payments"
log = configure_logging(SERVICE)

FX_URLS = os.environ.get("FX_URLS", "http://toxiproxy:8101,http://toxiproxy:8102").split(",")
LEDGER_URL = os.environ.get("LEDGER_URL", "http://toxiproxy:8103")
FX_TIMEOUT = env_float("FX_TIMEOUT_S", 2.0)
LEDGER_TIMEOUT = env_float("LEDGER_TIMEOUT_S", 2.0)
FLAGS = {
    "WS1_FAILOVER_CAPACITY": env_flag("WS1_FAILOVER_CAPACITY"),
    "WS2_RETRY_STORM": env_flag("WS2_RETRY_STORM"),
    "WS3_POOL_LEAK": env_flag("WS3_POOL_LEAK"),
}
log.info("payments started, flags=%s", FLAGS)

_counter = itertools.count()

app = FastAPI(title="DemoPay payments (SIMULATION ONLY)")
setup_telemetry(app, SERVICE)


class Execute(BaseModel):
    transaction_id: str = Field(pattern=r"^TXN-SIM-[0-9a-f-]{36}$")
    from_account: str = Field(pattern=r"^ACC-TEST-[0-9A-F]{6}$")
    to_account: str = Field(pattern=r"^ACC-TEST-[0-9A-F]{6}$")
    amount_dc: float = Field(gt=0, le=10000)
    pair: str = Field(pattern=r"^DC-[A-Z]{3}$")


@app.get("/")
async def root() -> dict:
    return status_payload(SERVICE)


@app.get("/healthz")
async def healthz() -> dict:
    return status_payload(SERVICE)


async def get_quote(pair: str) -> dict:
    """Round-robin across fx replicas; on a transport error fail over to the other replica."""
    start = next(_counter) % len(FX_URLS)
    for k in range(len(FX_URLS)):
        url = FX_URLS[(start + k) % len(FX_URLS)]
        try:
            async with httpx.AsyncClient(timeout=FX_TIMEOUT) as client:  # fresh connection
                resp = await client.get(f"{url}/quote", params={"pair": pair})
                resp.raise_for_status()
                return resp.json()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            log.warning("fx call failed via %s: %s", url, type(exc).__name__)
    raise HTTPException(status_code=502, detail="fx unavailable")


async def write_ledger(payload: dict) -> dict:
    """Write once, retry once on a transport error (safe: ledger writes are idempotent)."""
    last: Exception | None = None
    for _ in range(2):
        try:
            async with httpx.AsyncClient(timeout=LEDGER_TIMEOUT) as client:  # fresh connection
                resp = await client.post(f"{LEDGER_URL}/entries", json=payload)
                resp.raise_for_status()
                return resp.json()
        except httpx.TransportError as exc:
            last = exc
            log.warning("ledger transport error: %s", type(exc).__name__)
    raise HTTPException(status_code=502, detail="ledger unavailable") from last


@app.post("/execute")
async def execute(req: Execute) -> dict:
    quote = await get_quote(req.pair)
    await write_ledger(
        {
            "transaction_id": req.transaction_id,
            "from_account": req.from_account,
            "to_account": req.to_account,
            "amount_dc": req.amount_dc,
            "rate": quote["rate"],
        }
    )
    return {
        "transaction_id": req.transaction_id,
        "status": "completed",
        "amount_dc": req.amount_dc,
        "simulation": True,
    }
