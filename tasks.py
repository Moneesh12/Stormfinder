#!/usr/bin/env python3
"""Task runner for StormFinder Lite / DemoPay. Standard library only, cross-platform.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS

Usage: python tasks.py <command>
Commands: setup, seed, up, down, reset, load, slo, test, lint
"""

from __future__ import annotations

import argparse
import json
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from demopay.common.banner import BANNER, DISCLAIMER  # noqa: E402

DEMOPAY_SERVICES = ["gateway", "auth", "payments", "fx-1", "fx-2", "ledger"]
FX_SERVICES = ["fx-1", "fx-2"]
GATEWAY_URL = "http://127.0.0.1:8080"
JAEGER_URL = "http://127.0.0.1:16686"
TOXIPROXY_URL = "http://127.0.0.1:8474"
K6_SUMMARY = ROOT / "results" / "k6" / "last.json"
VENV_DIR = ROOT / ".venv"

_LEDGER_RESET_CODE = (
    "import json, os, urllib.request as u;"
    "req = u.Request('http://127.0.0.1:8004/admin/pool',"
    " data=json.dumps({'size': int(os.environ.get('LEDGER_POOL_SIZE', '4'))}).encode(),"
    " headers={'X-Admin-Token': os.environ['ADMIN_TOKEN'], 'Content-Type': 'application/json'},"
    " method='POST');"
    "print(u.urlopen(req, timeout=5).read().decode())"
)


class TaskError(RuntimeError):
    """A task failed with a message meant for the user."""


def print_banner() -> None:
    print(f"\n*** {BANNER} ***")
    print(f"{DISCLAIMER}\n")


def run(cmd: list[str], check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, cwd=ROOT, check=check, text=True, capture_output=capture, encoding="utf-8"
    )


def compose(*args: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    try:
        return run(["docker", "compose", *args], check=check, capture=capture)
    except FileNotFoundError as exc:
        raise TaskError("docker not found. Install/start Docker Desktop.") from exc
    except subprocess.CalledProcessError as exc:
        raise TaskError(f"docker compose {' '.join(args)} failed (exit {exc.returncode})") from exc


def venv_python() -> str:
    candidate = VENV_DIR / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    return str(candidate) if candidate.exists() else sys.executable


def http_json(url: str, method: str = "GET", timeout: float = 5.0):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode()
        return json.loads(body) if body else None


def ensure_env() -> None:
    """Create .env from .env.example with a random ADMIN_TOKEN. Never overwrites .env."""
    env, example = ROOT / ".env", ROOT / ".env.example"
    if env.exists():
        return
    text = example.read_text(encoding="utf-8")
    text = text.replace("replace-me-with-a-random-value", secrets.token_urlsafe(24))
    env.write_text(text, encoding="utf-8")
    print("created .env (git-ignored) with a random ADMIN_TOKEN")


def service_health() -> dict[str, str]:
    """Map each running compose service to its health state."""
    out = compose("ps", "--format", "json", capture=True).stdout.strip()
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        parsed = json.loads(line)
        rows.extend(parsed if isinstance(parsed, list) else [parsed])
    return {r["Service"]: (r.get("Health") or r.get("State", "")) for r in rows}


def wait_healthy(services: list[str], timeout: float = 90.0) -> None:
    deadline = time.time() + timeout
    state: dict[str, str] = {}
    while time.time() < deadline:
        state = service_health()
        if all(state.get(s) == "healthy" for s in services):
            return
        time.sleep(2)
    bad = {s: state.get(s, "missing") for s in services if state.get(s) != "healthy"}
    raise TaskError(f"services not healthy after {timeout:.0f}s: {bad}")


# ---------------------------------------------------------------- commands


def cmd_setup(_: argparse.Namespace) -> None:
    ensure_env()
    if not VENV_DIR.exists():
        print("creating .venv")
        run([sys.executable, "-m", "venv", str(VENV_DIR)])
    print("installing dev dependencies into .venv")
    run([venv_python(), "-m", "pip", "install", "--quiet", "-r", "requirements-dev.txt"])
    cmd_seed(_)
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
    """Restore everything: fx replicas up and healthy, no toxics, default ledger pool."""
    print("reset: starting fx replicas")
    compose("start", *FX_SERVICES)
    print("reset: removing all Toxiproxy toxics and re-enabling proxies")
    try:
        http_json(f"{TOXIPROXY_URL}/reset", method="POST")
    except (urllib.error.URLError, OSError) as exc:
        raise TaskError(f"cannot reach Toxiproxy at {TOXIPROXY_URL}: {exc}") from exc
    print("reset: restoring ledger pool size")
    compose("exec", "-T", "ledger", "python", "-c", _LEDGER_RESET_CODE)
    wait_healthy(DEMOPAY_SERVICES)
    leftovers = {
        name: http_json(f"{TOXIPROXY_URL}/proxies/{name}/toxics")
        for name in ("fx1", "fx2", "ledger")
    }
    if any(leftovers.values()):
        raise TaskError(f"toxics still present after reset: {leftovers}")
    print("reset: OK (2 fx replicas healthy, 0 toxics, ledger pool default)")


def cmd_load(args: argparse.Namespace) -> None:
    rate = round(20 * args.load)
    K6_SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    K6_SUMMARY.unlink(missing_ok=True)
    print(f"k6: {rate} req/s, {args.warmup}s warm-up (not measured) + {args.duration}s measured")
    result = compose(
        "--profile", "tools", "run", "--rm", "-T",
        "-e", f"RATE={rate}", "-e", f"WARMUP_S={args.warmup}", "-e", f"DURATION_S={args.duration}",
        "k6", check=False,
    )  # fmt: skip
    # k6 exits 99 when its own thresholds are crossed; the SLO verdict comes from `slo`.
    if result.returncode not in (0, 99):
        raise TaskError(f"k6 failed (exit {result.returncode})")
    if not K6_SUMMARY.exists():
        raise TaskError("k6 produced no summary file")
    print(f"summary: {K6_SUMMARY.relative_to(ROOT)}")


def cmd_slo(_: argparse.Namespace) -> None:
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
        ("lint", cmd_lint, "ruff check and format check"),
    ]:
        sub.add_parser(name, help=help_).set_defaults(fn=fn)
    p_load = sub.add_parser("load", help="run the k6 payment journey")
    p_load.add_argument("--load", type=float, default=1.0, help="multiplier of 20 req/s")
    p_load.add_argument("--warmup", type=int, default=5)
    p_load.add_argument("--duration", type=int, default=20)
    p_load.set_defaults(fn=cmd_load)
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
    except TaskError as exc:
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
