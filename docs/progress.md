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

## Day 3 — topology, search strategies, minimiser, CLI (2026-11-28) — DONE

### Done
- `stormfinder/topology.py`: service graph from Jaeger `/api/dependencies` (falls back to `/api/v3/traces`
  spans); cached in `results/topology.json`. Discovered: gateway→auth, gateway→payments, payments→fx,
  payments→ledger; fx redundancy group and bounded-concurrency nodes from `stormfinder.yaml`.
- `stormfinder/planner/`: `RandomSearch(seed)` and `GraphPairwise` (Section 8.2 scores with reasons).
  A unit test checks planner/search/topology code never references the ground truth.
- `stormfinder/search.py`: budgeted search, every FAIL confirmed with 3 more runs (not budgeted),
  cache reuse, `results/search-*.json`.
- `stormfinder/minimizer.py`: ddmin, level lowering with a trail, then 3-run confirmation that backs off
  to the lowest level that holds; levels that failed one probe but not confirmation are recorded as
  "borderline". Confirmations cached in `results/confirmations.json`.
- `stormfinder/evaluation.py` + `docs/ground-truth.yaml` (evaluation only); CLI (`python -m stormfinder
  topology|baseline|search|minimize|evaluate`) with `tasks.py` wrappers.
- Tests: 108 unit (FakeRunner, ddmin, planner, search, topology fixture, evaluation) + 7 integration
  pass; ruff clean.

### Results (budget 30, one random seed; Day 4 runs 3 seeds)
| Search | Experiments | First finding | Confirmed findings | Weak spots (experiment of first hit) | Unplanned |
| --- | --- | --- | --- | --- | --- |
| graph | 30 | **#2** | 15 | WS1 (#2), WS2 (#14), flaky WS3 (#13) | 2 |
| random, seed 42 | 30 | #9 | 6 | WS2 (#9), WS1 (#10), flaky WS3 (#27) | 1 |

Minimised sets (all confirmed) vs `docs/weak-spots.md`:
| Shape | Minimal set | Lowest confirmed levels | Documented |
| --- | --- | --- | --- |
| WS1 | stop fx-X + latency other proxy | latency **50** ms (both mirrors) | >=100 (50 was not tested in calibration) |
| WS2 | latency fx1/fx2 + load | latency 50 + load 2.0 (50 + 1.5 borderline, not confirmed) | >=50 + 2.0 — matches |
| WS3 flaky | conn_fault ledger 10 + load 2.0 | same | flaky pattern — matches |
| WS3 reliable | pool_limit + conn_fault ledger | not reached | ranks below 30 in GraphPairwise |

Unplanned confirmed pairs (not in the ground truth; combinations, each atom passes alone):
- `stop_replica(fx-1|fx-2) + load 2.0` (graph): one replica's 2-slot pool at 40 req/s.
- `latency(fx1,100) + conn_fault(fx2,10)` (random): dropped connections fail over onto the slow replica.
- `latency(fx,100-125) + load 1.5` (both): WS2 at a load level calibration did not test.

Exit criteria: graph search finds 2 of 3 weak spots reliably (WS1, WS2) plus the flaky WS3 pair within
30 — met. Minimiser returns the documented shapes — met (levels lower than calibration tested).

### Deviations / decisions
- CLI uses stdlib argparse instead of Typer (user decision). networkx 3.7 added (approved).
- Config hash is semantic (parsed config), so comment/quote edits no longer invalidate caches.
- Jaeger `restart: unless-stopped`: its in-memory store hits 512m after 1–2 h of load (OOM-restarted 3×).
- Runner: a failed revert is a warning when the following reset succeeds (fx-1 once took >90 s to become
  healthy and crashed the first minimisation run); a failed reset still raises `CleanupError`.
- Evaluation matches minimised sets by shape (kind, target); levels are reported separately.

### Open issues
- WS3's reliable pair is never ranked in the top 30 by GraphPairwise (+2 only: no load, no redundancy
  cut). The +1 fan-in rule never fires on DemoPay (every node has one caller).
- Unplanned pairs are not yet attributed to a weak spot. A fix-flag check (e.g. WS1 off) would show which
  flaw causes each; ground truth is not edited from search results.
