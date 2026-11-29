# Demo script (about 5 minutes)

SIMULATION ONLY — NO REAL FINANCIAL TRANSACTIONS

DemoPay is a fictional software reliability simulation created for educational and engineering research
purposes. It does not process real payments, connect to financial institutions or represent a real
banking service.

Timings were measured on the author's machine (2026-11-29) with cached results. A search from scratch
takes hours, so the demo replays it. Recipe reruns are real experiments and cannot be shortened.

| Time | Step | Command or action | Measured |
| --- | --- | --- | --- |
| 0:00 | Say the problem: faults that are harmless alone can break an SLO together | none | 30 s |
| 0:30 | Start DemoPay, show the banner | `python tasks.py up` | 8 s |
| 0:45 | Show a trace in Jaeger (gateway to auth, payments, fx, ledger) | http://127.0.0.1:16686 | 30 s |
| 1:15 | Baseline: every single fault passes | `python tasks.py baseline --resume` | under 1 s (cached) |
| 1:30 | Replay the graph search: first finding at experiment 2, with reasons | `python tasks.py search --strategy graph --budget 30` | 1 s (cached) |
| 2:00 | Start the failing rerun, then talk over the report while it runs | `python tasks.py rerun recipes/ws1-failover-capacity.yaml` | 100-120 s |
| 2:00 | Open the report: graph with failure path, minimal set, root-cause table, graph vs random | `reports/search-20261129-003-graph.html` | talk for 2 min |
| 4:00 | Turn the fix on and rerun: it passes | `python tasks.py rerun recipes/ws1-failover-capacity.yaml --fix` | 120-140 s |
| 4:00 | While it runs: root-cause attribution and `verify` (recipes as CI tests) | talk | 2 min |
| 6:00 | Close: honest limits (three planted weak spots, small sample) | none | 30 s |

Real total: about 6 minutes, because the two recipe reruns take about 4 minutes. Talking over them is
what keeps it near 5.

## Backup: pre-record these two steps
1. **The failing rerun and the fix rerun** (steps at 2:00 and 4:00). They are the only slow, live
   experiments, and a stray container hiccup would stall the demo. Record both in one take
   (`python tasks.py rerun ...` then `... --fix`, about 4 minutes) and cut the waiting.
2. Everything else is cached or instant, so it is safe to run live.

## Before you start
- `python tasks.py reset` so the stack is clean, then `python tasks.py up`.
- Open Jaeger and the report in browser tabs first.
- Do not run anything else during a rerun; the stack is shared.
