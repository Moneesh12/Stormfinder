# CLAUDE.md — StormFinder Lite

This file is the single source of truth for this repository. Read it fully at the start of every session.
If anything in a prompt conflicts with Section 2 (Safety rules), Section 2 wins. If anything else is
unclear, ask before guessing.

---

## 1. Project overview

### 1.1 One-line summary
StormFinder Lite automatically finds **combinations** of individually harmless faults (a stopped replica,
added latency, extra traffic, dropped connections) that together break a service-level objective (SLO) in
**DemoPay**, a fictional local payment simulation. It then shrinks each failure to its smallest cause,
explains it on a dependency graph, and saves it as a recipe that can be re-run.

### 1.2 The problem it addresses
- Real outages often need several ordinary conditions at once. Microsoft 365's November 2026 outage
  combined a latent defect, about 14% of capacity out for maintenance, a failover onto the same gateway,
  and peak load. Each was harmless alone.
- Typical chaos testing injects one fault at a time, so every test passes and the dangerous combination
  is never tried.
- Testing every combination by hand is too slow: each experiment takes a minute or more.

### 1.3 What StormFinder does differently
It searches the space of fault combinations, uses the system's dependency graph to try the most
suspicious combinations first, judges each experiment against an SLO with repeated runs, and minimises
any failure to the exact faults (and lowest intensities) that cause it.

### 1.4 Who this is for
- Author: a final-year CSE student building a portfolio project in about 4 days, extended later.
- Audience: engineers at reliability and testing companies (for example Watermelon Software, which sells
  no-code functional testing, API testing, single-scenario chaos engineering and SLO management).
- The project must look and behave like an early-stage engineering product: working, tested, measured,
  and honest about its limits.

### 1.5 What success looks like
A 5-minute demo: every single fault passes the SLO; StormFinder then finds a fault combination that
breaks it, minimises it and explains it; a fix makes the saved recipe pass again. Plus a results table
showing graph-guided search finds failures in fewer experiments than random search.

---

## 2. Safety, legality and data privacy rules (NON-NEGOTIABLE)

### 2.1 Fictional environment only
- DemoPay is a fictional name. It does not represent any real bank or financial institution.
- All users are fictional. Account IDs are random test identifiers (format `ACC-TEST-xxxxxx`).
- Transaction IDs are synthetic (format `TXN-SIM-<uuid4>`).
- All balances and amounts are fictional **DemoCredits** (`DC`). No real money is ever involved.
- Show the label **"SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS"** in the README, every service's
  `GET /` response, every report page, and the CLI start-up output.

### 2.2 Required disclaimer (exact wording, in the README and every report)
> DemoPay is a fictional software reliability simulation created for educational and engineering research
> purposes. It does not process real payments, connect to financial institutions or represent a real
> banking service.

### 2.3 Strictly prohibited — never do or build any of these
- Connect to real banking systems, payment gateways, UPI, NEFT, RTGS, SWIFT or card networks.
- Request, accept, generate or store real-format bank account numbers, card numbers, CVVs, PINs, IFSC
  codes or banking credentials. Do not add fields for them. Do not generate Luhn-valid card numbers.
- Use real customer or financial records. Scrape any data.
- Access production infrastructure, or run any test, load or fault against a third-party system.
- Use any real financial institution's name, logo, colours or branding.
- Claim regulatory compliance, banking certification or production readiness.

### 2.4 Local, isolated environment
- Everything runs with Docker Compose on the developer's own machine.
- Services talk on a private Docker network. Only these ports are published, and **only on 127.0.0.1**:
  gateway `127.0.0.1:8080`, Jaeger UI and API `127.0.0.1:16686`, Toxiproxy API `127.0.0.1:8474`.
  Never publish on `0.0.0.0`. Never add tunnels, ngrok, port forwarding or cloud deployment.
- No service makes outbound internet calls at runtime. The only network access allowed is pulling
  pinned Docker images and Python packages during setup.

### 2.5 Safe fault injection
- Allowed experiments: stop a local DemoPay container, add latency, simulate packet loss, increase
  synthetic traffic, reduce or exhaust the simulated connection pool, test retries and timeouts.
