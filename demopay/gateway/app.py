"""gateway: entry point for the measured journey, POST /payments.

Validates the body, verifies the synthetic bearer token via auth, then calls payments.
Never logs the Authorization header or token.
"""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from demopay.common.banner import status_payload
from demopay.common.logging_setup import configure_logging
from demopay.common.telemetry import setup_telemetry

SERVICE = "gateway"
log = configure_logging(SERVICE)

AUTH_URL = os.environ.get("AUTH_URL", "http://auth:8001")
PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://payments:8002")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # gateway -> auth and gateway -> payments are not proxied, so keep-alive clients are fine.
    app.state.client = httpx.AsyncClient(timeout=5.0, limits=httpx.Limits(max_connections=200))
    yield
    await app.state.client.aclose()


app = FastAPI(title="DemoPay gateway (SIMULATION ONLY)", lifespan=lifespan)
setup_telemetry(app, SERVICE)


class PaymentRequest(BaseModel):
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


@app.post("/payments")
async def create_payment(
    body: PaymentRequest, authorization: str | None = Header(default=None)
) -> dict:
    client: httpx.AsyncClient = app.state.client
    if body.from_account == body.to_account:
        raise HTTPException(status_code=422, detail="accounts must differ")

    try:
        auth_resp = await client.post(
            f"{AUTH_URL}/verify", headers={"Authorization": authorization or ""}
        )
    except httpx.TransportError as exc:
        raise HTTPException(status_code=502, detail="auth unavailable") from exc
    if auth_resp.status_code == 401:
        raise HTTPException(status_code=401, detail="unauthorized")
    if auth_resp.status_code != 200:
        raise HTTPException(status_code=502, detail="auth error")

    txn_id = f"TXN-SIM-{uuid.uuid4()}"
    try:
        resp = await client.post(
            f"{PAYMENTS_URL}/execute", json={"transaction_id": txn_id, **body.model_dump()}
        )
    except httpx.TransportError as exc:
        raise HTTPException(status_code=502, detail="payments unavailable") from exc
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="payment failed")
    return resp.json()
