"""Tests for the 2026 aflatoxins ingest: CSV -> monthly-sheet raw xlsx ->
existing section cleaner -> chem_aflatoxins_2026.parquet.

Run: microbiology/.venv/bin/python chemistry/scripts/tests/test_aflatoxins_2026.py
"""
import os
import sys
import tempfile
from pathlib import Path

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)
import csv_to_raw_xlsx as X  # noqa: E402

AFLA_CSV = (Path(HERE).resolve().parents[3]   # repo root
            / "data" / "source-drops" / "2026" / "Copy of  Aflatoxins 2025 - OCt-2026 .csv")


def test_la_yujad_maps_to_valid():
    # «لا يوجد» ("none found") is the lab's compliant verdict for a non-detect
    # toxin sample — must resolve to valid, not an unrecognised/unknown verdict.
    import clean_chemistry as CC
    assert CC.map_validity("لا يوجد") == (True, None)
    assert CC.map_validity("لايوجد") == (True, None)


def test_filters_to_target_year_and_groups_by_month():
    with tempfile.TemporaryDirectory() as td:
        csv = Path(td) / "s.csv"
        pd.DataFrame({
            "Sampling Date\nتاريخ سحب العينة": ["26-09-2026", "1/4/2025", "3/10/2026"],
            "Sample ID\nرمز العينة": ["A-1", "B-2", "C-3"],
        }).to_csv(csv, index=False, encoding="utf-8-sig")
        out = Path(td) / "raw.xlsx"
        n = X.csv_to_raw_xlsx(csv, 2026, out)
        assert n == 2                                  # only the two 2026 rows kept
        sheets = pd.read_excel(out, sheet_name=None)
        assert set(sheets) == {"Sep-2026", "Oct-2026"}  # grouped by sampling month
        assert sum(len(s) for s in sheets.values()) == 2


def test_bilingual_header_preserved():
    # header_en() keys on the English line, so the newline+Arabic must survive
    with tempfile.TemporaryDirectory() as td:
        csv = Path(td) / "s.csv"
        pd.DataFrame({"Sampling Date\nتاريخ سحب العينة": ["26-09-2026"],
                      "Total conc \n(ppb)": ["1.2"]}).to_csv(csv, index=False, encoding="utf-8-sig")
        out = Path(td) / "raw.xlsx"
        X.csv_to_raw_xlsx(csv, 2026, out)
        cols = list(pd.read_excel(out, sheet_name="Sep-2026").columns)
        assert any(c.startswith("Sampling Date") and "\n" in c for c in cols)


def test_aflatoxins_2026_end_to_end():
    import clean_chemistry as CC
    raw_dir = CC.RAW_DIR / "2026"
    raw_dir.mkdir(parents=True, exist_ok=True)
    out = raw_dir / "Aflatoxins 2026.xlsx"
    assert X.csv_to_raw_xlsx(AFLA_CSV, 2026, out) == 46

    nrows, _ = CC.clean_section("aflatoxins", 2026)
    assert nrows == 46

    df = pd.read_parquet(CC.CLEAN_DIR / "chem_aflatoxins_2026.parquet")
    ref = pd.read_parquet(CC.CLEAN_DIR / "chem_aflatoxins_2025.parquet")
    # superset parity: every live column present (2026 may add current-cleaner
    # columns like sample_code that the Aug-built 2024/2025 files predate)
    assert set(ref.columns) <= set(df.columns), set(ref.columns) - set(df.columns)
    assert (df["year"].astype(str) == "2026").all()
    assert df["sampling_date"].notna().all()
    assert df["sampling_date"].astype(str).str.startswith("2026").all()
    # every row gets a verdict (required attribute fixed — no nulls left)
    assert df["is_valid"].notna().all()
    assert df["validity_status"].notna().all()
    # both the 'مطابقة' rows and the 'لا يوجد' non-detect rows resolve to valid
    for tok in ("مطابقة", "لا يوجد"):
        rows = df[df["validity_raw"] == tok]
        assert len(rows) and (rows["is_valid"].astype(str) == "True").all(), tok
    # header mapping worked: test-value columns are populated, not all-null
    for col in ("total_ppb_value", "limit_ppb_value", "b1_ppb_value"):
        assert df[col].notna().any(), f"{col} all-null -> header mapping broke"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok {fn.__name__}")
    print(f"\n{len(fns)} passed")
