import pytest

from stormfinder.config import load_config
from stormfinder.faults.base import FaultAtom, FaultSet, InvalidFaultSetError
from stormfinder.faults.catalogue import build_atoms, valid_pairs
from stormfinder.faults.toxiproxy import build_toxic

ATOMS = build_atoms(load_config())


def test_catalogue_has_20_atoms():
    assert len(ATOMS) == 20
    kinds = [a.kind for a in ATOMS]
    assert kinds.count("stop_replica") == 2
    assert kinds.count("latency") == 9
    assert kinds.count("conn_fault") == 6
    assert kinds.count("load") == 2
    assert kinds.count("pool_limit") == 1


def test_valid_pairs_count():
    # C(20,2)=190, minus 13 same (kind,target) pairs, minus the both-fx-stopped pair.
    assert len(valid_pairs(ATOMS)) == 176


def test_same_kind_and_target_is_rejected():
    with pytest.raises(InvalidFaultSetError):
        FaultSet.of([FaultAtom("latency", "fx1", 100), FaultAtom("latency", "fx1", 200)])


def test_both_fx_replicas_cannot_be_stopped():
    with pytest.raises(InvalidFaultSetError, match="both fx"):
        FaultSet.of(
            [FaultAtom("stop_replica", "fx-1", "on"), FaultAtom("stop_replica", "fx-2", "on")]
        )


def test_apply_order_is_stop_then_pool_then_toxics():
    fs = FaultSet.of(
        [
            FaultAtom("latency", "fx1", 200),
            FaultAtom("pool_limit", "ledger", "half"),
            FaultAtom("stop_replica", "fx-2", "on"),
        ]
    )
    assert [a.kind for a in fs.ordered()] == ["stop_replica", "pool_limit", "latency"]


def test_load_multiplier():
    assert FaultSet().load_multiplier == 1.0
    assert FaultSet.of([FaultAtom("load", "journey", 2.0)]).load_multiplier == 2.0


def test_parse_atoms():
    assert FaultAtom.parse("latency:fx1:200") == FaultAtom("latency", "fx1", 200)
    assert FaultAtom.parse("load:journey:2.0") == FaultAtom("load", "journey", 2.0)
    assert FaultAtom.parse("stop_replica:fx-2:on") == FaultAtom("stop_replica", "fx-2", "on")
    with pytest.raises(InvalidFaultSetError):
        FaultAtom.parse("latency-fx1")


def test_toxic_bodies():
    lat = build_toxic(FaultAtom("latency", "fx1", 200))
    assert lat["type"] == "latency"
    assert lat["attributes"] == {"latency": 200, "jitter": 20}
    loss = build_toxic(FaultAtom("conn_fault", "ledger", 10))
    assert loss["type"] == "limit_data"
    assert loss["stream"] == "upstream"
    assert loss["toxicity"] == pytest.approx(0.10)
    assert loss["attributes"]["bytes"] == 300