- StormFinder may only target names listed in `stormfinder.yaml` under `allowed_targets`, and only
  containers carrying the Docker label `stormfinder.target=demopay`. Any other target raises
  `TargetNotAllowedError` and stops the run. This check is unit-tested.
- `python tasks.py reset` restores everything: both fx replicas running and healthy, all Toxiproxy
  toxics removed, ledger pool size back to default, weak-spot flags back to their configured values.
  The runner calls reset before and after every experiment, inside a `finally` block, and on Ctrl+C.

### 2.6 Data protection
- Synthetic data only, generated by `demopay/seed.py` with a fixed random seed.
- No secrets in git. Configuration via environment variables. Commit `.env.example` with placeholder
  values only; `.env` is git-ignored.
- Never log tokens, `Authorization` headers or the admin token. Logs redact them.
- A secret scan (gitleaks, run as a Docker container) must pass before Day 4 is done.

### 2.7 If a feature needs anything above
Do not build it. Propose a synthetic, local alternative and ask.

---

## 3. Developer environment

- OS: **Windows 11**, Docker Desktop (WSL 2 backend). Claude Code desktop app, local session.
- Repo folder: `C:\Users\<user>\projects\stormfinder` (outside OneDrive).
- Host Python may be newer (for example 3.14). Service images pin **Python 3.12** (`python:3.12-slim`).
  The StormFinder CLI and `tasks.py` must run on host Python 3.11+ inside a `.venv`.
- `make` is not available on Windows. All commands go through **`tasks.py`** (standard library only,
  cross-platform). Do not add PowerShell-only or bash-only scripts as the main interface.
- k6, Jaeger (all-in-one), Toxiproxy and gitleaks run as **Docker containers**. Nothing else is installed
  on the host except Python packages in `.venv`.
- Pin every Docker image tag and Python package version exactly; never use `latest`. Choose current
  stable versions at setup time and record them in `docs/versions.md`.
- Add `.gitattributes` forcing LF line endings for `*.py`, `*.yml`, `*.yaml`, `*.md`, `*.js`, `*.sh`.
- Resource budget: the full stack should run within about 4 GB of RAM.

---

## 4. DemoPay: the system under test

### 4.1 Services and request flow
```
k6 (synthetic clients) -> gateway -> auth
                                  -> payments -> [toxiproxy fx1] -> fx-1
                                              -> [toxiproxy fx2] -> fx-2
                                              -> [toxiproxy ledger] -> ledger
```
One journey is measured: **"make a payment"** = `POST /payments` on the gateway.

| Service | Internal port | Role | Key behaviour |
| --- | --- | --- | --- |
| gateway | 8080 | Entry point | Validates the body, calls auth, then payments; returns the result |
| auth | 8001 | Fake login check | Validates a synthetic bearer token from seed data; about 5 ms |
| payments | 8002 | Orchestrates a payment | Gets an FX quote, then writes a ledger entry; owns retry, failover and client pools |
| fx-1, fx-2 | 8003 | Currency quote (2 replicas) | Returns a DemoCredit rate; about 25 ms of work |
| ledger | 8004 | Records transactions | In-memory store behind a simulated DB connection pool; about 15 ms per write |

All services are FastAPI on uvicorn, one worker each, async. Simulated work uses `asyncio.sleep`.

### 4.2 Endpoints (keep them small)
- gateway: `GET /` (banner + disclaimer), `GET /healthz`, `POST /payments`
  body: `{"from_account": "ACC-TEST-...", "to_account": "ACC-TEST-...", "amount_dc": 125.0, "pair": "DC-EUR"}`
  response: `{"transaction_id": "TXN-SIM-...", "status": "completed", "amount_dc": ..., "simulation": true}`
- auth: `POST /verify`
- payments: `POST /execute`
- fx: `GET /quote?pair=DC-EUR`
- ledger: `POST /entries` (idempotent on `transaction_id`), and internal-only `POST /admin/pool`
  `{"size": n}` protected by `ADMIN_TOKEN` from the environment (never published on a host port).
- Every service: `GET /` and `GET /healthz` return the simulation banner and `{"status": "ok"}`.

### 4.3 Data
- `demopay/seed.py` creates 50 fictional users, 100 test accounts with opening balances in DC, and a
  list of synthetic bearer tokens for k6. Fixed seed. Output is a JSON file mounted read-only.
