import re

from demopay import seed


def test_seed_is_deterministic():
    assert seed.generate() == seed.generate()


def test_seed_sizes_and_formats():
    data = seed.generate()
    assert len(data["users"]) == 50
    assert len(data["accounts"]) == 100
    ids = [a["account_id"] for a in data["accounts"]]
    assert len(set(ids)) == 100
    assert all(re.fullmatch(r"ACC-TEST-[0-9A-F]{6}", i) for i in ids)
    assert all(re.fullmatch(r"tok-sim-[0-9a-f]{24}", u["token"]) for u in data["users"])
    assert all(a["balance_dc"] > 0 for a in data["accounts"])
    assert data["currency"] == "DC"


def test_seed_has_no_real_format_financial_fields():
    text = str(seed.generate()).lower()
    for forbidden in ("iban", "ifsc", "cvv", "card_number", "routing", "swift"):
        assert forbidden not in text


def test_write_roundtrip(tmp_path):
    path = seed.write(tmp_path / "seed.json")
    assert path.exists()
    assert "SIMULATION ONLY" in path.read_text(encoding="utf-8")
