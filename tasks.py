#!/usr/bin/env python3
"""Task runner for StormFinder Lite / DemoPay. Standard library only, cross-platform.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS

Usage: python tasks.py <command>
Commands: setup, seed, up, down, reset, load, slo, baseline, aa, experiment,
          topology, search, minimize, evaluate, attribute, export, report, rerun, verify, demo,
          scan, test, lint
"""

from __future__ import annotations

import argparse
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from demopay.common.banner import BANNER, DISCLAIMER  # noqa: E402
from stormfinder import environment  # noqa: E402
from stormfinder.environment import (  # noqa: E402
    GATEWAY_URL,
    JAEGER_URL,
    TOXIPROXY_URL,
    TaskError,
    compose,
    run,
)

VENV_DIR = ROOT / ".venv"


def print_banner() -> None:
    print(f"\n*** {BANNER} ***")
    print(f"{DISCLAIMER}\n")


def venv_python() -> str:
    candidate = VENV_DIR / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    return str(candidate) if candidate.exists() else sys.executable


def ensure_env() -> None:
    """Create .env from .env.example with a random ADMIN_TOKEN. Never overwrites .env."""
    env, example = ROOT / ".env", ROOT / ".env.example"
    if env.exists():
        return
    text = example.read_text(encoding="utf-8")
    text = text.replace("replace-me-with-a-random-value", secrets.token_urlsafe(24))
    env.write_text(text, encoding="utf-8")
    print("created .env (git-ignored) with a random ADMIN_TOKEN")


# ---------------------------------------------------------------- commands


def cmd_setup(args: argparse.Namespace) -> None:
    ensure_env()
    if not VENV_DIR.exists():
        print("creating .venv")
        run([sys.executable, "-m", "venv", str(VENV_DIR)])
    print("installing dev dependencies into .venv")
    run([venv_python(), "-m", "pip", "install", "--quiet", "-r", "requirements-dev.txt"])
    cmd_seed(args)
    print("setup done")


def cmd_seed(_: argparse.Namespace) -> None:
    from demopay import seed

    print(f"wrote {seed.write()}")


def cmd_up(_: argparse.Namespace) -> None:
    ensure_env()
    cmd_seed(argparse.Namespace())
    print("building and starting DemoPay (this can take a few minutes the first time)")
    compose("up", "-d", "--build", "--wait", "--wait-timeout", "180")
    print(f"gateway: {GATEWAY_URL}   jaeger: {JAEGER_URL}   toxiproxy API: {TOXIPROXY_URL}")


def cmd_down(_: argparse.Namespace) -> None:
    compose("down", "--remove-orphans")


def cmd_reset(_: argparse.Namespace) -> None:
    """Restore everything: fx replicas healthy, no toxics, default ledger pool size."""
    environment.reset(verbose=True)


def cmd_load(args: argparse.Namespace) -> None:
    from stormfinder.load import K6_SUMMARY, LoadRunError, run_k6

    rate = round(20 * args.load)
    print(f"k6: {rate} req/s, {args.warmup}s warm-up (not measured) + {args.duration}s measured")
    try:
        run_k6(rate, args.warmup, args.duration)
    except LoadRunError as exc:
        raise TaskError(str(exc)) from exc
    print(f"summary: {K6_SUMMARY.relative_to(ROOT)}")


def cmd_slo(_: argparse.Namespace) -> None:
    from stormfinder.load import K6_SUMMARY
    from stormfinder.slo import InvalidSummaryError, load_summary

    if not K6_SUMMARY.exists():
        raise TaskError("no k6 summary found; run `python tasks.py load` first")
    try:
        res = load_summary(K6_SUMMARY)
    except InvalidSummaryError as exc:
        raise TaskError(str(exc)) from exc
    verdict = "FAIL (SLO breached)" if res.breach else "PASS"
    print(
        f"p95={res.p95_ms:.1f} ms (limit 300)  error_rate={res.error_rate:.4f} (limit 0.01)  "
        f"margin={res.margin:.3f}  => {verdict}"
    )
    if res.breach:
        raise SystemExit(1)


def _fmt(value, spec: str) -> str:
    return "-" if value is None else format(value, spec)


