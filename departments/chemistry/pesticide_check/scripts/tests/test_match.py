"""Task 2 tests — name/commodity matching.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_match.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from match import normalize_name, normalize_commodity, match_substance, match_commodity

SUBS = ["Abamectin", "2.4-D", "Chlorpyrifos"]
ALIASES = {"24d": "2.4-D"}          # keyed by normalize_name of the uploaded form
COMM = ["Citrus fruits", "Eggs", "Dates", "Tomato"]
CMAP = {"orange": "Citrus fruits", "egg": "Eggs"}


def test_exact_substance():
    r = match_substance("Abamectin", SUBS, {})
    assert r["matched"] == "Abamectin" and r["score"] == 100

def test_alias_substance():
    r = match_substance("24D", SUBS, ALIASES)
    assert r["matched"] == "2.4-D"

def test_misspelling_suggests_not_applies():
    r = match_substance("Abamactin", SUBS, {})
    assert r["matched"] is None
    assert r["suggestions"][0][0] == "Abamectin"
    assert r["suggestions"][0][1] < 100

def test_arabic_fold():
    assert normalize_name("أبامكتين") == normalize_name("ابامكتين")

def test_commodity_keyword():
    r = match_commodity("", "Orange", COMM, CMAP)
    assert r["matched"] == "Citrus fruits"

def test_commodity_unmatched():
    r = match_commodity("", "Rocket leaves", COMM, CMAP)
    assert r["matched"] is None and r["suggestions"]


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
