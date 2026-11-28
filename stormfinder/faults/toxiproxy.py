"""latency and conn_fault: Toxiproxy toxics on the proxies listed in stormfinder.yaml.

Toxiproxy has no true packet-loss toxic, so `conn_fault` simulates loss by cutting a share of
connections mid-request: a `limit_data` toxic on the upstream (request) stream closes the
connection after N bytes. (`reset_peer` was tried first and rejected: it withholds data, so the
server never sees a connection that drops while it is working on the request.)
"""

from __future__ import annotations

from collections.abc import Callable

from stormfinder import environment
from stormfinder.config import Config, load_config
from stormfinder.faults.base import FaultAtom
from stormfinder.safety import assert_target_allowed, container_has_target_label

TOXIC_NAMES = {"latency": "sf-latency", "conn_fault": "sf-conn-fault"}
JITTER_FRACTION = 0.10
# Bytes of the request let through before the connection is cut. Chosen so the cut lands inside
# the request body (after the headers) on each hop: the ledger POST is about 400 bytes, the fx GET
# about 250. See docs/weak-spots.md for how these were measured.
DROP_AFTER_BYTES = {"ledger": 300, "fx1": 100, "fx2": 100}


def build_toxic(atom: FaultAtom) -> dict:
    """The Toxiproxy request body for an atom."""
    name = TOXIC_NAMES[atom.kind]
    if atom.kind == "latency":
        latency = int(atom.level)
        return {
            "name": name, "type": "latency", "stream": "downstream", "toxicity": 1.0,
            "attributes": {"latency": latency, "jitter": round(latency * JITTER_FRACTION)},
        }  # fmt: skip
    if atom.kind == "conn_fault":
        return {
            "name": name, "type": "limit_data", "stream": "upstream",
            "toxicity": int(atom.level) / 100,
            "attributes": {"bytes": DROP_AFTER_BYTES[atom.target]},
        }  # fmt: skip
    raise ValueError(f"not a toxic fault: {atom.kind}")


class ToxiproxyFault:
    def __init__(
        self,
        config: Config | None = None,
        label_check: Callable[[str], bool] = container_has_target_label,
    ) -> None:
        self.config = config or load_config()
        self.label_check = label_check

    def apply(self, atom: FaultAtom) -> None:
        assert_target_allowed(atom.target, self.config, self.label_check)
        environment.toxiproxy_add_toxic(atom.target, build_toxic(atom))

    def revert(self, atom: FaultAtom) -> None:
        assert_target_allowed(atom.target, self.config, self.label_check)
        environment.toxiproxy_delete_toxic(atom.target, TOXIC_NAMES[atom.kind])
