"""Tests for converting the Apr–Oct 2026 SENAITE micro CSV exports into the
minimal xlsx shape clean_2024.py ingests.

Run: microbiology/.venv/bin/python microbiology/scripts/tests/test_csv_to_micro_xlsx.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import csv_to_micro_xlsx as X  # noqa: E402

HEADER = ["Barcodes", "S.No", "GSO Code", "Sample Type", "Sample Name",
          "10¹", "10²", "10³", "Test", "GSO 1016 Limits", "Results",
          "Conformation Tests", "Validity", "Final Report"]
SUBHDR = ["Vitek", "Vidas", "RT-PCR"]


def _sample_rows():
    return [
        HEADER, SUBHDR,
        # 16-field sample first-test row
        ["M-SW-26-07-298", "1", "ISO", "Swabs", "مسحة طاولة", "", "", "",
         "Total Bacteria", "≤ 100", "5", "", "", "", "Matching", "verdict-298"],
        # 10-field continuation test rows (merged sample cells dropped)
        ["", "", "", "Staphylococcus", "", "Negative", "", "", "", "Matching"],
        ["", "", "", "Salmonella", "", "Positive", "", "", "", "Not Matching"],
        # second sample
        ["M-HC-26-07-443", "2", "A-13", "Cheese", "جبن", "", "", "",
         "Enterobacteria", "0 - 1000", "1800", "", "", "", "Not Matching", "verdict-443"],
        ["", "", "", "Listeria", "", "Negative", "", "", "", "Matching"],
    ]


def test_month_from_barcode():
    assert X.month_from_barcode("M-SW-26-07-298") == (2026, 7)
    assert X.month_from_barcode("B-HO-26-10-1292") == (2026, 10)
    assert X.month_from_barcode("garbage") is None


def test_parse_records_groups_tests_under_sample():
    recs = X.parse_records(_sample_rows()[2:])
    assert len(recs) == 5                         # s1: 3 tests + s2: 2 tests
    # sample 1 has 3 tests, sample 2 has 2 tests
    s1 = [r for r in recs if r["barcode"] == "M-SW-26-07-298"]
    s2 = [r for r in recs if r["barcode"] == "M-HC-26-07-443"]
    assert len(s1) == 3 and len(s2) == 2
    # first-test row fields
    assert s1[0]["m_s_no"] == "1" and s1[0]["test"] == "Total Bacteria"
    assert s1[0]["result_raw"] == "5" and s1[0]["validity"] == "Matching"
    # continuation rows inherit sample identity + final report, carry their own test
    assert s1[1]["test"] == "Staphylococcus" and s1[1]["result_raw"] == "Negative"
    assert s1[2]["test"] == "Salmonella" and s1[2]["validity"] == "Not Matching"
    assert all(r["m_s_no"] == "1" for r in s1)
    assert all(r["final_report"] == "verdict-298" for r in s1)
    assert s2[0]["gso_code"] == "A-13" and s2[1]["test"] == "Listeria"


def test_convert_writes_ingestible_xlsx(tmp_path=None):
    import tempfile, csv
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:
        csv_path = Path(td) / "Sample-x.csv"
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:
            csv.writer(fh).writerows(_sample_rows())
        out = Path(td) / "CSV-2026-07.xlsx"
        n = X.convert(csv_path, out)
        assert n == 2                              # 2 samples
        # the written sheet must be clean_2024-ingestible
        sys.path.insert(0, os.path.dirname(HERE))
        import clean_2024 as C
        import pandas as pd
        x = pd.read_excel(out, sheet_name=0, header=None, dtype=str)
        # banner date resolves to the barcode month, 1st day
        from openpyxl import load_workbook
        wb = load_workbook(out); ws = wb.active
        banner = ws.cell(row=1, column=5).value
        assert C.parse_date_from_cell(banner).isoformat() == "2026-07-01"
        # header row carries the M.S.No marker clean_2024 scans for
        assert any("M.S.No" in [str(v) for v in x.iloc[r].tolist()] for r in range(5))


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok {fn.__name__}")
    print(f"\n{len(fns)} passed")
