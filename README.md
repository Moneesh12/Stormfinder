# StormFinder Lite

**SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS**

DemoPay is a fictional software reliability simulation created for educational and engineering
research purposes. It does not process real payments, connect to financial institutions or represent
a real banking service.

## What it is

Real outages often need several ordinary conditions at once, each harmless alone. Chaos testing that
injects one fault at a time never tries the dangerous combination, and trying every combination by hand
is too slow (about 1.5 minutes per experiment).

StormFinder Lite searches fault *combinations* (a stopped replica, added latency, dropped connections,
extra load) against **DemoPay**, a fictional local payment simulation. It uses the service dependency
graph to try the most suspicious combinations first, judges each experiment against an SLO with repeated
runs, shrinks every failure to the smallest faults and lowest levels that still break the SLO, explains
it on a dependency graph in an offline HTML report, and saves it as a recipe that can be re-run, with and
without the fix.

The SLO for "make a payment" is **p95 < 300 ms and error rate < 1%** (measured by k6 at the gateway).

## Architecture

```
k6 -> gateway -> auth
              -> payments -> [toxiproxy fx1]    -> fx-1
                          -> [toxiproxy fx2]    -> fx-2
                          -> [toxiproxy ledger] -> ledger
```

```
Jaeger deps API -> topology -> planner (graph | random) -> search -> runner -> oracle -> results/*.json
                                                             minimizer (ddmin + level lowering)
                                           report (HTML)  <-  recipes (YAML)  ->  rerun (+ fix flag)
```

See `docs/architecture.md` for the module table. All users, account IDs (`ACC-TEST-xxxxxx`),
transaction IDs (`TXN-SIM-<uuid>`) and amounts (DemoCredits, DC) are synthetic. No secrets are committed;
configuration comes from `.env` (git-ignored, template in `.env.example`).

## How to run

Requirements: Windows, macOS or Linux with Docker Desktop (Compose v2) and Python 3.11+. Everything runs
locally; the only network access is pulling pinned Docker images and Python packages during setup. Local
endpoints are bound to `127.0.0.1` only: gateway `:8080`, Jaeger `:16686`, Toxiproxy API `:8474`.

```
python tasks.py setup       # .env (random admin token), .venv, dev dependencies, seed data
python tasks.py up          # build and start DemoPay, Jaeger and Toxiproxy
python tasks.py demo        # the whole story (below); first run from a clean clone takes hours
python tasks.py test        # unit tests;  --integration adds the Docker tests
python tasks.py lint        # ruff
python tasks.py scan        # gitleaks secret scan (Docker container)
python tasks.py down
```

`python tasks.py demo` = up, single-fault baseline (cached results are reused), graph search (budget 30),
minimise every finding, write the report, rerun a saved recipe (it fails the SLO), switch the weak
spot's fix flag on and rerun (it passes), reset.

Individual steps:

```
python tasks.py baseline --resume                                  # every single fault alone
python tasks.py search --strategy graph --budget 30                # or --strategy random --seed 1
python tasks.py minimize <search-id> --resume
python tasks.py report <search-id>                                 # reports/<search-id>.html
python tasks.py export <search-id>                                 # recipes/*.yaml
python tasks.py rerun recipes/ws1-failover-capacity.yaml           # expected: FAIL
python tasks.py rerun recipes/ws1-failover-capacity.yaml --fix     # expected: PASS
python tasks.py attribute search-20261128-001-graph                # which fix cures each failure
python tasks.py verify recipes                                     # recipes as regression tests (JUnit XML)
python tasks.py evaluate --markdown                                # graph vs random table
python tasks.py reset                                              # restore everything
```

`reset` restores both fx replicas, removes all Toxiproxy toxics, resets the ledger pool and the
weak-spot flags. The runner calls it before and after every experiment, in a `finally` block, and on
Ctrl+C. StormFinder only targets the names in `stormfinder.yaml` (`allowed_targets`) on containers
carrying the label `stormfinder.target=demopay`; anything else raises `TargetNotAllowedError`.

## Results

Measured on one machine (Docker Desktop), 2026-11-28/29. Details and honest notes: `docs/evaluation.md`.

