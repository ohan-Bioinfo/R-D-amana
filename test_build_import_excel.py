"""Plain-assert tests for build_import_excel. Run:
microbiology/.venv/bin/python test_build_import_excel.py"""
import datetime as _dt
from pathlib import Path
import openpyxl
import build_import_excel as B

TEMPLATE = Path(__file__).resolve().parent / "data" / "datatobeexport" / "Import-Samples.xlsx"


def _rows():
    wb = openpyxl.load_workbook(TEMPLATE)
    refs = B.Refs(wb)
    return B.build_rows(refs)


def test_clean_date_rejects_impossible_year():
    assert B._clean_date(_dt.datetime(204, 1, 1)) is None
    assert B._clean_date(_dt.datetime(2024, 5, 6)) == _dt.datetime(2024, 5, 6)
    assert B._clean_date(None) is None


def test_sample_codes_are_year_namespaced():
    samples, _ = _rows()
    codes = [r[0] for r in samples]
    assert codes, "expected sample rows"
    assert all(len(c) >= 5 and c[:4].isdigit() and c[4] == "-" for c in codes), \
        "every Sample Code must be <year>-<id>"


def test_no_duplicate_sample_codes():
    samples, _ = _rows()
    codes = [r[0] for r in samples]
    assert len(codes) == len(set(codes)), \
        f"Samples must be one row per code; {len(codes) - len(set(codes))} dups"


def test_tests_fk_subset_of_samples():
    samples, tests = _rows()
    scodes = {r[0] for r in samples}
    orphans = [t[0] for t in tests if t[0] not in scodes]
    assert not orphans, f"{len(orphans)} Sample Tests rows reference a missing Sample Code"


def test_cross_year_same_id_stays_distinct():
    # same raw id in 2024 and 2025 must become two distinct namespaced codes
    assert B._code(2024, "ubot-0837-r01") != B._code(2025, "ubot-0837-r01")
    assert B._code(2024, "ubot-0837-r01").startswith("2024-")


if __name__ == "__main__":
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            fn(); print(f"  ok {n}")
    print("build_import_excel: all passed")
