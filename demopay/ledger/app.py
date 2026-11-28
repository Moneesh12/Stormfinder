"""ledger: records transactions in memory behind a simulated DB connection pool (~15 ms/write).

Entries are idempotent on transaction_id. The pool size can be changed through the internal-only
POST /admin/pool endpoint, protected by ADMIN_TOKEN (never published on a host port).
The WS3 flag is read here but the leak behaviour is added on Day 2 (flag stays off today).
"""

from __future__ import annotations

import asyncio
import hmac
import os

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from demopay.common.banner import status_payload
from demopay.common.config import env_flag, env_int
from demopay.common.logging_setup import configure_logging
from demopay.common.telemetry import setup_telemetry

SERVICE = "ledger"
log = configure_logging(SERVICE)

DEFAULT_POOL_SIZE = env_int("LEDGER_POOL_SIZE", 4)
WS3_POOL_LEAK = env_flag("WS3_POOL_LEAK")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
WRITE_SECONDS = 0.015


class Pool:
    """Simulated DB connection pool with a resizable capacity."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.in_use = 0
        self._cond = asyncio.Condition()

    async def acquire(self) -> None:
        async with self._cond:
            await self._cond.wait_for(lambda: self.in_use < self.size)
            self.in_use += 1

    async def release(self) -> None:
        async with self._cond:
            self.in_use -= 1
            self._cond.notify_all()

    async def resize(self, size: int) -> None:
        async with self._cond:
            self.size = size
            self._cond.notify_all()


pool = Pool(DEFAULT_POOL_SIZE)
entries: dict[str, dict] = {}
log.info("ledger pool size=%d ws3_pool_leak=%s", DEFAULT_POOL_SIZE, WS3_POOL_LEAK)

app = FastAPI(title="DemoPay ledger (SIMULATION ONLY)")
setup_telemetry(app, SERVICE)


class Entry(BaseModel):
    transaction_id: str = Field(pattern=r"^TXN-SIM-[0-9a-f-]{36}$")
    from_account: str = Field(pattern=r"^ACC-TEST-[0-9A-F]{6}$")
    to_account: str = Field(pattern=r"^ACC-TEST-[0-9A-F]{6}$")
    amount_dc: float = Field(gt=0, le=10000)
    rate: float = Field(gt=0)


class PoolSize(BaseModel):
    size: int = Field(ge=1, le=100)


def _check_admin(token: str | None) -> None:
    if not ADMIN_TOKEN or not token or not hmac.compare_digest(token, ADMIN_TOKEN):
        raise HTTPException(status_code=403, detail="forbidden")


@app.get("/")
async def root() -> dict:
    return status_payload(SERVICE)


@app.get("/healthz")
async def healthz() -> dict:
    return status_payload(SERVICE)


@app.post("/entries")
async def create_entry(entry: Entry) -> dict:
    existing = entries.get(entry.transaction_id)
    if existing is not None:
        return {**existing, "duplicate": True}
    await pool.acquire()
    try:
        await asyncio.sleep(WRITE_SECONDS)
        record = {
            "transaction_id": entry.transaction_id,
            "from_account": entry.from_account,
            "to_account": entry.to_account,
            "amount_dc": entry.amount_dc,
            "status": "recorded",
            "simulation": True,
        }
        entries[entry.transaction_id] = record
    finally:
        await pool.release()
    return {**record, "duplicate": False}


@app.get("/admin/pool")
async def get_pool(x_admin_token: str | None = Header(default=None)) -> dict:
    _check_admin(x_admin_token)
    return {"size": pool.size, "default": DEFAULT_POOL_SIZE, "in_use": pool.in_use}


@app.post("/admin/pool")
async def set_pool(body: PoolSize, x_admin_token: str | None = Header(default=None)) -> dict:
    _check_admin(x_admin_token)
    await pool.resize(body.size)
    return {"size": pool.size, "default": DEFAULT_POOL_SIZE}
