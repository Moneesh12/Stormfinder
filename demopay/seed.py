"""Synthetic seed data for DemoPay. Fixed random seed, fictional users and accounts only.

Account IDs are random test identifiers (ACC-TEST-xxxxxx), balances are DemoCredits (DC).
SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

SEED = 20261128
N_USERS = 50
N_ACCOUNTS = 100
PAIRS = ["DC-EUR", "DC-GBP", "DC-JPY", "DC-INR"]
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "seed.json"


def generate(seed: int = SEED) -> dict:
    rng = random.Random(seed)
    users = [
        {
            "user_id": f"USR-TEST-{i:04d}",
            "name": f"Test User {i:02d}",
            "token": f"tok-sim-{rng.getrandbits(96):024x}",
        }
        for i in range(N_USERS)
    ]
    ids: set[str] = set()
    while len(ids) < N_ACCOUNTS:
        ids.add(f"ACC-TEST-{rng.getrandbits(24):06X}")
    accounts = [
        {
            "account_id": acc,
            "owner": users[i % N_USERS]["user_id"],
            "balance_dc": round(rng.uniform(500, 5000), 2),
        }
        for i, acc in enumerate(sorted(ids))
    ]
    return {
        "banner": "SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS",
        "currency": "DC",
        "pairs": PAIRS,
        "users": users,
        "accounts": accounts,
    }


def write(path: Path = DEFAULT_PATH, seed: int = SEED) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(generate(seed), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


if __name__ == "__main__":
    print(f"wrote {write()}")
