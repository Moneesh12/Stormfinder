import pytest

from demopay.common.banner import BANNER, DISCLAIMER
from stormfinder.export import Recipe, RecipeError, dump_recipe, read_recipe, write_recipe
from stormfinder.faults.base import FaultAtom, FaultSet

FS = FaultSet.of(
    [
        FaultAtom("stop_replica", "fx-2", "on"),
        FaultAtom("latency", "fx1", 100),
        FaultAtom("load", "journey", 2.0),
    ]
)


def make() -> Recipe:
    return Recipe.from_fault_set(
        "ws1-test",
        "a test recipe",
        FS,
        created_from="exp-20261128-0001",
        fix={"weak_spot": "WS1", "flag": "WS1_FAILOVER_CAPACITY", "value": "off"},
    )


def test_round_trip_keeps_faults_load_and_fix(tmp_path):
    path = write_recipe(make(), tmp_path)
    again = read_recipe(path)
    assert again == make()
    assert again.fault_set() == FS  # load atom is rebuilt from the `load` field
    assert {"kind": "stop_replica", "target": "fx-2", "level": "on"} in again.faults


def test_load_is_a_separate_field_not_a_fault():
    recipe = make()
    assert recipe.load == 2.0
    assert all(f["kind"] != "load" for f in recipe.faults)


def test_file_starts_with_banner_and_disclaimer_comment():
    lines = dump_recipe(make()).splitlines()
    assert lines[0] == f"# {BANNER}"
    assert lines[1] == f"# {DISCLAIMER}"


def test_bare_on_in_hand_written_yaml_is_still_the_string_on(tmp_path):
    path = tmp_path / "r.yaml"
    path.write_text(
        "name: x\nfaults:\n- {kind: stop_replica, target: fx-1, level: on}\nload: 1.0\n",
        encoding="utf-8",
    )
    assert read_recipe(path).faults[0]["level"] == "on"


@pytest.mark.parametrize(
    "text", ["name: x\n", "- not a mapping\n", "name: x\nfaults: [1]\n", "{{{"]
)
def test_malformed_recipe_raises(tmp_path, text):
    path = tmp_path / "bad.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(RecipeError):
        read_recipe(path)


def test_expected_must_be_pass_or_fail(tmp_path):
    path = tmp_path / "r.yaml"
    path.write_text(
        "name: x\nexpected: MAYBE\nfaults:\n- {kind: latency, target: fx1, level: 50}\n",
        encoding="utf-8",
    )
    with pytest.raises(RecipeError):
        read_recipe(path)
