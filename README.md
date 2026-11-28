# StormFinder Lite

**SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS**

DemoPay is a fictional software reliability simulation created for educational and engineering
research purposes. It does not process real payments, connect to financial institutions or represent
a real banking service.

StormFinder Lite finds *combinations* of individually harmless faults (a stopped replica, added latency,
extra load, dropped connections) that together break a service-level objective in **DemoPay**, a
fictional local payment simulation. It then shrinks each failure to its smallest cause, explains it on a
dependency graph, and exports a re-runnable recipe.

**Status: Day 1 of 4** — DemoPay services, tracing, load script and SLO checker. Fault injection, search,
minimiser and report come on later days. See `docs/progress.md`.

## Requirements
Windows/macOS/Linux with Docker Desktop (Compose v2) and Python 3.11+. Everything runs locally; the
only network access is pulling pinned Docker images and Python packages during setup.

## Quick start
```
python tasks.py setup     # creates .env (random admin token), .venv, dev deps, seed data
python tasks.py up        # build and start DemoPay, Jaeger and Toxiproxy
python tasks.py load      # k6 (in Docker): 5 s warm-up + 20 s measured at 20 req/s
python tasks.py slo       # judge the run: p95 < 300 ms and error rate < 1%
python tasks.py reset     # restore replicas, toxics and ledger pool
python tasks.py down
python tasks.py test      # unit tests
```

Local endpoints (all bound to `127.0.0.1` only): gateway `:8080`, Jaeger UI `:16686`, Toxiproxy API `:8474`.

## What DemoPay is
`k6 → gateway → auth`, `gateway → payments → [Toxiproxy] → fx-1 / fx-2`, `payments → [Toxiproxy] → ledger`.
All users, account IDs (`ACC-TEST-xxxxxx`), transaction IDs (`TXN-SIM-<uuid>`) and amounts
(DemoCredits, DC) are synthetic. No secrets are committed; configuration comes from `.env`
(git-ignored, template in `.env.example`).

## Limitations
A small lab system, not a production environment; results demonstrate the method only. This project makes
no claim of regulatory compliance, certification or production readiness.
