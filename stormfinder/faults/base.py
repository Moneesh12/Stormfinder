"""Fault atoms, fault sets and the injector interface (CLAUDE.md Section 6)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

# Apply order (CLAUDE.md Section 7 step 3): stop_replica, pool_limit, then toxics. Load is per run.
APPLY_ORDER = {"stop_replica": 0, "pool_limit": 1, "latency": 2, "conn_fault": 2, "load": 3}


class InvalidFaultSetError(ValueError):
    """The combination of atoms is not allowed."""


@dataclass(frozen=True)
class FaultAtom:
    """One fault of one kind on one target at one level."""

    kind: str
    target: str
    level: str | int | float

    @property
    def key(self) -> tuple[str, str]:
        return (self.kind, self.target)

    def label(self) -> str:
        return f"{self.kind}({self.target},{self.level})"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "target": self.target, "level": self.level}

    @classmethod
    def from_dict(cls, data: dict) -> FaultAtom:
        return cls(data["kind"], data["target"], data["level"])

    @classmethod
    def parse(cls, text: str) -> FaultAtom:
        """Parse 'kind:target:level', e.g. 'latency:fx1:200' or 'load:journey:2.0'."""
        try:
            kind, target, raw = text.split(":")
        except ValueError as exc:
            raise InvalidFaultSetError(f"expected kind:target:level, got {text!r}") from exc
        level: str | int | float = raw
        if kind in {"latency", "conn_fault"}:
            level = int(raw)
        elif kind == "load":
            level = float(raw)
        return cls(kind, target, level)


@dataclass(frozen=True)
class FaultSet:
    """Atoms applied together in one experiment. Validated on creation."""

    atoms: tuple[FaultAtom, ...] = ()

    def __post_init__(self) -> None:
        keys = [a.key for a in self.atoms]
        if len(set(keys)) != len(keys):
            raise InvalidFaultSetError("at most one atom per (kind, target)")
        stopped = {a.target for a in self.atoms if a.kind == "stop_replica"}
        if {"fx-1", "fx-2"} <= stopped:
            raise InvalidFaultSetError("never stop both fx replicas at once")

    @classmethod
    def of(cls, atoms: Iterable[FaultAtom]) -> FaultSet:
        return cls(tuple(atoms))

    def ordered(self) -> list[FaultAtom]:
        return sorted(self.atoms, key=lambda a: (APPLY_ORDER[a.kind], a.target, str(a.level)))

    @property
    def load_multiplier(self) -> float:
        for atom in self.atoms:
            if atom.kind == "load":
                return float(atom.level)
        return 1.0

    def to_list(self) -> list[dict]:
        return [a.to_dict() for a in self.ordered()]

    def label(self) -> str:
        return " + ".join(a.label() for a in self.ordered()) or "(no faults)"


class FaultInjector(Protocol):
    """Applies and reverts one kind of fault. Implementations must check safety first."""

    def apply(self, atom: FaultAtom) -> None: ...

    def revert(self, atom: FaultAtom) -> None: ...