def _print_result(result) -> None:
    from stormfinder.faults.base import FaultAtom, FaultSet

    label = FaultSet.of(FaultAtom.from_dict(f) for f in result.faults).label()
    print(
        f"  {result.id}  {result.verdict:<7} p95={_fmt(result.p95_ms, '.1f'):>6} ms  "
        f"err={_fmt(result.error_rate, '.4f')}  margin={_fmt(result.margin, '.3f'):>6}  "
        f"runs={len(result.runs)}  {label}"
    )
    if result.invalid_reason:
        print(f"    INVALID: {result.invalid_reason}")


def _run_sets(fault_sets, args, strategy: str) -> list:
    from stormfinder import results
    from stormfinder.runner import Runner

    runner = Runner()
    out = []
    try:
        for i, fs in enumerate(fault_sets, 1):
            print(f"[{i}/{len(fault_sets)}] {fs.label()}", flush=True)
            cached = (
                results.find_cached(fs, runner.config.config_hash)
                if getattr(args, "resume", False)
                else None
            )
            result = cached or runner.run(fs, strategy=strategy)
            _print_result(result)
            out.append(result)
    except KeyboardInterrupt:
        print("\ninterrupted: faults were reverted and the environment reset", file=sys.stderr)
        raise
    return out


def cmd_baseline(args: argparse.Namespace) -> None:
    """Run every single fault atom alone. Every one must PASS with margin >= 0.10."""
    from stormfinder.config import load_config
    from stormfinder.faults.base import FaultSet
    from stormfinder.faults.catalogue import build_atoms

    atoms = build_atoms(load_config())
    outcomes = _run_sets([FaultSet.of([a]) for a in atoms], args, "baseline")
    bad = [r for r in outcomes if r.verdict != "PASS" or (r.margin or 0) < 0.10]
    print(f"\nbaseline: {len(outcomes) - len(bad)}/{len(outcomes)} atoms PASS with margin >= 0.10")
    if bad:
        raise SystemExit(1)


def cmd_aa(args: argparse.Namespace) -> None:
    """A/A check: repeated no-fault experiments must never FAIL (false-alarm check)."""
    from stormfinder.faults.base import FaultSet

    outcomes = _run_sets([FaultSet()] * args.runs, args, "aa")
    fails = [r for r in outcomes if r.verdict != "PASS"]
    print(f"\nA/A: {len(fails)} non-PASS in {len(outcomes)} no-fault runs (must be 0)")
    if fails:
        raise SystemExit(1)


def cmd_experiment(args: argparse.Namespace) -> None:
    from stormfinder.faults.base import FaultAtom, FaultSet

    atoms = [FaultAtom.parse(f) for f in args.fault]
    if args.load != 1.0:
        atoms.append(FaultAtom("load", "journey", args.load))
    _run_sets([FaultSet.of(atoms)], args, "manual")


def cmd_stormfinder(args: argparse.Namespace) -> None:
    """Thin wrapper: `python tasks.py search ...` is `python -m stormfinder search ...`."""
    from stormfinder import cli

    sf_args = cli.build_parser().parse_args([args.command, *args.rest])
    code = sf_args.fn(sf_args)
    if code:
        raise SystemExit(code)


def _sf(*argv: str) -> None:
    """Run one StormFinder CLI command in-process; a non-zero exit stops the demo."""
    from stormfinder import cli

    print(f"\n$ stormfinder {' '.join(argv)}", flush=True)
    ns = cli.build_parser().parse_args(list(argv))
    code = ns.fn(ns)
    if code:
        raise TaskError(f"stormfinder {' '.join(argv)} failed (exit {code})")


def cmd_demo(args: argparse.Namespace) -> None:
    """up, baseline, graph search, minimise, report, rerun (fails), rerun with fix (passes)."""
    from stormfinder.search import latest_search_id

    recipe = str(ROOT / "recipes" / "ws1-failover-capacity.yaml")
    try:
        print("== 1/7 start DemoPay")
        cmd_up(args)
        print("== 2/7 single-fault baseline (cached results are reused)")
        _sf("baseline", "--resume")
        print("== 3/7 graph-guided search (budget 30)")
        _sf("search", "--strategy", "graph", "--budget", "30")
        search_id = latest_search_id("graph")
        if search_id is None:
            raise TaskError("graph search left no finished record")
        print("== 4/7 minimise every confirmed finding")
        _sf("minimize", search_id, "--resume")
        print("== 5/7 offline report")
        _sf("report", search_id)
        print("== 6/7 rerun the saved recipe: it should FAIL the SLO")
        _sf("rerun", recipe)
        print("== 7/7 rerun with the weak spot's fix flag on: it should PASS")
        _sf("rerun", recipe, "--fix")
    finally:
        print("\nresetting the environment")
        environment.reset(verbose=True)
    print(f"\ndemo done. Report: reports/{search_id}.html")