- Ledger keeps entries in memory, lost on restart. That is intended.

### 4.4 Traffic through Toxiproxy
- Payments calls fx-1, fx-2 and ledger **through Toxiproxy proxies** named `fx1`, `fx2`, `ledger`,
  never directly. Gateway→auth and gateway→payments are not proxied.
- Use a new HTTP connection per request (or `Connection: close`) on proxied hops, so Toxiproxy's
  per-connection `toxicity` acts as a percentage of requests.
- Payments round-robins across fx-1/fx-2 and fails over to the other replica on a connection error.
- Payments retries a ledger write up to twice on a connection error (safe because writes are
  idempotent). One retry was not enough: with 10% dropped connections about 1% of requests lose both
  attempts, which breaches the 1% error SLO on its own.

### 4.5 Observability
- OpenTelemetry SDK in every service, OTLP exporter to Jaeger all-in-one (in-memory storage).
- Service names: `gateway`, `auth`, `payments`, `fx`, `ledger`; fx replicas share the name and set
  `service.instance.id` to `fx-1` or `fx-2`.
- StormFinder reads the service graph from Jaeger's dependencies API
  (`/api/dependencies?endTs=<ms>&lookback=<ms>`). If it returns nothing, build edges from `/api/traces`
  parent and child spans.

### 4.6 The SLO (the oracle)
For the "make a payment" journey, measured by k6 at the gateway over the measured window:
- **Latency:** p95 of `http_req_duration` < **300 ms**
- **Errors:** `http_req_failed` rate < **1%**
Both must hold. Record the **margin** = `min((300 - p95) / 300, (0.01 - error_rate) / 0.01)`.
A negative margin means a breach.

---

## 5. Planted weak spots (ground truth)

Each weak spot is a realistic design flaw that **passes under any single fault** and **fails only under a
combination**. Each has an env flag (default `on`) so a fix can be demonstrated. The numbers are starting
estimates from Little's law (in-flight requests = arrival rate × time per request); tune them during
calibration (Section 7) until the calibration rules hold. Never tune them by reading search results.

### WS1 — Failover without spare capacity (`WS1_FAILOVER_CAPACITY=on`)
- Payments keeps a **client-side pool per fx replica** of `FX_POOL_PER_REPLICA=2` concurrent calls;
  extra calls wait for a free slot. Latency on the hop holds the slot for longer.
- Both replicas share 20 req/s (10 each, about 0.35 calls in flight per replica). One replica alone:
  about 0.7. Fine.
- One replica alone plus 125 ms latency on its hop: about 20 × 0.15 ≈ 3.0 in flight against 2 slots,
  so the queue grows without limit and p95 breaks.
- Two replicas with 125 ms on one hop: about 1.5 in flight on that replica. Fine.
- Ground truth: `{stop_replica(fx-2), latency(fx1, 125 ms)}` and the mirror `{stop_replica(fx-1), latency(fx2, 125 ms)}`.
- Fix (`off`): size the pool for single-replica operation (N+1 capacity), for example 10 per replica.

### WS2 — Retry storm (`WS2_RETRY_STORM=on`)
- Payments calls fx with a 250 ms timeout and retries up to 3 times **immediately, with no backoff,
  no jitter and no retry budget**.
- 125 ms latency alone stays under the timeout. 2x load alone is absorbed.
- 2x load plus 100-125 ms latency on an fx hop: that replica carries 20 req/s × about 0.14-0.16 s ≈ 2.7-3.2
  in flight against 2 slots, so its pool runs full, queueing pushes some calls past the timeout,
  immediate retries add more calls, and the overload feeds itself.
- Ground truth: `{latency(fx1 or fx2, >=100 ms), load(2.0)}` (exact lowest level confirmed in calibration).
- Fix (`off`): exponential backoff with jitter and a retry budget of 10% of requests.

### WS3 — Leaked pool slots on dropped connections (`WS3_POOL_LEAK=on`)
- Ledger has a simulated DB connection pool, `LEDGER_POOL_SIZE=8`, 15 ms per write. A slot is checked
  out when a request starts, before its body is read.