- **Single-fault baseline:** all 20 atoms pass the SLO alone (lowest margin 0.147).
- **A/A check:** 0 false alarms in 5 no-fault runs (Day 2, `docs/weak-spots.md`).
- **Search budget:** 30 experiments per search; every reported failure is confirmed with 3 more runs.

| Search | First finding (experiment) | Confirmed findings | Documented weak spots found (experiment) |
| --- | ---: | ---: | --- |
| Graph-guided | **2** | 15 | WS1 (#2), WS2 (#14), flaky WS3 pair (#13) |
| Random, seed 1 | 4 | 6 | WS3 (#8), WS2 (#18), WS1 (#24) |
| Random, seed 2 | 1 | 5 | WS2 (#1), WS1 (#23) |
| Random, seed 3 | 9 | 6 | WS2 (#22) |

Median experiments to the first finding: **graph 2, random 4** (seeds 1, 2, 3). Graph search finds 2 of
the 3 weak spots reliably within 30 experiments; it does not reach WS3's reliable pair, which its
scoring ranks too low. The lead is modest and rests on a single graph search; random seed 2 was lucky.

Minimised findings: WS1 `{stop fx-X, latency on the other replica}` and WS2 `{latency on an fx hop,
load 2.0}`, both down to 50 ms of added latency. The searches also confirmed pairs that are not planted
weak spots (for example a stopped replica plus 2x load, and two slow hops adding up past 300 ms).

**Fix demo (counterfactual reruns):** each recipe fails the SLO, then passes with the right fix flag on.

| Recipe | Without the fix | With the fix |
| --- | --- | --- |
| `ws1-failover-capacity` (stop fx-1 + latency fx2 50 ms) | FAIL, p95 1075 ms, 99% errors | PASS, p95 173 ms (`WS1_FAILOVER_CAPACITY=off`) |
| `ws2-retry-storm` (latency fx1 50 ms + 2x load) | FAIL, p95 1054 ms, 50% errors | PASS, p95 158 ms (`WS1_FAILOVER_CAPACITY=off`) |

**Root-cause attribution:** `stormfinder attribute` turns each fix flag on, one at a time, and reports
which one cures a failure. On the seven graph-search findings it blamed WS1 for six and WS3 for one; both
WS2 pairs were cured by the WS1 fix, matching the manual diagnosis. Two slow hops (fx and ledger, 125 ms
each) were cured by nothing, because they simply use up the latency budget. One pair (latency fx1 100 +
dropped connections on fx2) was inconclusive: its outcome depended on container state
(`docs/evaluation.md`).

Testing the fixes exposed a design finding: the WS2 recipe is cured by the *pool-size* fix, not by
WS2's own backoff fix (see Limitations).

## Limitations

- A small lab system, not a production environment. Results demonstrate the method, not real-world
  coverage.
- Packet loss is simulated: Toxiproxy has no true packet-loss toxic, so a share of connections is cut
  mid-request instead.
- Three planted weak spots; real systems have unknown ones.
- The planted "retry storm" (WS2) is not independent. With the fault levels in the catalogue (at most
  125 ms against a 250 ms timeout) calls only time out once the fx client pool is full, so the WS2 pair
  fails through pool saturation (the WS1 flaw) and immediate retries only amplify it. Evidence:
  `WS2_RETRY_STORM=off` alone still fails (p95 595 ms, 20% errors); `WS1_FAILOVER_CAPACITY=off` alone
  passes at 50 ms and at 125 ms (p95 166 and 231 ms); both off passes (p95 179 and 198 ms). Making WS2
  independently reachable would need a redesign and full recalibration; not done.
- WS3 has no verified fix recipe yet.
- Simple statistics (2 of 3 runs, then 3 confirmation runs). Stronger statistics are a planned upgrade.
- This project makes no claim of regulatory compliance, certification or production readiness.

## Roadmap

Each upgrade replaces an implementation behind an existing interface.

1. Triples and Bayesian search on SLO margin (Optuna).
2. Bootstrap confidence intervals in the oracle; a larger A/A calibration.
3. Explainer: critical-path diff between passing and failing traces.
4. Kubernetes (kind) with Chaos Mesh; the OpenTelemetry Demo as a second target.
5. Parallel experiments in isolated namespaces; a 10-weak-spot benchmark.
6. A simple web UI.
