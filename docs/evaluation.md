# Evaluation: graph-guided vs random search

SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS

DemoPay is a fictional software reliability simulation created for educational and engineering research
purposes. It does not process real payments, connect to financial institutions or represent a real
banking service.

All numbers come from real experiments on one machine (Docker Desktop, 2026-11-28). Each search has a
budget of 30 experiments; every failure it reports was confirmed with 3 further runs (not counted in the
budget). A "finding" is a confirmed SLO breach (p95 ≥ 300 ms or error rate ≥ 1%). A documented weak spot
is matched by fault kind and target, not by level (see "Notes"). Ground truth is `docs/weak-spots.md`
(machine-readable copy `docs/ground-truth.yaml`); the planner never reads it.

## Results

| Search | Strategy | Seed | Experiments | First finding | Findings | Unplanned | Documented weak spots (experiment of first hit) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| search-20261128-001-graph | graph | - | 30 | 2 | 15 | 2 | WS1 (#2), WS2 (#14) + flaky WS3 (#13) |
| search-20261128-003-random | random | 1 | 30 | 4 | 6 | 2 | WS1 (#24), WS2 (#18), WS3 (#8) |
| search-20261128-006-random | random | 2 | 30 | 1 | 5 | 2 | WS1 (#23), WS2 (#1) |
| search-20261128-007-random | random | 3 | 30 | 9 | 6 | 4 | WS2 (#22) |
| search-20261128-002-random | random | 42 | 30 | 9 | 6 | 1 | WS1 (#10), WS2 (#9) + flaky WS3 (#27) |

- **Median experiments to first finding:** graph **2**, random **4** (seeds 1, 2, 3, as specified).
  Including the extra seed 42 the random median is 6.5. Graph search needed fewer experiments, but the
  margin is modest and rests on one graph search against three random seeds (see "Honest notes").
- **Weak spots within 30 experiments:** graph search found 2 of 3 reliably (WS1, WS2) plus the flaky WS3
  pair. Random search found 3, 2 and 1 of 3 on seeds 1, 2 and 3.
- "Flaky WS3" is `{conn_fault(ledger,10%), load 2.0}`, about 50% reproducible by design; it is reported
  but not counted as a reliable match. The reliable WS3 pair is `{pool_limit(ledger), conn_fault(ledger,
  10%)}`.
- "Unplanned" counts confirmed findings that match no documented weak spot (listed below).

## Minimised findings (graph search, every one confirmed)

| Weak spot | Minimal set | Lowest confirmed levels | Documented |
| --- | --- | --- | --- |
| WS1 (both mirrors) | stop fx-X + latency on the other replica's hop | latency 50 ms | ≥ 100 ms (50 ms was not tested in calibration) |
| WS2 | latency fx1/fx2 + load | latency 50 ms + load 2.0 | ≥ 50 ms + load 2.0 |
| WS3, flaky pair | conn_fault(ledger,10%) + load 2.0 | same | flaky pattern, about 50% |

`latency(fx2,50) + load 1.5` failed one probe but did not hold up in the 3-run confirmation, so it is
reported as borderline, not as a finding. The minimiser output matches `docs/weak-spots.md` in shape for
every reliable weak spot it reached.

## Findings that match no documented weak spot

All were confirmed (≥ 2 of 3 further runs breach) and every fault in them passes alone.

| Pair | p95 / error rate | Likely explanation |
| --- | --- | --- |
| `stop_replica(fx-X) + load 2.0` | about 1045 ms / 98% | One replica's 2-slot client pool cannot carry 40 req/s. The same flaw as WS1, reached through load instead of latency. |
| `latency(fx1,100–125) + conn_fault(fx2,5–10%)` | about 1045 ms / 44–54% | Dropped connections fail over onto the slow replica, much like the "failover onto the same gateway" in the Microsoft 365 outage. |
| `latency(fx,100–125) + load 1.5` | about 1050 ms / 50% | WS2 at a load level calibration did not test. |
| `latency(fx,100–125) + latency(ledger,50–125)` | 304–378 ms / 0% | Two slow hops add up on top of a healthy p95 of about 110 ms. A plain latency-budget breach, not a design flaw. The 304 ms case is marginal. |

I did not add these to the ground truth: CLAUDE.md forbids tuning from search results. The first three
look like the planted flaws (small pool, retries) seen through other faults; attributing them with a
fix-flag run (as done for the two recipes below) is future work.

## Fix demonstration (recipes)

Each recipe is re-run with `python tasks.py rerun <recipe>` and then with `--fix`:

| Recipe | Without the fix | With the fix flag off |
| --- | --- | --- |
| `ws1-failover-capacity` (stop fx-1 + latency fx2 50 ms) | **FAIL**: p95 1075 ms, errors 99.4% | **PASS**: p95 173 ms, errors 0%, margin 0.42 (`WS1_FAILOVER_CAPACITY=off`) |
| `ws2-retry-storm` (latency fx1 50 ms + load 2.0) | **FAIL**: p95 1054 ms, errors 49.5% | **PASS**: p95 158 ms, errors 0%, margin 0.47 (`WS1_FAILOVER_CAPACITY=off`) |

### Diagnosis: the WS2 pair is cured by the pool fix, not the retry fix

First attempt: with only `WS2_RETRY_STORM=off` the WS2 recipe still failed. Counterfactual reruns of the
same pair (latency fx1 50 ms + load 2.0, `python tasks.py experiment`, temporary container settings,
all restored afterwards):

| Flags set to "off" | Result |
| --- | --- |
| none | FAIL (p95 about 1050 ms) |
| `WS2_RETRY_STORM` only (backoff, jitter, retry budget) | **FAIL**: p95 595 ms, 20% errors |
| `WS1_FAILOVER_CAPACITY` only (fx pool 2 → 10) | **PASS**: p95 166 ms |
| both | **PASS**: p95 198 and 179 ms (two runs) |
| `WS1_FAILOVER_CAPACITY` only, at latency 125 ms + 2x load | **PASS**: p95 231 ms |

Mechanism: at 2x load a replica carries about 20 calls/s; extra latency keeps each call open longer, so
the 2-slot pool fills and calls queue. Queueing pushes calls past the 250 ms timeout, and only then do
immediate retries amplify the load. With the catalogue's levels (at most 125 ms against a 250 ms timeout)
calls cannot time out unless the pool is full, so the retry flaw has no independent failing condition.
The WS2 pair is therefore a pool-capacity failure under load; retries make it worse. Making the retry storm
independently reachable would mean changing the weak spot (for example the timeout) and recalibrating
everything, which I did not do because it would look like tuning to the results (CLAUDE.md Section 5).

An earlier version of this file claimed the WS2 recipe still failed with both flags off (p95 627 ms). Two
clean reruns pass, so that claim was wrong; that one run most likely ran while the ledger was close to its
memory limit (the OOM problem fixed above). The recipe's `fix` is now `WS1_FAILOVER_CAPACITY=off`.

## Root-cause attribution (counterfactual fixes)

`stormfinder attribute` re-runs each confirmed failure with each fix flag on, one at a time (pairs only
if no single fix cures it). It reads no ground truth; it only toggles the flags DemoPay exposes.

| Failing set | WS1 fix | WS2 fix | WS3 fix | Root cause found |
| --- | --- | --- | --- | --- |
| stop fx-1 + latency fx2 50 | PASS (183 ms) | FAIL | FAIL | WS1 |
| stop fx-2 + latency fx1 50 | PASS (180 ms) | FAIL | FAIL | WS1 |
| latency fx1 50 + load 2.0 | PASS (158 ms) | FAIL | FAIL | WS1 (not WS2) |
| latency fx2 50 + load 2.0 | PASS (188 ms) | FAIL | FAIL | WS1 (not WS2) |
| stop fx-1 + load 2.0 | PASS (184 ms) | FAIL | FAIL | WS1 (unplanned pair) |
| stop fx-2 + load 2.0 | PASS (129 ms) | FAIL | FAIL | WS1 (unplanned pair) |
| conn_fault ledger 10 + load 2.0 | FAIL | FAIL | PASS (125 ms) | WS3 |
| latency fx1 125 + latency ledger 125 | FAIL | FAIL | FAIL | none: pairs of fixes fail too |

- The method independently reproduced the manual WS2 diagnosis: both WS2 pairs are cured by WS1.
- The two unplanned stopped-replica pairs have the same cause as WS1 (one replica cannot carry the load).
- Two slow hops fail with every fix on, so attribution reports "no planted flaw": the 300 ms budget is
  used up by added latency alone (p95 353-365 ms, no errors).
- **Inconclusive:** latency fx1 100 + conn_fault fx2 10 failed hard when found (p95 1040 ms, 44% errors,
  confirmed) and was "cured" by all three fixes, including the unrelated WS3. A control then passed it
  twice with nothing recreated (p95 250-257 ms) and failed it again right after recreating payments and
  ledger with default flags (p95 1041 ms). So its outcome depends on container state, and attribution
  cannot say why. It is reported as unresolved and not added to the ground truth.

## Recipes as regression tests

`stormfinder verify recipes/` re-runs every recipe (must still give its expected verdict, and must
pass with its fix on), writes JUnit XML (`results/verify.xml`) and exits 1 on any unexpected verdict.

## Honest notes

- **Small sample.** Graph search is deterministic, so it ran once. Random search ran on seeds 1, 2, 3 (and
  42). With 30 experiments out of 176 pairs and many failing pairs, a lucky random search can find a failure
  at experiment 1 (seed 2). The median favours graph search, but this is not a statistical proof.
- **Repeats cost budget.** Graph search spends its first 10 experiments on WS1 variants (replica stop plus
  125, 100 and 50 ms latency on both mirrors) and reaches WS2 only at experiment 14. Ties go to higher
  levels, so near-duplicate pairs rank together. Diversifying by (kind, target) shape is an obvious
  improvement; I did not make it, to avoid tuning on these results.
- **WS3's reliable pair was not found by graph search.** It scores +2 (no redundancy cut, no load), so it
  ranks below position 30. This was predicted before the run. Random seed 1 happened to hit it at #8.
- **The fan-in rule never fires on DemoPay.** Every service has one caller, so the "+1 highest fan-in"
  rule only breaks ties.
- **Environment.** Experiments are about 1.7 minutes each. The ledger container was OOM-killed once after
  about 10 hours of accumulated test data (an environment fault, not a finding); `reset` now restarts it
  after 100,000 writes. Seeds 2 and 3 were rerun after that fix, reusing identical cached experiments.
- **Cached experiments** (identical fault set, same configuration) count as one experiment of the budget
  but are not re-run, so strategies share measurements.
