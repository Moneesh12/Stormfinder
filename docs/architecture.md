# Architecture

SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS

DemoPay is a fictional software reliability simulation created for educational and engineering research
purposes. It does not process real payments, connect to financial institutions or represent a real
banking service.

## System under test: DemoPay

```
k6 (synthetic clients) -> gateway -> auth
                                  -> payments -> [toxiproxy fx1]    -> fx-1
                                              -> [toxiproxy fx2]    -> fx-2
                                              -> [toxiproxy ledger] -> ledger
```

One journey is measured: `POST /payments` on the gateway. The SLO (the oracle) is p95 < 300 ms and
error rate < 1% over a 20 s measured window after a 5 s warm-up. Everything runs in Docker Compose on a
private network; only the gateway (8080), Jaeger (16686) and the Toxiproxy API (8474) are published,
and only on `127.0.0.1`.

## StormFinder

```
Jaeger deps API --> topology --> planner (graph | random) --> search loop --> runner --> oracle
                                    ^                            |            |          |
                                    |                            |            v          v
                              fault catalogue                    |        faults/*   results/*.json
                                                                 v
                                   minimizer (ddmin + level lowering, every probe a real experiment)
                                                                 |
                              evaluation (ground truth, evaluation only)   export (recipe YAML)
                                                                 |                |
                                              report (offline HTML) <-------------+--> rerun (+ fix flag)
```

| Module | Role |
| --- | --- |
| `config.py`, `stormfinder.yaml` | Targets, levels, budgets, SLO. Validated; the SLO cannot be edited. |
| `safety.py` | Allow-list plus Docker label check. Any other target raises `TargetNotAllowedError`. |
| `faults/` | `FaultInjector` protocol; `DockerStop`, `ToxiproxyLatency`, `ToxiproxyConnFault`, `PoolLimit`. |
| `environment.py`, `load.py` | Local Docker/Toxiproxy helpers, `reset`, the k6 container. |
| `runner.py` | Section 7 protocol: reset, steady state, apply, k6, revert and reset in `finally`. |
| `oracle.py` | Verdict from up to 3 runs (2 of 3 breach = FAIL, early stop). |
| `topology.py` | `networkx` graph from Jaeger dependencies/traces; journey path, redundancy, fan-in. |
| `planner/` | `RandomSearch(seed)` and `GraphPairwise` (scores with human-readable reasons). |
| `search.py` | Budgeted loop; every FAIL confirmed with 3 more runs; resumable via the result cache. |
| `minimizer.py` | ddmin, then lowest failing levels, then confirmation with back-off. |
| `evaluation.py` | Compares searches with `docs/ground-truth.yaml`. Never imported by planner or search code. |
| `export.py`, `fixes.py` | Recipe YAML; switching one or more weak spots' fix flags on (one local container) and restoring it. |
| `report/` | One static HTML file with an inline SVG graph: no CDN, no JavaScript. |
| `attribution.py` | Counterfactual root cause: re-run a failure with each fix flag on; smallest curing set of fixes. |
| `verify.py` | Recipes as regression tests: reproduce and fix-cures cases, JUnit XML. |
| `cli.py` | `topology`, `baseline`, `search`, `minimize`, `evaluate`, `attribute`, `export`, `report`, `rerun`, `verify`. |

The planner reads only the topology and `stormfinder.yaml`. A unit test fails if planner, search or
topology code mentions the ground truth.

## Why results can be trusted (and where they cannot)

- Each experiment resets the stack first and runs a no-fault steady-state check; an unhealthy
  environment gives `INVALID`, never a finding.
- A failure is only reported after 3 further runs confirm it.
- The SLO and oracle are never tuned to make a demo pass.
- A fix run is stored with `extra.fix` so it is never reused as a measurement of the flawed system.
