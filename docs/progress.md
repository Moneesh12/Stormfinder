# Progress

SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS

CLAUDE.md is the source of truth. This file says where we are.

## Day 1 — DemoPay stack, tracing, load, SLO check (2026-11-28) — DONE

### Done
- Repo skeleton, `.gitignore`, `.gitattributes` (LF), `.env.example`, `pyproject.toml`, `docs/versions.md`.
- `demopay/common` (banner, redaction, JSON logging, OTel setup), `demopay/seed.py` (fixed seed: 50 users,
  100 `ACC-TEST-xxxxxx` accounts, synthetic tokens).
- Five services: gateway, auth, payments, fx (fx-1, fx-2), ledger (idempotent, resizable pool, admin endpoint).
  Payments reaches fx and ledger only through Toxiproxy, fresh connection per call.
- `docker-compose.yml`: private network, `stormfinder.target=demopay` labels on the six DemoPay containers,
  ports only on 127.0.0.1 (8080, 16686, 8474), memory limits, Jaeger, Toxiproxy (proxies fx1, fx2, ledger,
  no toxics), k6 as a `tools` profile service.
- `load/payment.js` (constant-arrival-rate, 5 s warm-up + 20 s measured), `stormfinder/slo.py`.
- `tasks.py`: setup, seed, up, down, reset, load, slo, test, lint (stdlib only).
- 30 unit tests pass; ruff clean.

### Evidence (this machine)
- `up` -> `load` -> `slo` three times in a row: p95 103.5 / 101.3 / 101.8 ms, error rate 0, margin ~0.66, PASS x3.
- Jaeger trace contains gateway, auth, payments, fx (fx-2) and ledger spans.
- `reset` leaves 2 fx healthy, 0 toxics, ledger pool at default.
- All services return the banner on `GET /`; only gateway, Jaeger and Toxiproxy are published, on 127.0.0.1.
- Whole stack idles at about 0.4 GB RAM.

### Deviations / decisions
- Weak-spot flags exist (`WS1/2/3`, default `off` in `.env.example`); CLAUDE.md says default on, Day 2 flips them.
  The flawed behaviours are not implemented yet.
- One shared `demopay/requirements.txt` instead of one per service.
- Dockerfiles are per service (gateway, auth, payments, fx, ledger).

### Open issues for later days
- **Jaeger v2 API:** query API is `/api/v3/*`, not `/api/services` or `/api/traces`. `/api/dependencies`
  returned an empty list on Day 1. CLAUDE.md 4.5 already allows building edges from trace parent/child spans;
  Day 3 should do that (or re-check dependencies after more traffic). CLAUDE.md wording may need an update.
- Windows PowerShell 5.1 prints the banner's em dash as garbage; the services send correct UTF-8.
- Not yet committed (`git init` done, no commits).

## Next: Day 2
Safety module, fault injectors, runner (Section 7 protocol), weak spots WS1-WS3, baseline, A/A check,
`docs/weak-spots.md`.
