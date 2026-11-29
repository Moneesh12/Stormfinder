"""Docker / Toxiproxy helpers and the `reset` routine. Standard library only.

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
Everything here talks to local containers (Docker CLI, 127.0.0.1 Toxiproxy API) and nothing else.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEMOPAY_SERVICES = ["gateway", "auth", "payments", "fx-1", "fx-2", "ledger"]
FX_SERVICES = ["fx-1", "fx-2"]
PROXIES = ["fx1", "fx2", "ledger"]
GATEWAY_URL = "http://127.0.0.1:8080"
JAEGER_URL = "http://127.0.0.1:16686"
TOXIPROXY_URL = "http://127.0.0.1:8474"

# Runs inside the ledger container (it has ADMIN_TOKEN). Argument: "default", "half", an integer,
# or "stats" (read only). Always prints the pool state as JSON.
LEDGER_POOL_CODE = (
    "import json,os,sys,urllib.request as u;"
    "t=os.environ['ADMIN_TOKEN'];b='http://127.0.0.1:8004/admin/pool';"
    "h={'X-Admin-Token':t,'Content-Type':'application/json'};"
    "g=lambda d=None:json.load(u.urlopen(u.Request(b,"
    "data=None if d is None else json.dumps(d).encode(),headers=h,"
    "method='GET' if d is None else 'POST'),timeout=5));"
    "c=g();a=sys.argv[1] if len(sys.argv)>1 else 'default';"
    "a=='stats' or g({'size':c['default'] if a=='default' else "
    "(max(1,c['default']//2) if a=='half' else int(a))});"
    "print(json.dumps(g()))"
)


LEDGER_MAX_WRITES = 100_000  # restart the ledger after this many writes (memory guard)


class TaskError(RuntimeError):
    """A task failed with a message meant for the user."""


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


def http_json(url: str, method: str = "GET", body: dict | None = None, timeout: float = 5.0):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode()
        return json.loads(text) if text else None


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
        time.sleep(1)
    bad = {s: state.get(s, "missing") for s in services if state.get(s) != "healthy"}
    raise TaskError(f"services not healthy after {timeout:.0f}s: {bad}")


def set_ledger_pool(size: str = "default") -> dict:
    """Resize the simulated ledger DB pool ("default", "half", an integer, or "stats" to only read).

    Returns the pool state: size, default, in_use, waiting and the diagnostic counters.
    """
    out = compose("exec", "-T", "ledger", "python", "-c", LEDGER_POOL_CODE, size, capture=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def ensure_ledger_clean(settle_s: float = 3.0) -> bool:
    """Wait for leaked pool slots to expire; restart the ledger if requests are still stuck.

    The WS3 leak can leave a backlog of queued requests whose clients have already gone. That
    backlog would contaminate the next experiment, so a dirty ledger is restarted. Returns True
    if it was restarted.
    """
    deadline = time.time() + settle_s
    while True:
        state = set_ledger_pool("stats")
        if state.get("writes", 0) > LEDGER_MAX_WRITES:
            break  # the in-memory store grows with every write; start fresh before it hits 192m
        if state["in_use"] == 0 and state["waiting"] == 0:
            return False
        if time.time() >= deadline:
            break
        time.sleep(0.5)
    compose("restart", "ledger", capture=True)
    wait_healthy(["ledger"])
    return True


def toxiproxy_toxics(proxy: str) -> list[dict]:
    return http_json(f"{TOXIPROXY_URL}/proxies/{proxy}/toxics") or []


def toxiproxy_set_enabled(proxy: str, enabled: bool) -> None:
    """A disabled proxy stops listening, so clients get 'connection refused' immediately."""
    http_json(f"{TOXIPROXY_URL}/proxies/{proxy}", method="POST", body={"enabled": enabled})


def toxiproxy_add_toxic(proxy: str, toxic: dict) -> None:
    http_json(f"{TOXIPROXY_URL}/proxies/{proxy}/toxics", method="POST", body=toxic)


def toxiproxy_delete_toxic(proxy: str, name: str) -> None:
    try:
        http_json(f"{TOXIPROXY_URL}/proxies/{proxy}/toxics/{name}", method="DELETE")
    except urllib.error.HTTPError as exc:
        if exc.code != 404:  # already gone is fine
            raise


def reset(verbose: bool = True) -> None:
    """Restore everything: fx replicas healthy, no toxics, default ledger pool size."""

    def say(msg: str) -> None:
        if verbose:
            print(msg)

    say("reset: starting fx replicas and the ledger (no-op if already running)")
    compose("start", *FX_SERVICES, "ledger", capture=True)
    say("reset: removing all Toxiproxy toxics and re-enabling proxies")
    try:
        http_json(f"{TOXIPROXY_URL}/reset", method="POST")
    except (urllib.error.URLError, OSError) as exc:
        raise TaskError(f"cannot reach Toxiproxy at {TOXIPROXY_URL}: {exc}") from exc
    say("reset: restoring ledger pool size")
    set_ledger_pool("default")
    if ensure_ledger_clean():
        say("reset: ledger had stuck requests and was restarted")
    wait_healthy(DEMOPAY_SERVICES)
    leftovers = {name: toxiproxy_toxics(name) for name in PROXIES}
    if any(leftovers.values()):
        raise TaskError(f"toxics still present after reset: {leftovers}")
    say("reset: OK (2 fx replicas healthy, 0 toxics, ledger pool default)")