- Bug: if the client connection drops mid-request, the slot is released only after a 1 s "connection
  timeout" instead of immediately. Requests queued for the pool whose clients have gone also leak a
  slot each, so the overload outlives the fault; `reset` restarts the ledger if it is not clean.
- 10% dropped connections at 1x (20 req/s): about 2.4 leaked slots on average (Poisson, so the pool
  is briefly full about 0.2% of the time at 8 slots; a pool of 4 was full about 18% of the time and
  broke the single fault). Fine.
- 2x load alone: about 0.6 in use. Fine.
- 10% dropped connections at 2x: about 4.9 leaked on average, so the pool is often full, writes queue
  and p95 breaks. Measured at pool 8 this is only about 50% reproducible (accepted limitation).
- Ground truth: `{pool_limit(ledger), conn_fault(ledger, 10%)}` (reliable, measured Day 2) and
  `{conn_fault(ledger, 10%), load(2.0)}` (flaky, about 50%). See `docs/weak-spots.md`.
- Fix (`off`): release the slot in a `finally` block on cancellation.

`docs/weak-spots.md` must record, after calibration, the exact pairs and levels that break each weak
spot and the evidence that every single fault passes. That file is the evaluation ground truth.
Search code must never read it.

---

## 6. Fault catalogue

A **fault atom** = (kind, target, level). A **fault set** = atoms applied together. At most one atom per
(kind, target), and never both fx replicas stopped at once.

| Kind | Targets | Levels | Implementation | Revert |
| --- | --- | --- | --- | --- |
| `stop_replica` | fx-1, fx-2 | on | `docker compose stop <service>`, then disable its Toxiproxy proxy so clients get "connection refused" at once (a proxy to a dead upstream otherwise hangs about 3 s) | `docker compose start <service>`, wait for health, re-enable the proxy |
| `latency` | proxies fx1, fx2, ledger | 50, 100, 125 ms | Toxiproxy `latency` toxic, downstream, jitter 10% | delete the toxic |
| `conn_fault` | proxies fx1, fx2, ledger | 5%, 10% | Toxiproxy `limit_data` toxic on the upstream stream (cuts the connection mid-request after 300 bytes on ledger, 100 on fx) with `toxicity` = share. `reset_peer` was tried and rejected: it withholds data, so the server never sees a connection that drops while it works. | delete the toxic |
| `load` | the journey | 1.5x, 2.0x | k6 arrival rate × level | per run only |
| `pool_limit` | ledger | half (4) | `POST /admin/pool` over the internal network | restore the default size |

Notes:
- Toxiproxy has no true packet-loss toxic, so "packet loss" is simulated by cutting a share of
  connections mid-request. Say this plainly in the README.
- Calibration findings (Day 2): healthy p95 is about 110 ms, so a single 200 ms latency fault
  breaches the 300 ms SLO by itself, hence the 50/100/125 ms levels. k6 must run with `--no-deps`
  or `compose run` restarts a replica the experiment just stopped.
- 20 atoms give about 175 valid pairs. The search budget is 30 experiments, which is why ranking
  matters.

---

## 7. Experiment protocol

1. `reset`, then wait until every `/healthz` is ok and Toxiproxy reports zero toxics.
2. **Steady-state check:** a 10 s run at 1.0x with no faults must pass the SLO; otherwise mark the
   experiment `invalid` (an environment problem, not a finding) and stop.
3. Apply atoms in a fixed order: stop_replica, pool_limit, then toxics.
4. Run k6 with the `constant-arrival-rate` executor: **5 s warm-up (not measured) and 20 s measured**
   at `base_rps × load`, where `base_rps = 20`.
5. Parse k6's summary JSON; compute p95, error rate, margin and verdict for the run.
6. Revert the atoms, then `reset`, in a `finally` block.
7. Repeat steps 1–6 up to **3 times**. The verdict is `FAIL` if at least 2 of 3 runs breach. Early stop:
   if the first two runs agree, skip the third.
8. Every `FAIL` from a search is **confirmed** with 3 more runs before it is reported.

Calibration rules (must hold before Day 3 results are trusted):
- Single-fault baseline: every atom alone gives `PASS` with margin >= 0.10.
- Each weak spot: at least one documented pair gives `FAIL` reproducibly.
- A/A check: 5 runs with no faults give zero `FAIL` (false-alarm check).

