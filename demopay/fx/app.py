"""fx: currency quote service. Two replicas (fx-1, fx-2) share this code (~25 ms of work)."""

from __future__ import annotations

import asyncio
import os

from fastapi import FastAPI, HTTPException

from demopay.common.banner import status_payload
from demopay.common.logging_setup import configure_logging
from demopay.common.telemetry import setup_telemetry

SERVICE = "fx"
INSTANCE = os.environ.get("INSTANCE_ID", "fx-1")
log = configure_logging(SERVICE)

# Fictional DemoCredit rates.
RATES = {"DC-EUR": 0.92, "DC-GBP": 0.79, "DC-JPY": 151.3, "DC-INR": 83.1}

app = FastAPI(title="DemoPay fx (SIMULATION ONLY)")
setup_telemetry(app, SERVICE)


@app.get("/")
async def root() -> dict:
    return {**status_payload(SERVICE), "instance": INSTANCE}


@app.get("/healthz")
async def healthz() -> dict:
    return {**status_payload(SERVICE), "instance": INSTANCE}


@app.get("/quote")
async def quote(pair: str) -> dict:
    if pair not in RATES:
        raise HTTPException(status_code=400, detail="unknown pair")
    await asyncio.sleep(0.025)
    return {"pair": pair, "rate": RATES[pair], "instance": INSTANCE, "simulation": True}
