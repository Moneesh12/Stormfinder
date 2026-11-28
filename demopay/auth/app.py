"""auth: fake login check. Validates a synthetic bearer token from seed data (~5 ms)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException

from demopay.common.banner import status_payload
from demopay.common.logging_setup import configure_logging
from demopay.common.telemetry import setup_telemetry

SERVICE = "auth"
log = configure_logging(SERVICE)

SEED_PATH = Path(os.environ.get("SEED_PATH", "/data/seed.json"))
_seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
TOKENS: dict[str, str] = {u["token"]: u["user_id"] for u in _seed["users"]}
log.info("loaded %d synthetic users", len(TOKENS))

app = FastAPI(title="DemoPay auth (SIMULATION ONLY)")
setup_telemetry(app, SERVICE)


@app.get("/")
async def root() -> dict:
    return status_payload(SERVICE)


@app.get("/healthz")
async def healthz() -> dict:
    return status_payload(SERVICE)


@app.post("/verify")
async def verify(authorization: str | None = Header(default=None)) -> dict:
    await asyncio.sleep(0.005)
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    user_id = TOKENS.get(authorization[7:].strip())
    if user_id is None:
        raise HTTPException(status_code=401, detail="invalid token")
    return {"valid": True, "user_id": user_id}
