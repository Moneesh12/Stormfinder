"""StormFinder command line (stdlib argparse). SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS.

python -m stormfinder topology [--refresh]
python -m stormfinder baseline [--resume]
python -m stormfinder search --strategy graph|random --budget 30 --seed 42 [--no-cache]
python -m stormfinder minimize <result-id | search-id>
python -m stormfinder evaluate <search-id> [<search-id> ...]
python -m stormfinder report <search-id>      (Day 4)
python -m stormfinder rerun <recipe.yaml>     (Day 4)
"""

from __future__ import annotations

import argparse
import json
import sys

from demopay.common.banner import BANNER, DISCLAIMER
from stormfinder import results
from stormfinder.config import load_config
from stormfinder.faults.base import FaultAtom, FaultSet
from stormfinder.faults.catalogue import build_atoms
from stormfinder.models import FAIL, PASS


def _fmt(v, spec: str) -> str:
    return "-" if v is None else format(v, spec)


def _label(faults: list[dict]) -> str:
    return FaultSet.of(FaultAtom.from_dict(f) for f in faults).label()


def print_result(r) -> None:
    conf = " confirmed" if r.confirmed else ""
    print(
        f"  {r.id}  {r.verdict:<7}{conf:<10} p95={_fmt(r.p95_ms, '.1f'):>6} ms  "
        f"err={_fmt(r.error_rate, '.4f')}  margin={_fmt(r.margin, '.3f'):>7}  {_label(r.faults)}",
        flush=True,
    )


# ---------------------------------------------------------------------- commands


def cmd_topology(args) -> int:
    from stormfinder.topology import discover, load_or_discover

    cfg = load_config()
    topo = discover(cfg) if args.refresh else load_or_discover(cfg)
    print("\n".join(topo.describe()))
    return 0


def cmd_baseline(args) -> int:
    from stormfinder.runner import Runner

    runner = Runner()
    atoms = build_atoms(runner.config)
    outcomes = []
    for i, atom in enumerate(atoms, 1):
        fs = FaultSet.of([atom])
        print(f"[{i}/{len(atoms)}] {fs.label()}", flush=True)
        cached = results.find_cached(fs, runner.config.config_hash) if args.resume else None
        r = cached or runner.run(fs, strategy="baseline")
        print_result(r)
        outcomes.append(r)
    bad = [r for r in outcomes if r.verdict != PASS or (r.margin or 0) < 0.10]
    print(f"\nbaseline: {len(outcomes) - len(bad)}/{len(outcomes)} atoms PASS with margin >= 0.10")
    return 1 if bad else 0


def make_strategy(name: str, seed: int):
    from stormfinder.planner import GraphPairwise, RandomSearch
    from stormfinder.topology import load_or_discover

    cfg = load_config()
    atoms = build_atoms(cfg)
    if name == "graph":
        return GraphPairwise(atoms, load_or_discover(cfg), cfg)
    if name == "random":
        return RandomSearch(atoms, seed)
    raise SystemExit(f"unknown strategy {name!r}")


def cmd_search(args) -> int:
    from stormfinder.runner import Runner
    from stormfinder.search import run_search

    runner = Runner()
    strategy = make_strategy(args.strategy, args.seed)

    def show(step) -> None:
        tag = "FINDING" if step.verdict == FAIL and step.confirmed else step.verdict
        reused = " (reused)" if step.reused else ""
        print(
            f"[{step.index:2d}/{args.budget}] {tag:<8} score={step.score:+.0f}  "
            f"{_label(step.faults)}{reused}",
            flush=True,
        )
        if step.verdict == FAIL:
            print(f"       why: {'; '.join(step.reasons)}", flush=True)

    print(f"search: strategy={args.strategy} budget={args.budget} seed={args.seed}", flush=True)
    record = run_search(
        strategy,
        runner,
        args.budget,
        runner.config.config_hash,
        seed=args.seed,
        use_cache=not args.no_cache,
        on_step=show,
    )
    print(
        f"\n{record.id}: {len(record.findings)} confirmed findings in {len(record.steps)} "
        f"experiments; first finding at experiment {record.first_finding_index}"
    )
    return 0