Time budget: one experiment takes about 60–90 s. The full baseline takes about 30 minutes. One
30-experiment search should finish within 45 minutes.

---

## 8. StormFinder architecture

```
Jaeger deps API --> topology --> planner (graph | random) --> runner --> oracle
                                    ^                          |          |
                                    |                          v          v
                              fault catalogue             faults/*    results/*.json
                                                                          |
                          minimizer (ddmin + level search) <--------------+
                                    |
                    report (HTML) + export (recipe YAML) + rerun
```

### 8.1 Modules and interfaces
Keep interfaces small so later upgrades swap implementations without rewrites. Use `typing.Protocol`
and dataclasses.

- `stormfinder/config.py`: loads and validates `stormfinder.yaml` (targets, levels, budgets, SLO).
- `stormfinder/safety.py`: `assert_target_allowed(name)`, the Docker label check, `TargetNotAllowedError`.
- `stormfinder/faults/`: `FaultInjector` protocol with `apply(atom)` and `revert(atom)`; implementations
  `DockerStop`, `ToxiproxyLatency`, `ToxiproxyConnFault`, `PoolLimit`; `catalogue.py` enumerates atoms.
- `stormfinder/load.py`: runs the k6 container with parameters and returns the parsed summary.
- `stormfinder/oracle.py`: `Oracle.evaluate(runs) -> Verdict` (pass, fail or invalid, with margin, p95,
  error rate).
- `stormfinder/runner.py`: `Runner.run(fault_set) -> ExperimentResult`; owns reset, steady state, repeats,
  early stop, `finally` cleanup, Ctrl+C handling and saving JSON.
- `stormfinder/topology.py`: builds a `networkx.DiGraph` from Jaeger; marks the journey path, the fx
  redundancy group, fan-in, and which proxy maps to which edge.
- `stormfinder/planner/`: `SearchStrategy` protocol with `next_candidates(history, remaining_budget)`;
  implementations `RandomSearch(seed)` and `GraphPairwise`.
- `stormfinder/minimizer.py`: `ddmin(fault_set, test)` returns a 1-minimal failing set; `lower_levels`
  then finds the lowest failing level for each atom.
- `stormfinder/report/`: static HTML generator. `stormfinder/export.py`: recipe YAML read and write.
- `stormfinder/cli.py`: Typer CLI (see 8.4).

### 8.2 Graph-guided ranking (GraphPairwise)
Score every valid pair of atoms, try the highest first, and attach human-readable reasons to each.
- +3 redundancy cut: one atom removes a member of a redundancy group and the other slows or drops the
  remaining member's hop.
- +2 both atoms affect nodes on the measured journey path.
- +2 one atom is `load` and the other affects a node marked `bounded_concurrency` (fx, ledger).
- +1 the other atom targets the highest fan-in node on the path.
- −2 the atoms sit on independent branches that never meet on the journey path.
- Ties: higher levels first, then a deterministic order. Skip pairs already tested.
Graph facts come from topology plus static metadata in `stormfinder.yaml` (`redundancy_groups`,
`bounded_concurrency`). The ranking must not read the weak-spot ground truth.

