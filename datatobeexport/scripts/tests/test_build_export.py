import sys
import datetime as dt
from pathlib import Path
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
from lookups import load_resolvers          # noqa: E402
import build_export as B                     # noqa: E402

REPO = HERE.parents[3]
REF = HERE.parents[2] / "reference"
D = dt.date(2026, 10, 28)


def _res():
    return load_resolvers(REF)


def test_samples_columns_match_template():
    assert B.SAMPLES_COLUMNS[0] == "Sample Code"
    assert len(B.SAMPLES_COLUMNS) == 18
    assert B.SAMPLES_COLUMNS[2] == "Sample Type"


def test_signature_appended():
    assert B.sig("note 1", D) == "note 1 | R&D export · 2026-10-28"
    assert B.sig(None, D) == "R&D export · 2026-10-28"


def test_build_samples_micro_lab_section_and_dedupe():
    rows = B.build_samples(B.cleaned_dirs(REPO), _res(), D, years=[2024, 2025, 2026])
    codes = [r["Sample Code"] for r in rows]
    assert len(codes) == len(set(codes))            # deduped
    micro = [r for r in rows if str(r["Sample Code"]).startswith("1-")]
    assert micro, "expected micro samples"
    assert micro[0]["Laboratories"] == 4 and micro[0]["Sections"] == 14
    assert micro[0]["Notes"].endswith("R&D export · 2026-10-28")


def test_map_result():
    assert B.map_result(True) == "matching"
    assert B.map_result("valid") == "matching"
    assert B.map_result(False) == "not matching"
    assert B.map_result("invalid") == "not matching"
    assert B.map_result(None) == ""


def test_micro_tests_rows():
    rows = B.build_tests_micro(B.cleaned_dirs(REPO), _res(), D, years=[2024, 2025, 2026])
    assert rows, "expected micro test rows"
    row = rows[0]
    assert set(row) == set(B.TESTS_COLUMNS)
    assert row["Laboratory"] == 4 and row["Section"] == 14
    assert row["Result"] in ("matching", "not matching", "")
    assert row["Notes"].endswith("2026-10-28")


def test_pesticide_tests_rows():
    rows = B.build_tests_pesticides(B.cleaned_dirs(REPO), _res(), D, years=[2024, 2025, 2026])
    assert rows, "expected pesticide rows"
    lab_sec = {(x["Laboratory"], x["Section"]) for x in rows}
    assert (3, 11) in lab_sec                       # Pesticide section
    assert any(x["Result"] == "not matching" for x in rows)   # some exceed limit
    assert all(set(x) == set(B.TESTS_COLUMNS) for x in rows)


def test_panel_tests_unpivot_water():
    rows = B.build_tests_panels(B.cleaned_dirs(REPO), _res(), D, years=[2024, 2025, 2026])
    assert rows, "expected panel rows"
    assert any((x["Laboratory"], x["Section"]) == (3, 9) for x in rows)  # water section
    # not-detected cells still emit a row (marked by a leading test-name in Notes).
    # In this data nd cells carry a value, so Concentration is not blank — the row
    # is emitted regardless, which is the behavior we pin here.
    assert any(not x["Notes"].startswith("R&D export") for x in rows)


def test_sig_and_code_handle_na():
    import pandas as pd
    assert B.sig(pd.NA, D) == "R&D export · 2026-10-28"      # no "<NA>" leak
    assert B._code(pd.NA) == ""                              # NA id -> skipped, not "<NA>"


def test_micro_fk_no_orphans():
    r = _res()
    years = [2024, 2025, 2026]
    dirs = B.cleaned_dirs(REPO)
    samples = B.build_samples(dirs, r, D, years)
    sample_codes = {row["Sample Code"] for row in samples}
    micro = B.build_tests_micro(dirs, r, D, years)
    assert micro, "expected micro test rows"
    # the barcode/sample_id key fix must link the vast majority (was 16% pre-fix)
    linked = [t for t in micro if t["Sample Code"] in sample_codes]
    assert len(linked) >= 0.95 * len(micro), f"only {len(linked)}/{len(micro)} micro tests linked"
    # and the FK-integrity filter must leave ZERO orphans in the shipped set
    kept = B.drop_orphan_tests(samples, micro, r)
    assert all(t["Sample Code"] in sample_codes for t in kept)
    assert len(kept) == len(linked)


def test_end_to_end_workbook():
    import openpyxl, json, tempfile
    r = _res()
    years = [2024, 2025, 2026]
    dirs = B.cleaned_dirs(REPO)
    samples = B.build_samples(dirs, r, D, years)
    tests = (B.build_tests_micro(dirs, r, D, years)
             + B.build_tests_pesticides(dirs, r, D, years)
             + B.build_tests_panels(dirs, r, D, years))
    d = Path(tempfile.mkdtemp())
    xlsx, js = d / "out.xlsx", d / "m.json"
    B.write_workbook(samples, tests, xlsx)
    B.write_manifest(samples, tests, r, js, D)
    wb = openpyxl.load_workbook(xlsx)
    assert wb.sheetnames == ["Samples", "Sample Tests"]
    assert [c.value for c in wb["Samples"][1]] == B.SAMPLES_COLUMNS
    man = json.loads(js.read_text())
    assert man["counts"]["samples"] == len(samples)
    assert "unmatched" in man and "signature" in man


if __name__ == "__main__":
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            fn(); print(f"  ok {n}")
    print("build_export: all passed")
