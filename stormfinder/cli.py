"""StormFinder command line (stdlib argparse). SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS.

python -m stormfinder topology [--refresh]
python -m stormfinder baseline [--resume]
python -m stormfinder search --strategy graph|random --budget 30 --seed 42 [--no-cache]
python -m stormfinder minimize <result-id | search-id>
python -m stormfinder evaluate [<search-id> ...] [--markdown]
python -m stormfinder attribute <search-id> | -f kind:target:level ... [--load 2.0]
python -m stormfinder export <search-id>      (writes recipes/*.yaml)
python -m stormfinder report <search-id>      (writes reports/<search-id>.html)
python -m stormfinder rerun <recipe.yaml> [--fix]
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


def _found_text(s) -> str:
    found = ", ".join(f"{ws} (#{i})" for ws, i in sorted(s.reliable.items())) or "none"
    if s.flaky:
        found += " + flaky " + ", ".join(f"{ws} (#{i})" for ws, i in sorted(s.flaky.items()))
    return found


def cmd_evaluate(args) -> int:
    from stormfinder.evaluation import collect_searches, median_first_finding, summarise
    from stormfinder.search import load_search

    cfg = load_config()
    records = (
        [load_search(sid) for sid in args.searches]
        if args.searches
        else collect_searches(results.RESULTS_DIR, cfg.config_hash, cfg.budget)
    )
    rows = [summarise(rec) for rec in records]
    if args.markdown:
        print("| Search | Strategy | Seed | Experiments | First finding | Findings | Unplanned | "
              "Documented weak spots (experiment of first hit) |")  # fmt: skip
        print("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
        for s in rows:
            print(
                f"| {s.id} | {s.strategy} | {'-' if s.strategy == 'graph' else s.seed} | "
                f"{s.experiments} | {s.first_finding or 'none'} | {s.findings} | {s.unplanned} | "
                f"{_found_text(s)} |"
            )
    else:
        print(
            f"{'search':<28} {'strategy':<8} {'seed':>4} {'exps':>4} {'1st find':>8} {'finds':>5} "
            f"{'unplanned':>9}  weak spots (experiment of first hit)"
        )
        for s in rows:
            seed = "-" if s.strategy == "graph" else s.seed
            print(
                f"{s.id:<28} {s.strategy:<8} {seed!s:>4} {s.experiments:>4} "
                f"{s.first_finding or 'none'!s:>8} {s.findings:>5} {s.unplanned:>9}  "
                f"{_found_text(s)}"
            )
    graph = [s for s in rows if s.strategy == "graph"]
    rand = [s for s in rows if s.strategy == "random" and s.seed in args.median_seeds]
    if graph and rand:
        print(
            f"\nmedian experiments to first finding: graph {median_first_finding(graph):g}, "
            f"random {median_first_finding(rand):g} (seeds {sorted(s.seed for s in rand)})"
        )
    return 0


def cmd_attribute(args) -> int:
    from stormfinder.attribution import (
        MECHANISM,
        Trial,
        attribute,
        load_attributions,
        save_attributions,
    )
    from stormfinder.fixes import fix_enabled
    from stormfinder.planner.base import fault_key
    from stormfinder.runner import Runner

    if args.search:
        path = results.RESULTS_DIR / f"min-{args.search}.json"
        if not path.exists():
            print(f"error: run `stormfinder minimize {args.search}` first", file=sys.stderr)
            return 1
        entries = [e for e in json.loads(path.read_text(encoding="utf-8")) if e["confirmed"]]
        sets = [FaultSet.of(FaultAtom.from_dict(f) for f in e["lowest_levels"]) for e in entries]
        out_name = f"attribution-{args.search}.json"
    elif args.fault:
        atoms = [FaultAtom.parse(f) for f in args.fault]
        if args.load != 1.0:
            atoms.append(FaultAtom("load", "journey", args.load))
        sets = [FaultSet.of(atoms)]
        out_name = "attribution-manual.json"
    else:
        print("error: give a search id or at least one -f kind:target:level", file=sys.stderr)
        return 1

    out_path = results.RESULTS_DIR / out_name
    done = load_attributions(out_path)
    seen = {fault_key(a.faults) for a in done}
    runner = Runner()
    print(f"{len(sets)} fault sets; each is re-run with every fix on, one at a time", flush=True)
    for i, fs in enumerate(sets, 1):
        print(f"[{i}/{len(sets)}] {fs.label()}", flush=True)
        if fault_key(fs) in seen:
            print("   already attributed (resumed)", flush=True)
            continue

        def show(t: Trial) -> None:
            print(
                f"   fix {'+'.join(t.fixes):<8} -> {t.verdict:<4} p95={_fmt(t.p95_ms, '.0f')} ms "
                f"err={_fmt(t.error_rate, '.4f')}",
                flush=True,
            )

        result = attribute(fs, runner, fix_enabled, on_trial=show)
        print(f"   root cause: {result.root_cause}", flush=True)
        done.append(result)
        seen.add(fault_key(fs))
        save_attributions(out_path, done)  # save after each fault set
    print(f"\nsaved {out_path.relative_to(results.RESULTS_DIR.parent)}")
    print("fixes: " + "; ".join(f"{ws} = {text}" for ws, text in MECHANISM.items()))
    return 0


def cmd_report(args) -> int:
    from stormfinder.report import ReportError, build_report

    try:
        path = build_report(args.search, load_config())
    except (ReportError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {path.relative_to(results.RESULTS_DIR.parent)} (open it in a browser; offline)")
    return 0


RECIPE_INFO = {
    "WS1": ("ws1-failover-capacity", "Failover onto a single replica exhausts its small "
            "client pool when that replica is also slow."),
    "WS2": ("ws2-retry-storm", "A slow replica under doubled load fills its small client pool; "
            "queueing causes timeouts and immediate retries make it worse."),
    "WS3": ("ws3-pool-leak", "Dropped connections leak ledger pool slots; a halved pool "
            "runs dry."),
}  # fmt: skip
FIX_FLAGS = {"WS1": "WS1_FAILOVER_CAPACITY", "WS2": "WS2_RETRY_STORM", "WS3": "WS3_POOL_LEAK"}
# Which flag makes each exported recipe PASS, shown by counterfactual reruns (docs/evaluation.md).
# The WS2 recipe is cured by the pool-size fix (WS1's flag): at 50 ms + 2x load the failing
# mechanism is pool saturation, and WS2's backoff flag alone still fails (p95 595 ms).
# WS3 has no verified fix yet, so its recipe carries none.
FIX_OF = {"WS1": "WS1", "WS2": "WS1"}


def cmd_export(args) -> int:
    from pathlib import Path

    from stormfinder.export import RECIPES_DIR, Recipe, write_recipe

    path = results.RESULTS_DIR / f"min-{args.search}.json"
    if not path.exists():
        print(f"error: run `stormfinder minimize {args.search}` first", file=sys.stderr)
        return 1
    out_dir = Path(args.out) if args.out else RECIPES_DIR
    seen: set[str] = set()
    for entry in json.loads(path.read_text(encoding="utf-8")):
        ws = entry.get("weak_spot")
        if not (ws and entry.get("reliable_match") and entry["confirmed"]) or ws in seen:
            continue
        seen.add(ws)
        name, text = RECIPE_INFO[ws]
        fs = FaultSet.of(FaultAtom.from_dict(f) for f in entry["lowest_levels"])
        recipe = Recipe.from_fault_set(
            name, text, fs, created_from=entry["source_id"],
            weak_spot=ws,
            fix={"weak_spot": FIX_OF[ws], "flag": FIX_FLAGS[FIX_OF[ws]], "value": "off"}
            if ws in FIX_OF
            else None,
        )  # fmt: skip
        written = write_recipe(recipe, out_dir)
        print(f"wrote {written}  ({_label(recipe.faults)} + load {recipe.load})")
    if not seen:
        print("no confirmed documented weak spot to export")
    return 0


def cmd_rerun(args) -> int:
    from pathlib import Path

    from stormfinder.export import SLO, RecipeError, read_recipe
    from stormfinder.fixes import fix_enabled
    from stormfinder.runner import Runner

    try:
        recipe = read_recipe(Path(args.recipe))
    except (RecipeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if recipe.slo != SLO:  # the SLO is never tuned to make a recipe pass (CLAUDE.md 19.7)
        print("error: recipe SLO differs from the project SLO (p95 < 300 ms, errors < 1%)",
              file=sys.stderr)  # fmt: skip
        return 1
    runner = Runner()
    expected = "PASS" if args.fix else recipe.expected
    print(f"recipe {recipe.name}: {recipe.description}")
    print(f"faults: {recipe.fault_set().label()}   expected: {expected}", flush=True)
    if args.fix:
        if not recipe.fix:
            print("error: this recipe has no fix defined", file=sys.stderr)
            return 1
        with fix_enabled(recipe.fix["weak_spot"]) as desc:
            print(f"fix on: {desc}", flush=True)
            result = runner.run(recipe.fault_set(), strategy="rerun", reasons=[f"fix {desc}"])
            result.extra["fix"] = desc  # never reused as a cached measurement of the flawed system
            results.save(result)
    else:
        result = runner.run(recipe.fault_set(), strategy="rerun", reasons=["recipe rerun"])
    print_result(result)
    ok = result.verdict == expected
    print(f"{'OK' if ok else 'UNEXPECTED'}: verdict {result.verdict}, expected {expected}")
    return 0 if ok else 1


def cmd_verify(args) -> int:
    from pathlib import Path

    from stormfinder.fixes import fix_enabled
    from stormfinder.runner import Runner
    from stormfinder.verify import Case, to_junit, verify_all

    directory = Path(args.recipes)
    if not directory.is_dir():
        print(f"error: {directory} is not a directory of recipes", file=sys.stderr)
        return 1

    def show(c: Case) -> None:
        print(f"  {'ok  ' if c.ok else 'FAIL'} {c.name:<40} expected {c.expected}, got "
              f"{c.verdict}  {c.detail}", flush=True)  # fmt: skip

    cases = verify_all(directory, Runner(), fix_enabled, on_case=show)
    out = Path(args.junit)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(to_junit(cases), encoding="utf-8")
    bad = [c for c in cases if not c.ok]
    print(f"\n{len(cases) - len(bad)}/{len(cases)} recipe checks as expected; JUnit XML: {out}")
    return 1 if bad or not cases else 0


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
    e.add_argument("searches", nargs="*", help="search ids (default: all finished searches)")
    e.add_argument("--markdown", action="store_true", help="print a Markdown table")
    e.add_argument("--median-seeds", type=int, nargs="+", default=[1, 2, 3],
                   help="random seeds that count towards the median")  # fmt: skip
    e.set_defaults(fn=cmd_evaluate)
    a = sub.add_parser("attribute", help="find which fix cures each failure (counterfactuals)")
    a.add_argument("search", nargs="?", help="search id (minimize it first), or use -f")
    a.add_argument("-f", "--fault", action="append", default=[], help="kind:target:level")
    a.add_argument("--load", type=float, default=1.0, help="load multiplier with -f")
    a.set_defaults(fn=cmd_attribute)
    r = sub.add_parser("report", help="write the offline HTML report for a minimised search")
    r.add_argument("search", help="search id (minimize it first)")
    r.set_defaults(fn=cmd_report)
    x = sub.add_parser("export", help="write recipes (recipes/*.yaml) from a minimised search")
    x.add_argument("search", help="search id (minimize it first)")
    x.add_argument("--out", help="output directory (default: recipes/)")
    x.set_defaults(fn=cmd_export)
    rr = sub.add_parser("rerun", help="re-run a recipe; --fix turns the weak spot's fix on")
    rr.add_argument("recipe", help="path to recipes/<name>.yaml")
    rr.add_argument("--fix", action="store_true", help="switch the fix flag on (expects PASS)")
    rr.set_defaults(fn=cmd_rerun)
    v = sub.add_parser("verify", help="re-run every recipe in a folder; JUnit XML; exit 1 on drift")
    v.add_argument("recipes", nargs="?", default="recipes", help="folder of recipe YAML files")
    v.add_argument("--junit", default="results/verify.xml", help="where to write the JUnit XML")
    v.set_defaults(fn=cmd_verify)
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
