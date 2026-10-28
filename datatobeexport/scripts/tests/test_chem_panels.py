import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chem_panels import PANELS  # noqa: E402


def test_sections_present():
    assert set(PANELS) == {"food_chemistry", "heavy_metals", "honey",
                           "aflatoxins", "water_analysis"}


def test_water_has_fluoride_value_col():
    cols = {a[1] for a in PANELS["water_analysis"]}
    assert "fluoride_value" in cols
    # limit cols are never emitted as their own analyte
    assert all(not a[1].endswith("_limit_value") for a in PANELS["water_analysis"])


def test_heavy_metals_pairs_limit():
    lead = [a for a in PANELS["heavy_metals"] if a[1] == "lead_value"][0]
    assert lead[2] == "lead_limit_value"


if __name__ == "__main__":
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            fn(); print(f"  ok {n}")
    print("chem_panels: all passed")
