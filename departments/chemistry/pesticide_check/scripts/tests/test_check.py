"""Task 3 tests — strict-comparison rules engine.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_check.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from check import check_result, ReferenceIndex

REF = ReferenceIndex(pd.DataFrame([
    {"substance": "2.4-D", "commodity": "Citrus fruits", "mrl_mgkg": 1.0,
     "remark": "", "is_lod": False, "is_prohibited": False},
    {"substance": "2.4-D", "commodity": "Eggs", "mrl_mgkg": 0.01,
     "remark": "At or about the limit of determination", "is_lod": True, "is_prohibited": False},
    {"substance": "Aldrin and dieldrin, expressed as dieldrin",
     "commodity": "Cereal-based & other infant/young children foods", "mrl_mgkg": None,
     "remark": "", "is_lod": False, "is_prohibited": True},
]))


def M(name):
    return {"matched": name, "score": 100 if name else 0, "suggestions": []}


def test_nd_conforming():
    r = check_result(None, True, M("2.4-D"), M("Citrus fruits"), REF)
    assert r["verdict"] == "conforming" and r["rule"] == "nd"

def test_over_limit():
    r = check_result(2.0, False, M("2.4-D"), M("Citrus fruits"), REF)
    assert r["verdict"] == "non_conforming" and r["rule"] == "mrl" and r["mrl_value"] == 1.0

def test_at_limit_conforming():
    r = check_result(1.0, False, M("2.4-D"), M("Citrus fruits"), REF)
    assert r["verdict"] == "conforming" and r["rule"] == "mrl"

def test_default_when_unlisted():
    r = check_result(0.05, False, M("Chlorpyrifos"), M("Tomato"), REF)
    assert r["rule"] == "default-0.01" and r["mrl_value"] == 0.01 and r["verdict"] == "non_conforming"

def test_prohibited_detected():
    r = check_result(0.001, False, M("Aldrin and dieldrin, expressed as dieldrin"),
                     M("Cereal-based & other infant/young children foods"), REF)
    assert r["verdict"] == "non_conforming" and r["rule"] == "prohibited"

def test_unmatched_substance():
    r = check_result(0.5, False, M(None), M("Citrus fruits"), REF)
    assert r["verdict"] == "needs_review" and r["needs_review"] is True

def test_unmatched_commodity():
    r = check_result(0.5, False, M("2.4-D"), M(None), REF)
    assert r["verdict"] == "needs_review" and r["needs_review"] is True

def test_prohibited_substance_no_mrl_needs_review():
    # C1: Aldrin is prohibited (infant row) but Apple has no MRL row -> must NOT
    # fall to default-0.01 and pass; a banned substance with no limit -> needs_review.
    r = check_result(0.009, False, M("Aldrin and dieldrin, expressed as dieldrin"),
                     M("Apple"), REF)
    assert r["verdict"] == "needs_review" and r["rule"] == "prohibited-no-mrl"

def test_missing_concentration_needs_review():
    # M4: a non-ND, unparseable/blank concentration must not be silently conforming.
    r = check_result(None, False, M("2.4-D"), M("Citrus fruits"), REF)
    assert r["verdict"] == "needs_review" and r["rule"] == "missing-concentration"

def _gso_row(sub, com, mrl, src="GSO 382:2021", ver="2021"):
    return {"substance": sub, "commodity": com, "mrl_mgkg": mrl, "remark": "",
            "is_lod": False, "is_prohibited": False, "source": src, "version": ver}

def test_hierarchy_gso_wins_over_eu():
    idx = ReferenceIndex([
        pd.DataFrame([_gso_row("2.4-D", "Citrus fruits", 1.0)]),                     # GSO (priority 1)
        pd.DataFrame([_gso_row("2.4-D", "Citrus fruits", 0.5, "EU (Reg. 396/2005)", "2026-12")]),  # EU
    ])
    row = idx.lookup("2.4-D", "Citrus fruits")
    assert row["mrl_mgkg"] == 1.0 and row["source"] == "GSO 382:2021"

def test_hierarchy_falls_back_to_eu():
    idx = ReferenceIndex([
        pd.DataFrame([_gso_row("2.4-D", "Citrus fruits", 1.0)]),
        pd.DataFrame([_gso_row("Boscalid", "Apple", 2.0, "EU (Reg. 396/2005)", "2026-12")]),
    ])
    r = check_result(5.0, False, M("Boscalid"), M("Apple"), idx)
    assert r["verdict"] == "non_conforming" and r["rule"] == "mrl"
    assert r["mrl_value"] == 2.0 and r["mrl_source"] == "EU (Reg. 396/2005)"

def test_crosswalk_bridges_to_eu():
    # GSO has no row for this (substance, GSO-commodity); EU has it under the EU name.
    # The crosswalk equivalence lets the EU fallback resolve it.
    idx = ReferenceIndex([
        pd.DataFrame([_gso_row("2.4-D", "Citrus fruits", 1.0)]),
        pd.DataFrame([_gso_row("Captan", "Melons", 0.03, "EU (Reg. 396/2005)", "2026-12")]),
    ], equiv={"melons except watermelon": ["melons"]})   # normalized GSO -> EU
    r = check_result(0.1, False, M("Captan"), M("Melons, except watermelon"), idx)
    assert r["verdict"] == "non_conforming" and r["mrl_value"] == 0.03
    assert str(r["mrl_source"]).startswith("EU")

def test_mrl_conflict_stricter_wins():
    # I2: duplicate (substance, commodity) rows with different MRLs -> keep the stricter.
    idx = ReferenceIndex(pd.DataFrame([
        {"substance": "Methyl Bromide", "commodity": "Tree nuts", "mrl_mgkg": 10.0,
         "remark": "", "is_lod": False, "is_prohibited": False},
        {"substance": "Methyl Bromide", "commodity": "Tree nuts", "mrl_mgkg": 0.01,
         "remark": "", "is_lod": False, "is_prohibited": False},
    ]))
    assert idx.lookup("Methyl Bromide", "Tree nuts")["mrl_mgkg"] == 0.01


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
