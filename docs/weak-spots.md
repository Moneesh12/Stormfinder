# Weak spots: ground truth

SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS

This file is the **evaluation ground truth** for StormFinder (CLAUDE.md Section 5). Search code must
never read it. Measured on 2026-11-28 on the author's machine, Docker Desktop, 20 req/s base load,
protocol of CLAUDE.md Section 7 (each experiment 2-3 runs of 5 s warm-up + 20 s measured; FAIL if at
least 2 runs breach p95 < 300 ms or errors < 1%).

Final settings: `FX_POOL_PER_REPLICA=2`, `FX_TIMEOUT_S=0.25`, `FX_MAX_RETRIES=3`,
`LEDGER_POOL_SIZE=8`, `LEDGER_MAX_RETRIES=2`, `LEDGER_LEAK_S=1.0`; flags WS1/WS2/WS3 `on`.
Healthy p95 is about 107-110 ms (margin about 0.64).

## Calibration checks (CLAUDE.md Section 7)

| Check | Result |
| --- | --- |
| Single-fault baseline (20 atoms) | **20/20 PASS**, lowest margin 0.141 (`latency fx2 125`) |
| A/A (5 no-fault experiments) | **0 false alarms**: p95 106.7-110.6 ms, margin 0.63-0.64 |
| WS1 reproduced by its pair | Yes (3 of 3 variants FAIL) |
| WS2 reproduced by its pair | Yes (5 of 5 variants FAIL) |
| WS3 reproduced by its pair | Yes, by `{pool_limit, conn_fault 10%}` (accepted as ground truth by the user); the load pair is flaky |

## Single-fault baseline (every atom alone)

| Atom | p95 (ms) | Errors | Margin | Verdict |
| --- | --- | --- | --- | --- |
| stop_replica fx-1 | 115.1 | 0 | 0.616 | PASS |
| stop_replica fx-2 | 116.2 | 0 | 0.613 | PASS |
| latency fx1 50 / 100 / 125 ms | 167.1 / 213.1 / 256.2 | 0 | 0.443 / 0.290 / 0.146 | PASS |
| latency fx2 50 / 100 / 125 ms | 175.7 / 211.9 / 257.7 | 0 | 0.414 / 0.293 / 0.141 | PASS |
| latency ledger 50 / 100 / 125 ms | 169.6 / 232.5 / 247.1 | 0 | 0.434 / 0.225 / 0.176 | PASS |
| conn_fault fx1 5% / 10% | 112.2 / 122.0 | 0 | 0.626 / 0.593 | PASS |
| conn_fault fx2 5% / 10% | 119.3 / 114.0 | 0 | 0.602 / 0.620 | PASS |
| conn_fault ledger 5% / 10% | 112.0 / 115.1 | 0 | 0.627 / 0.616 | PASS |
| load 1.5x / 2.0x | 108.0 / 150.9 | 0 | 0.640 / 0.496 | PASS |
| pool_limit ledger (half) | 108.1 | 0 | 0.640 | PASS |

## WS1 Failover without spare capacity

Mechanism: payments keeps 2 concurrent calls per fx replica. One replica carries about
20 req/s × 0.15 s ≈ 3 calls in flight, so the queue grows and, with 250 ms timeouts and immediate
retries, collapses.

| Fault set | Verdict | p95 (ms) | Errors |
| --- | --- | --- | --- |
| stop fx-2 + latency fx1 125 | **FAIL** | 1038.8 | 0.9975 |
| stop fx-1 + latency fx2 125 (mirror) | **FAIL** | 1038.5 | 0.9988 |
| stop fx-2 + latency fx1 100 | **FAIL** | 1037.0 | 0.9975 |

Ground truth: `{stop_replica(fx-1|fx-2), latency(other replica's proxy, >=100 ms)}`. Each atom alone passes.

## WS2 Retry storm

Mechanism: slow fx calls time out at 250 ms and are retried immediately (3 times, no backoff), so
load multiplies on the slow replica. About half of requests (those routed to it) fail.

| Fault set | Verdict | p95 (ms) | Errors |
| --- | --- | --- | --- |
| latency fx1 125 + load 2.0 | **FAIL** | 1057.2 | 0.4994 |
| latency fx1 100 + load 2.0 | **FAIL** | 1049.8 | 0.5000 |
| latency fx2 125 + load 2.0 | **FAIL** | 1047.9 | 0.4994 |
| latency fx2 100 + load 2.0 | **FAIL** | 1053.1 | 0.4994 |
| latency fx1 50 + load 2.0 | **FAIL** | 1049.4 | 0.4969 |

Ground truth: `{latency(fx1|fx2, >=50 ms), load(2.0)}`. Each atom alone passes (load 2.0 alone: p95 150.9 ms).
The threshold is lower than CLAUDE.md's estimate because the fx pool is only 2 slots per replica;
load 1.5 combinations were not tested.

Later finding (Day 4, 2026-11-29; the ground-truth pairs above are unchanged): counterfactual reruns
showed this pair is cured by `WS1_FAILOVER_CAPACITY=off` (pool 2 → 10), while `WS2_RETRY_STORM=off`
alone still fails. With latency capped at 125 ms against a 250 ms timeout, calls only time out once the
pool is full, so immediate retries amplify the pool-capacity failure but cannot cause one on their own.
Evidence and numbers: `docs/evaluation.md`.

## WS3 Leaked pool slots on dropped connections

Mechanism: a ledger request whose client connection drops mid-body leaks its pool slot for 1 s.

| Fault set | Verdict | Evidence |
| --- | --- | --- |
| pool_limit ledger (half = 4) + conn_fault ledger 10% | **FAIL** (reliable) | 2 experiments, 5 of 6 runs breached (p95 up to 940 ms) |
| conn_fault ledger 10% + load 2.0 | **FLAKY, about 50%** | 4 of 8 runs breached (p95 470, 197, 300, 244 ...); PASS in one experiment, FAIL in another |
| conn_fault ledger 5% + load 2.0 | PASS | p95 119.7 ms |
| conn_fault ledger 10% + load 1.5 | PASS | p95 118.5 ms |

Ground truth: **`{pool_limit(ledger), conn_fault(ledger, 10%)}`** is the reliable pair. CLAUDE.md's
primary pair `{conn_fault(ledger,10%), load(2.0)}` is only about 50% reproducible at the current
pool size of 8 (a pool of 6 failed it strongly but made the single 10% fault flaky). This is an
known limitation. Decision (2026-11-28): the `pool_limit` pair is the WS3 ground truth; the load pair
is documented but not counted as a reliable finding.

## Method notes (deviations from the first draft of CLAUDE.md)

- Latency levels are 50/100/125 ms: at 200 ms a single fault breaches the SLO on its own.
- `conn_fault` uses Toxiproxy `limit_data` (upstream, 300 bytes on ledger, 100 on fx) because
  `reset_peer` never lets the ledger see a mid-request drop.
- `stop_replica` also disables the replica's Toxiproxy proxy (otherwise clients hang about 3 s).
- k6 runs with `--no-deps`; without it `compose run` restarts a stopped replica.
- Payments retries ledger writes twice (one retry left a single 10% fault at about 1% errors).
- `reset` restarts the ledger when leaked/queued requests remain, so experiments do not contaminate
  each other.
