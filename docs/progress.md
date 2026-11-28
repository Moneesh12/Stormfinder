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

## Day 2 — safety, injectors, runner, weak spots, calibration (2026-11-28) — DONE except one open issue

### Done
- `stormfinder/`: `config.py` + `stormfinder.yaml`, `safety.py` (allow-list + Docker label check),
  `faults/` (atoms, FaultSet rules, catalogue of 20 atoms / 176 valid pairs, injectors), `load.py`,
  `oracle.py` (2-of-3, early stop), `runner.py` (Section 7 protocol, revert+reset in `finally`, Ctrl+C),
  `results.py`, `environment.py` (reset moved here). `tasks.py` gained `baseline`, `aa`, `experiment`.
- WS1/WS2 in `demopay/payments`, WS3 in `demopay/ledger`, all flags `on`.
- 78 unit tests and 7 integration tests pass; ruff clean.
- `docs/weak-spots.md` has the ground truth and evidence.

### Calibration results
- Baseline: 20/20 single faults PASS (lowest margin 0.141). A/A: 0 false alarms in 5 runs.
- WS1 and WS2: reproduced reliably (all pair variants FAIL, each atom alone PASSES).
- **WS3 (open issue):** reliable pair is `{pool_limit(ledger), conn_fault(ledger,10%)}` (5 of 6 runs
  breach). The primary pair `{conn_fault(ledger,10%), load(2.0)}` is only about 50% reproducible at
  `LEDGER_POOL_SIZE=8`. Two tuning rounds were used (4 -> 6 -> 8); stopped per the agreed rule.

### Deviations from the original CLAUDE.md (CLAUDE.md was updated to match)
- Latency levels 50/100/125 ms (200 ms alone breached the SLO; user approved).
- `conn_fault` = Toxiproxy `limit_data` upstream, not `reset_peer` (reset never reaches the ledger mid-write).
- `stop_replica` also disables the replica's proxy; k6 runs with `--no-deps`.
- fx pool 2 (was 4), ledger pool 8 (was 4), ledger retries 2 (was 1), pool_limit "half" = 4.
- Ledger pool slot is checked out at request start; `reset` restarts the ledger if stuck requests remain.
- Section 5 numbers rewritten to measured values.

### Open issues
- WS3 primary pair flakiness: **decided by the user (2026-11-28): accept `{pool_limit(ledger),
  conn_fault(ledger,10%)}` as the WS3 ground truth.** The flaky pair `{conn_fault ledger 10%, load 2.0}`
  stays documented as "about 50%" and must not be counted as a reliable finding. Day 3 and Day 4
  evaluation are judged against the reliable pairs only.
- Single-fault experiments pass with a margin as low as 0.141 (latency 125 on fx2); fine but not large.
- Hard-killing the runner (not Ctrl+C) leaves faults applied; `python tasks.py reset` recovers (tested).
- Exploratory/archived results live in `results/` subfolders (git-ignored).
- Not committed yet.

## Next: Day 3 (switch to Opus 5.5, high effort)
Topology from Jaeger (v3 API / trace spans), RandomSearch, GraphPairwise, minimiser (ddmin), CLI.