GITLEAKS_IMAGE = "zricethezav/gitleaks:v8.28.0"


def cmd_scan(_: argparse.Namespace) -> None:
    """Secret scan with gitleaks (Docker): git history, then the working tree."""
    base = ["docker", "run", "--rm", "-v", f"{ROOT}:/repo", GITLEAKS_IMAGE]
    common = ["--config", "/repo/.gitleaks.toml", "--redact", "--no-banner", "--exit-code", "1"]
    print("gitleaks: scanning git history")
    run([*base, "git", *common, "/repo"])
    print("gitleaks: scanning the working tree")
    run([*base, "dir", *common, "/repo"])
    print("gitleaks: no leaks found")


def cmd_test(args: argparse.Namespace) -> None:
    target = ["tests"] if args.integration else ["tests/unit"]
    run([venv_python(), "-m", "pytest", "-q", *target])


def cmd_lint(_: argparse.Namespace) -> None:
    py = venv_python()
    run([py, "-m", "ruff", "check", "."])
    run([py, "-m", "ruff", "format", "--check", "."])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="StormFinder Lite task runner (SIMULATION ONLY)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, fn, help_ in [
        ("setup", cmd_setup, "create .env, .venv, install dev deps, generate seed data"),
        ("seed", cmd_seed, "generate synthetic seed data"),
        ("up", cmd_up, "build and start DemoPay"),
        ("down", cmd_down, "stop DemoPay"),
        ("reset", cmd_reset, "restore replicas, toxics and pool settings"),
        ("slo", cmd_slo, "judge the last k6 run against the SLO"),
        ("demo", cmd_demo, "up, baseline, search, minimise, report, rerun, rerun with fix"),
        ("lint", cmd_lint, "ruff check and format check"),
        ("scan", cmd_scan, "gitleaks secret scan (Docker container)"),
    ]:
        sub.add_parser(name, help=help_).set_defaults(fn=fn)
    p_load = sub.add_parser("load", help="run the k6 payment journey")
    p_load.add_argument("--load", type=float, default=1.0, help="multiplier of 20 req/s")
    p_load.add_argument("--warmup", type=int, default=5)
    p_load.add_argument("--duration", type=int, default=20)
    p_load.set_defaults(fn=cmd_load)
    p_base = sub.add_parser("baseline", help="run every single fault alone (all must PASS)")
    p_base.add_argument("--resume", action="store_true", help="reuse cached results")
    p_base.set_defaults(fn=cmd_baseline)
    p_aa = sub.add_parser("aa", help="A/A check: no-fault runs must never FAIL")
    p_aa.add_argument("--runs", type=int, default=5)
    p_aa.set_defaults(fn=cmd_aa)
    p_exp = sub.add_parser("experiment", help="run one fault set, e.g. -f latency:fx1:200")
    p_exp.add_argument("-f", "--fault", action="append", default=[], help="kind:target:level")
    p_exp.add_argument("--load", type=float, default=1.0, help="load multiplier (e.g. 2.0)")
    p_exp.set_defaults(fn=cmd_experiment)
    for name in (
        "topology", "search", "minimize", "evaluate", "attribute", "report", "export", "rerun",
        "verify",
    ):  # fmt: skip
        p_sf = sub.add_parser(name, help=f"stormfinder {name} (see python -m stormfinder -h)")
        p_sf.add_argument("rest", nargs=argparse.REMAINDER)
        p_sf.set_defaults(fn=cmd_stormfinder)
    p_test = sub.add_parser("test", help="run unit tests")
    p_test.add_argument("--integration", action="store_true", help="also run integration tests")
    p_test.set_defaults(fn=cmd_test)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print_banner()
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except (TaskError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    if shutil.which("docker") is None and len(sys.argv) > 1 and sys.argv[1] in {"up", "reset"}:
        print("error: docker not found on PATH", file=sys.stderr)
        raise SystemExit(1)
    raise SystemExit(main())
