"""Task 1 tests — GSO 382:2021 MRL reference builder.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_build_mrl_db.py
Plain-assert style to match chemistry/scripts/tests/ (no pytest in the venv).
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path
from build_mrl_db import parse_mrl, build_dataframe

REF_CSV = Path(__file__).resolve().parents[2] / "reference" / "gso_382_2021_mrl.csv"


def test_parse_mrl_basic():
    assert parse_mrl("1 mg/Kg") == (1.0, False, False)

def test_parse_mrl_case():
    assert parse_mrl("0.01 mg/kg") == (0.01, False, False)

def test_parse_mrl_prohibited():
    assert parse_mrl("Prohibited") == (None, True, False)

def test_parse_mrl_undefined():
    assert parse_mrl("undefined") == (None, False, True)

def test_parse_mrl_comma_trap():
    # "1,000" is ambiguous (1000 vs 1.0) -> never guess, flag unparseable
    assert parse_mrl("1,000 mg/Kg") == (None, False, True)

def test_build_row_count():
    assert len(build_dataframe(REF_CSV)) == 5350

def test_known_mrl_citrus():
    df = build_dataframe(REF_CSV)
    row = df[(df.substance == "2.4-D") & (df.commodity == "Citrus fruits")]
    assert len(row) == 1 and row.iloc[0].mrl_mgkg == 1.0

def test_lod_flag():
    df = build_dataframe(REF_CSV)
    row = df[(df.substance == "2.4-D") & (df.commodity == "Eggs")].iloc[0]
    assert row.mrl_mgkg == 0.01 and bool(row.is_lod) is True

def test_prohibited_row():
    df = build_dataframe(REF_CSV)
    row = df[df.substance == "Aldrin and dieldrin, expressed as dieldrin"].iloc[0]
    assert bool(row.is_prohibited) is True and row.mrl_mgkg is None


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
