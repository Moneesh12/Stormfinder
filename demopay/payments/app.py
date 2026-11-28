"""payments: orchestrates a payment. FX quote (with failover), then a ledger write.

fx-1, fx-2 and the ledger are reached ONLY through Toxiproxy proxies, using a fresh HTTP connection
for every request so Toxiproxy's per-connection toxicity acts as a share of requests.

Planted weak spots (CLAUDE.md Section 5), each behind an env flag ("on" = flaw present):
- WS1_FAILOVER_CAPACITY: client-side pool per fx replica sized for healthy load only (4); the fix
  sizes it for single-replica operation (10).
- WS2_RETRY_STORM: a slow fx call (250 ms timeout, which includes the wait for a pool slot) is
  retried immediately, up to 3 times, with no backoff, jitter or budget; the fix adds exponential
  backoff with jitter and a retry budget of 10% of requests.
"""

from __future__ import annotations

import asyncio
import itertools
import os
import random

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from demopay.common.banner import status_payload
from demopay.common.config import env_flag, env_float, env_int
from demopay.common.logging_setup import configure_logging
from demopay.common.telemetry import setup_telemetry

SERVICE = "payments"
log = configure_logging(SERVICE)

FX_URLS = os.environ.get("FX_URLS", "http://toxiproxy:8101,http://toxiproxy:8102").split(",")
LEDGER_URL = os.environ.get("LEDGER_URL", "http://toxiproxy:8103")
FX_TIMEOUT_S = env_float("FX_TIMEOUT_S", 0.25)
FX_MAX_RETRIES = env_int("FX_MAX_RETRIES", 3)
LEDGER_TIMEOUT_S = env_float("LEDGER_TIMEOUT_S", 2.0)
LEDGER_MAX_RETRIES = env_int("LEDGER_MAX_RETRIES", 2)

WS1 = env_flag("WS1_FAILOVER_CAPACITY")
WS2 = env_flag("WS2_RETRY_STORM")
FX_POOL_PER_REPLICA = env_int("FX_POOL_PER_REPLICA", 4)
FX_POOL_FIXED = env_int("FX_POOL_FIXED", 10)  # N+1 sizing used when WS1 is fixed
POOL_SIZE = FX_POOL_PER_REPLICA if WS1 else FX_POOL_FIXED

log.info(
    "payments started ws1=%s ws2=%s pool_per_replica=%d fx_timeout=%.3fs",
    WS1, WS2, POOL_SIZE, FX_TIMEOUT_S,
)  # fmt: skip

_counter = itertools.count()
_pools = [asyncio.Semaphore(POOL_SIZE) for _ in FX_URLS]


class RetryBudget:
    """Fix for WS2: retries may use at most ~10% of request volume."""

    def __init__(self, ratio: float = 0.1, cap: float = 10.0) -> None:
        self.ratio, self.cap, self.tokens = ratio, cap, cap

    def on_request(self) -> None:
        self.tokens = min(self.cap, self.tokens + self.ratio)

    def try_spend(self) -> bool:
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


_budget = RetryBudget()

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


async def _fx_attempt(idx: int, pair: str) -> dict:
    """One fx call: wait for a pool slot, then call. The timeout covers both."""
    async with asyncio.timeout(FX_TIMEOUT_S):
        async with _pools[idx]:
            async with httpx.AsyncClient(timeout=FX_TIMEOUT_S) as client:  # fresh connection
                resp = await client.get(f"{FX_URLS[idx]}/quote", params={"pair": pair})
                resp.raise_for_status()
                return resp.json()


async def get_quote(pair: str) -> dict:
    """Connection errors fail over to the other replica; slow calls are retried on the same one."""
    _budget.on_request()
    idx = next(_counter) % len(FX_URLS)
    max_attempts = 1 + FX_MAX_RETRIES
    slow_retries = 0
    for attempt in range(max_attempts):
        try:
            return await _fx_attempt(idx, pair)
        except (TimeoutError, httpx.TimeoutException):
            if attempt == max_attempts - 1:
                break
            if not WS2:  # fix: budgeted retries with exponential backoff and jitter
                if not _budget.try_spend():
                    break
                base = 0.05 * (2**slow_retries)
                await asyncio.sleep(base + random.uniform(0, base))
            slow_retries += 1  # WS2 flaw: retry immediately, no backoff, no budget
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            log.warning("fx replica %d failed: %s", idx, type(exc).__name__)
            idx = (idx + 1) % len(FX_URLS)  # failover to the other replica
    raise HTTPException(status_code=502, detail="fx unavailable")


async def write_ledger(payload: dict) -> dict:
    """Write, retrying on a transport error (safe: ledger writes are idempotent)."""
    last: Exception | None = None
    for _ in range(1 + LEDGER_MAX_RETRIES):
        try:
            async with httpx.AsyncClient(timeout=LEDGER_TIMEOUT_S) as client:  # fresh connection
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