- Random-search comparison is a single seed so far.
- Not committed yet.

## Day 4 — report, recipes, fix demo, demo task, evaluation, README (2026-11-29) — DONE

### Done
- `stormfinder/report/` (offline HTML, inline SVG graph, no JavaScript), `export.py` (recipe YAML),
  `fixes.py` (fix flag on one local container, always restored), CLI `report`, `export`, `rerun [--fix]`,
  `evaluate [--markdown]`, `tasks.py demo` and `tasks.py scan` (gitleaks v8.28.0 in Docker).
- Recipes: `recipes/ws1-failover-capacity.yaml`, `recipes/ws2-retry-storm.yaml`.
- `docs/evaluation.md`, `docs/architecture.md`, README finished (results, limitations, roadmap).
- Random seeds 1, 2, 3 run (budget 30): median first finding graph **2** vs random **4**.
- `python tasks.py demo` ran end to end in 661 s (results cached): baseline 20/20 PASS, graph search,
  minimise, report, WS1 recipe FAIL, with fix PASS, reset.
- 143 tests pass (136 unit, 7 integration); ruff clean; gitleaks clean (history + working tree).

### Problems found and fixed
- Ledger container was OOM-killed after ~10 h (unbounded in-memory entries). `reset` now starts it if down
  and restarts it after 100,000 writes. Seeds 2 and 3 were rerun after the fix.
- Report baseline table only counted results tagged "baseline"; now any valid single-fault result.
- gitleaks flagged 50 fictional tokens in git-ignored `data/seed.json`; allowlisted with a comment.

### Open issues
- **WS2 diagnosed (resolved by documentation, no code change):** the WS2 pair fails through fx pool
  saturation; `WS1_FAILOVER_CAPACITY=off` makes it pass (p95 158-166 ms), `WS2_RETRY_STORM=off` alone does
  not (p95 595 ms). The retry flaw only amplifies; with latency <= 125 ms vs a 250 ms timeout it cannot
  fail independently. The WS2 recipe's fix is now the WS1 flag and passes via `rerun --fix`. An earlier
  note here ("fails with both flags off") was wrong (two clean reruns pass; that run was likely affected
  by the ledger near its memory limit). Redesigning WS2 to be independent would need full recalibration
  (about 6-8 h) and was deliberately not done.
- WS3 has no verified fix recipe.
- WS3's reliable pair is not found by graph search (ranks below 30). Graph search spends its first 10
  experiments on WS1 variants; diversifying by (kind, target) shape is an untested improvement.
- Unplanned confirmed pairs are unattributed (stopped replica + 2x load, latency + dropped connections,
  two slow hops). Not added to the ground truth.
- The demo was not tested from a clean clone (needs hours without cached results).
- Evaluation is one graph search and 3 random seeds; not a statistical proof.
- Not committed or pushed. Section 13 checklist: see the Day 4 report to the user.

## After Day 4: attribution and verification
- `stormfinder attribute`: counterfactual root cause. Graph findings: WS1 x6, WS3 x1; two slow hops: no
  planted flaw; one pair inconclusive (state-dependent). Report cards show the trial tables.
- `stormfinder verify recipes/`: recipes as regression tests with JUnit XML.
- 156 unit tests pass; ruff clean.

## End-of-day audit (after attribute/verify)
- Tests: 163 passed (156 unit + 7 integration). ruff and gitleaks clean.
- Section 2 audit, no rule broken: published ports only on 127.0.0.1 (gateway 8080, Toxiproxy 8474,
  Jaeger 16686); no `latest` image tags; runtime HTTP only to compose service names or 127.0.0.1; target
  allow-list called in every injector; revert and reset in `finally`; banner in services, CLI, reports and
  JUnit; no .env, results, reports or seed data tracked; no card/IFSC/CVV-format data; admin token compared
  in constant time and never logged; no shell=True, eval or unsafe YAML.
- `/security-review` could not run (no `origin/HEAD` in the repo); the checks above were done by hand.

## Next
Prompt 5 (end-of-day audit and `/security-review`), Prompt 6 (demo rehearsal), then commit, and ask
before publishing to GitHub.
