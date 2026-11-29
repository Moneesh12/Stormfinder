"""Recipe YAML: write and read a re-runnable fault set (CLAUDE.md Section 9).

SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
A recipe is a minimised failure saved so it can be re-run (`stormfinder rerun`) and, with the
weak spot's fix flag switched on, shown to pass again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from demopay.common.banner import BANNER, DISCLAIMER
from stormfinder import environment
from stormfinder.faults.base import FaultAtom, FaultSet

RECIPES_DIR = environment.ROOT / "recipes"
SLO = {"p95_ms": 300, "error_rate": 0.01}


class RecipeError(ValueError):
    """A recipe file is malformed."""


@dataclass
class Recipe:
    name: str
    description: str
    faults: list[dict]  # every atom except load
    load: float = 1.0
    expected: str = "FAIL"
    slo: dict = field(default_factory=lambda: dict(SLO))
    created_from: str = ""
    fix: dict | None = None  # {"weak_spot": "WS1", "flag": "WS1_FAILOVER_CAPACITY", "value": "off"}
    weak_spot: str | None = None  # documented weak spot this recipe reproduces, if any

    def fault_set(self) -> FaultSet:
        atoms = [FaultAtom.from_dict(f) for f in self.faults]
        if self.load != 1.0:
            atoms.append(FaultAtom("load", "journey", self.load))
        return FaultSet.of(atoms)

    @classmethod
    def from_fault_set(cls, name: str, description: str, fault_set: FaultSet, **kw) -> Recipe:
        faults = [a.to_dict() for a in fault_set.atoms if a.kind != "load"]
        return cls(name, description, faults, fault_set.load_multiplier, **kw)

    def to_dict(self) -> dict:
        data = {
            "name": self.name,
            "description": self.description,
            "faults": self.faults,
            "load": self.load,
            "expected": self.expected,
            "slo": self.slo,
            "created_from": self.created_from,
        }
        if self.weak_spot:
            data["weak_spot"] = self.weak_spot
        if self.fix:
            data["fix"] = self.fix
        return data


def dump_recipe(recipe: Recipe) -> str:
    header = f"# {BANNER}\n# {DISCLAIMER}\n"
    body = yaml.safe_dump(recipe.to_dict(), sort_keys=False, allow_unicode=True, width=100)
    return header + body


def write_recipe(recipe: Recipe, directory: Path = RECIPES_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{recipe.name}.yaml"
    path.write_text(dump_recipe(recipe), encoding="utf-8")
    return path


def read_recipe(path: Path) -> Recipe:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        faults = [
            {"kind": f["kind"], "target": f["target"], "level": _level(f["level"])}
            for f in data["faults"]
        ]
        recipe = Recipe(
            name=data["name"],
            description=data.get("description", ""),
            faults=faults,
            load=float(data.get("load", 1.0)),
            expected=data.get("expected", "FAIL"),
            slo=data.get("slo", dict(SLO)),
            created_from=data.get("created_from", ""),
            fix=data.get("fix"),
            weak_spot=data.get("weak_spot"),
        )
    except (KeyError, TypeError, AttributeError, yaml.YAMLError) as exc:
        raise RecipeError(f"{path}: not a valid recipe ({exc!r})") from exc
    if recipe.expected not in ("PASS", "FAIL"):
        raise RecipeError(f"{path}: expected must be PASS or FAIL")
    return recipe


def _level(value):
    # YAML 1.1 reads a bare `on` as True; the catalogue spells it "on".
    return "on" if value is True else value