### 8.3 Minimisation
- `ddmin` (Zeller's delta debugging) over the atoms of a failing set gives a 1-minimal failing set.
- Then for each remaining atom, step its level down while the set still fails, to find the lowest
  failing levels.
- Every probe is a real experiment through the Runner. Cache identical probes.

### 8.4 Commands
`tasks.py` (thin wrappers): `setup` (venv and deps), `seed`, `up`, `down`, `reset`, `load`, `slo`,
`baseline`, `search`, `report`, `demo`, `test`, `lint`, `scan`.

StormFinder CLI:
- `stormfinder baseline` runs every single atom.
- `stormfinder search --strategy graph|random --budget 30 --seed 42`
- `stormfinder minimize <result-id>`
- `stormfinder report <search-id>`
- `stormfinder rerun <recipe.yaml>`
- `stormfinder attribute <search-id>` (or `-f kind:target:level`): re-run each failure with each fix
  flag on, one at a time, and report which fix cures it (root cause).
- `stormfinder verify <recipes-dir>`: re-run every recipe (expected verdict, and PASS with its fix),
  write JUnit XML, exit non-zero on any unexpected verdict.

`python tasks.py demo` = up → baseline (reuse cached results if present) → graph search → minimise
findings → report → rerun one recipe (fails) → switch its fix flag on → rerun (passes) → reset.

---

## 9. File formats

`stormfinder.yaml` (checked in): allowed_targets, proxies, levels, base_rps, durations, repeats, budget,
redundancy_groups, bounded_concurrency, SLO thresholds.

Experiment result `results/<id>.json` (git-ignored):
```json
{
  "id": "exp-20261128-0001",
  "strategy": "graph",
  "faults": [{"kind": "stop_replica", "target": "fx-2", "level": "on"},
             {"kind": "latency", "target": "fx1", "level": 200}],
  "runs": [{"p95_ms": 412.3, "error_rate": 0.004, "margin": -0.37, "breach": true}],
  "verdict": "FAIL",
  "confirmed": true,
  "reasons": ["redundancy cut on fx"],
  "started_at": "2026-11-28T10:00:00+05:30",
  "finished_at": "2026-11-28T10:01:20+05:30",
  "git_commit": "abc1234",
  "config_hash": "sha256:..."
}
```

Recipe `recipes/<name>.yaml` (checked in for the demo findings): name, description, faults, load,
expected verdict, SLO, `created_from` (result id), and the simulation banner as a comment.

---

## 10. Repository layout
```
stormfinder/                  # repo root
  CLAUDE.md
  README.md
  tasks.py
  stormfinder.yaml
  docker-compose.yml
  .env.example  .gitignore  .gitattributes
  demopay/
    common/                   # shared OTel setup, banner, logging with redaction
    gateway/ auth/ payments/ fx/ ledger/   # each: app.py, Dockerfile, requirements.txt
    seed.py
  load/
    payment.js                # k6 script
  stormfinder/                # Python package (Section 8.1)
  recipes/
  results/                    # git-ignored
  reports/                    # git-ignored, generated HTML
  tests/
    unit/
    integration/
  docs/
    architecture.md  weak-spots.md  versions.md  progress.md  evaluation.md
```

---

## 11. Testing strategy
- **Unit tests (fast, no Docker):** safety allow-list refusal; config validation; catalogue enumeration;
  oracle maths; ddmin returns a 1-minimal set with a fake test function; GraphPairwise ranks a known
  redundancy-cut pair first on a hand-made graph; recipe round-trip; log redaction.
- **Simulated runner:** a `FakeRunner` with a known set of failing pairs, so the planner and minimiser
  can be tested end to end in milliseconds.
- **Integration tests (Docker, slower):** the stack comes up healthy; each injector applies and reverts
  cleanly; reset leaves zero toxics and both fx replicas running; one real experiment produces a valid
  JSON result.
- Tools: pytest and ruff. `python tasks.py test` runs unit tests; `python tasks.py test --integration`
  adds the rest.

---

## 12. Day plan and exit criteria

| Day | Build | Exit criteria |
| --- | --- | --- |
| 1 | Repo skeleton, five DemoPay services, compose file with labels and 127.0.0.1 ports, OpenTelemetry to Jaeger, Toxiproxy proxies (no toxics), seed data, k6 script, SLO checker, `tasks.py` (setup, seed, up, down, reset, load, slo), README with banner and disclaimer | `up`, `load`, `slo` pass 3 times in a row; Jaeger shows the full trace; `GET /` shows the banner |
| 2 | Safety module, fault injectors, runner with the Section 7 protocol, weak spots WS1–WS3 with flags, single-fault baseline, A/A check | Baseline all PASS; each weak spot reproduced by its pair; zero A/A false alarms; `docs/weak-spots.md` written |
| 3 | Topology from Jaeger, RandomSearch, GraphPairwise, minimiser, CLI | Graph search finds at least 2 of 3 weak spots within 30 experiments; minimiser returns the documented pairs |
| 4 | HTML report, recipe export and rerun, fix demo, `demo` task, evaluation (graph vs random over 3 random seeds), README results and limitations, secret scan | Definition of done (Section 13) met |

If behind schedule, cut in this order: report polish, then minimiser level search, then GraphPairwise
(fall back to catalogue-ordered pairwise). Never cut safety, reset or the oracle.

---

## 13. Definition of done (Lite)
- `python tasks.py demo` works from a clean clone on Windows with Docker Desktop.
- Single-fault baseline: all PASS. A/A check: zero false alarms.
- Graph search finds at least 2 of 3 weak spots within a 30-experiment budget, and reaches its first
  finding in fewer experiments than random search (median over 3 random seeds).
- Minimiser output matches `docs/weak-spots.md` for each finding.
- No unconfirmed finding is reported.
- Unit and integration tests pass; ruff is clean; gitleaks is clean.
- README and every report show the banner and the exact disclaimer.
- `docs/evaluation.md` has the results table and honest notes on any missed target.

---

## 14. Report contents (static HTML, fully offline)
- Banner and disclaimer at the top.
- Dependency graph as inline SVG generated in Python (no CDN, no external JavaScript), with the failure
  path highlighted.
- Single-fault baseline table: atom, p95, error rate, margin, verdict.
- Findings: minimal fault set, lowest levels, ranking reasons, run metrics, link to the recipe.
- Graph vs random comparison: experiments to the first finding, weak spots found within budget.
- Limitations (Section 16).

---

## 15. Non-goals for Lite
Kubernetes, Chaos Mesh, Neo4j, a web application UI, live dashboards, LLM or AI features, cloud
deployment, authentication beyond the fake token check, persistence beyond memory, multiple journeys.

---

## 16. Honest limitations (put these in the README)
- A small lab system, not a production environment. Results demonstrate the method, not real-world
  coverage.
- Packet loss is simulated with dropped connections.
- Three planted weak spots; real systems have unknown ones.
- Simple statistics (2 of 3 runs). Stronger statistics are a planned upgrade.

---

## 17. Upgrade roadmap (after Lite, in order)
1. Triples and Bayesian search on SLO margin (Optuna).
2. Bootstrap confidence intervals in the oracle; a larger A/A calibration.
3. Explainer: critical-path diff between passing and failing traces. (Root-cause attribution by
   counterfactual fixes and recipe verification as regression tests were added after Lite.)
4. Kubernetes (kind) with Chaos Mesh; the OpenTelemetry Demo as a second target.
5. Parallel experiments in isolated namespaces; a 10-weak-spot benchmark.
6. A simple web UI.
Each upgrade replaces an implementation behind an existing interface.

---

## 18. Code and git standards
- Python 3.11+ syntax, type hints everywhere, dataclasses for records, `logging` instead of `print` in
  services.
- ruff for lint and format. Small modules. Docstrings on public functions.
- No new dependency without asking. Prefer the standard library.
- Commit after each working step with clear messages (`feat:`, `fix:`, `test:`, `docs:`).
- Never commit `.env`, `results/`, `reports/` or `.venv/`.

---

## 19. How to work in this repo (instructions for Claude Code)
1. Before each task, restate the goal, list the files you will create or change, and show a short plan.
   Wait for approval.
2. Build in small steps. Run the relevant tests after each step and show the results.
3. Never weaken or bypass Section 2. If a request would, stop and say so.
4. Ask before adding dependencies, publishing ports, or touching any network outside Docker.
5. Prefer the simplest thing that meets the exit criteria. Do not build non-goals.
6. At the end of each day, run tests, update `docs/progress.md` (done, next, open issues) and suggest a
   commit message.
7. If an experiment result looks wrong, check the environment (reset, health, steady state) before
   changing code. Never tune the oracle or the SLO to make a demo pass.

---

## 20. Glossary
- **SLO:** a target for a service; here p95 < 300 ms and errors < 1% for "make a payment".
- **p95:** the latency that 95% of requests are faster than.
- **Fault atom:** one fault of one kind on one target at one level.
- **Fault set:** a combination of atoms applied together in one experiment.
- **Margin:** how far a run is from breaching the SLO; negative means a breach.
- **ddmin:** delta debugging, an algorithm that shrinks a failing input to a minimal failing subset.
- **Redundancy group:** replicas that can stand in for each other (fx-1, fx-2).
- **Toxic:** a Toxiproxy rule that disturbs a connection (latency, reset).
- **DemoCredits (DC):** the fictional currency used only in this simulation.
