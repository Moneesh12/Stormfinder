# Pinned versions

SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS

Chosen at setup time (2026-11-28); every Docker tag and Python package is pinned exactly.

## Docker images
| Image | Tag | Used for |
| --- | --- | --- |
| `python` | `3.12-slim` | All five DemoPay services |
| `jaegertracing/jaeger` | `2.23.0` | Tracing (Jaeger v2, in-memory) |
| `ghcr.io/shopify/toxiproxy` | `2.13.0` | Fault proxies fx1, fx2, ledger |
| `grafana/k6` | `2.4.0` | Synthetic load |
| `zricethezav/gitleaks` | `v8.28.0` | Secret scan (`python tasks.py scan`, run on demand) |

`python:3.12-slim` is a rolling minor tag; pin by digest later if bit-for-bit rebuilds matter.

## DemoPay services (`demopay/requirements.txt`)
`fastapi==0.165.0`, `uvicorn==0.54.0`, `httpx==0.29.0`, `opentelemetry-sdk==1.45.2`,
`opentelemetry-exporter-otlp-proto-http==1.45.2`, `opentelemetry-instrumentation-fastapi==0.66b2`,
`opentelemetry-instrumentation-httpx==0.66b2`.

## Host dev tools (`requirements-dev.txt`, in `.venv`)
`pytest==9.2.0`, `ruff==0.17.6`, `pyyaml==6.0.4`, `networkx==3.7`. Host Python 3.14.3 (3.11+ required).

## Notes
- Jaeger v2 serves its query API under `/api/v3/*`. The v1 paths (`/api/services`, `/api/traces`) return 404.
  `/api/dependencies` exists but returned an empty list on Day 1 (see `docs/progress.md`).