def cmd_minimize(args) -> int:
    from stormfinder.evaluation import classify
    from stormfinder.minimizer import Prober, minimise
    from stormfinder.planner.base import fault_key
    from stormfinder.runner import Runner
    from stormfinder.search import load_search

    runner = Runner()
    cfg = runner.config
    by_id = {r.id: r for r in results.load_all()}
    if args.target.startswith("search-"):
        record = load_search(args.target)
        sources = [by_id[s.result_id] for s in record.findings if s.confirmed]
        from_search = True
    else:
        sources = [by_id[args.target]]
        from_search = bool(sources[0].confirmed)
    unique = unique_shapes(sources, cfg.catalogue)
    print(f"{len(sources)} findings, {len(unique)} distinct fault shapes to minimise", flush=True)

    path = results.RESULTS_DIR / f"min-{args.target}.json"
    out = json.loads(path.read_text(encoding="utf-8")) if path.exists() and args.resume else []
    done = {fault_key(o["original"]) for o in out}
    prober = Prober(runner, cfg.config_hash)
    for i, src in enumerate(unique, 1):
        print(f"[{i}/{len(unique)}] minimising {src.id}: {_label(src.faults)}", flush=True)
        if fault_key(src.faults) in done:
            print("   already minimised (resumed)", flush=True)
            continue
        m = minimise(src, prober, cfg.catalogue, source_confirmed=from_search)
        ws, reliable = classify(m.minimal, shape_only=True)
        match = f"{ws}{'' if reliable else ' (flaky pattern)'}" if ws else "not a planted weak spot"
        borderline = "; ".join(_label(u) for u in m.unconfirmed_lower)
        print(
            f"   minimal: {_label(m.minimal)}   lowest confirmed levels: {_label(m.lowest_levels)}"
            f"   confirmed={m.confirmed}   shape: {match}   probes={len(m.probes)}",
            flush=True,
        )
        if borderline:
            print(f"   borderline (failed a probe, not confirmed): {borderline}", flush=True)
        out.append({**m.to_dict(), "weak_spot": ws, "reliable_match": reliable})
        path.write_text(json.dumps(out, indent=2), encoding="utf-8")  # save after each one
    print(f"\nsaved {path.relative_to(results.RESULTS_DIR.parent)}")
    return 0


def _shape(faults: list[dict]) -> tuple:
    return tuple(sorted((f["kind"], f["target"]) for f in faults))


def _level_rank(f: dict, catalogue: dict) -> int:
    levels = [str(lv) for lv in catalogue.get(f["kind"], {}).get("levels", [])]
    return levels.index(str(f["level"])) if str(f["level"]) in levels else 0


def unique_shapes(sources: list, catalogue: dict) -> list:
    """One source per (kind, target) shape, the one with the highest levels.

    Level lowering then walks down from there, so lower-level findings of the same shape add no
    information and would only repeat experiments.
    """
    best: dict[tuple, object] = {}
    for src in sources:
        key = _shape(src.faults)
        rank = sorted((_level_rank(f, catalogue) for f in src.faults), reverse=True)
        if key not in best or rank > best[key][0]:
            best[key] = (rank, src)
    return [src for _, src in best.values()]


def cmd_evaluate(args) -> int:
    from stormfinder.evaluation import classify, load_ground_truth
    from stormfinder.search import load_search

    truth = load_ground_truth()
    print(
        f"{'search':<28} {'strategy':<8} {'exps':>4} {'1st find':>8} {'finds':>5} "
        f"{'unplanned':>9}  weak spots (experiment of first hit)"
    )
    for sid in args.searches:
        rec = load_search(sid)
        reliable, flaky, unplanned = {}, {}, 0
        for step in rec.findings:
            ws, ok = classify(step.faults, truth, shape_only=True)
            if ws is None:
                unplanned += 1
                continue
            bucket = reliable if ok else flaky
            bucket.setdefault(ws, step.index)
        found = ", ".join(f"{ws} (#{i})" for ws, i in sorted(reliable.items())) or "none"
        extra = {ws: i for ws, i in flaky.items() if ws not in reliable}
        if extra:
            found += " + flaky " + ", ".join(f"{ws} (#{i})" for ws, i in sorted(extra.items()))
        print(
            f"{rec.id:<28} {rec.strategy:<8} {len(rec.steps):>4} "
            f"{str(rec.first_finding_index):>8} {len(rec.findings):>5} {unplanned:>9}  {found}"
        )
    return 0


def cmd_later(args) -> int:
    print(f"`{args.command}` is part of Day 4 (HTML report, recipe export and rerun).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="stormfinder", description="StormFinder Lite (SIMULATION ONLY)"
    )
    sub = p.add_subparsers(dest="command", required=True)
    t = sub.add_parser("topology", help="show the service graph discovered from Jaeger")
    t.add_argument("--refresh", action="store_true", help="rediscover instead of using the cache")
    t.set_defaults(fn=cmd_topology)
    b = sub.add_parser("baseline", help="run every single fault atom")
    b.add_argument("--resume", action="store_true", help="reuse cached results")
    b.set_defaults(fn=cmd_baseline)
    s = sub.add_parser("search", help="search fault pairs within a budget")
    s.add_argument("--strategy", choices=["graph", "random"], default="graph")
    s.add_argument("--budget", type=int, default=30)
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--no-cache", action="store_true", help="never reuse earlier experiments")
    s.set_defaults(fn=cmd_search)
    m = sub.add_parser("minimize", help="minimise a finding or all findings of a search")
    m.add_argument("target", help="result id (exp-...) or search id (search-...)")
    m.add_argument("--resume", action="store_true", help="skip shapes already minimised")
    m.set_defaults(fn=cmd_minimize)
    e = sub.add_parser("evaluate", help="compare searches against the documented weak spots")
    e.add_argument("searches", nargs="+")
    e.set_defaults(fn=cmd_evaluate)
    for name in ("report", "rerun"):
        later = sub.add_parser(name, help="Day 4")
        later.add_argument("arg", nargs="?")
        later.set_defaults(fn=cmd_later)
    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(f"\n*** {BANNER} ***\n{DISCLAIMER}\n")
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except KeyboardInterrupt:
        print("\ninterrupted: faults were reverted and the environment reset", file=sys.stderr)
        return 130
