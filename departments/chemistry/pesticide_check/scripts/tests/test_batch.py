"""Task 4 (stateless) tests — batch runner, learn, CLI helpers.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_batch.py
"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path
import openpyxl
from check import run_batch, learn, _parse_conc

HEADERS = ["Sample ID", "Sample Name", "Detected Pesticide Name", "Concentration (ppm)"]
ROWS = [
    ["cit-1", "Orange", "2.4-D", "0.5"],            # Citrus/2.4-D MRL 1.0 -> conforming
    ["", "", "Abamectin", "0.5"],                    # continuation -> Citrus/Abamectin 0.02 -> non_conforming
    ["egg-1", "Eggs", "2.4-D", "ND"],                # not detected -> conforming
    ["unk-1", "Orange", "Zzzunknownpesticide", "0.5"],  # unmatched substance -> needs_review
    ["cit-2", "Lemon", "2.4-D", "2.0"],              # Citrus/2.4-D 1.0, 2.0> -> non_conforming
]


def _xlsx(rows, headers, path):
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    wb.save(path)


def test_run_batch_summary():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"; _xlsx(ROWS, HEADERS, p)
        res = run_batch(str(p))
        assert res["summary"] == {"conforming": 2, "non_conforming": 2, "needs_review": 1}, res.get("summary") or res

def test_run_batch_is_stateless():
    # No server-side persistence: result is just rows + summary, no batch id / file.
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"; _xlsx(ROWS, HEADERS, p)
        res = run_batch(str(p))
        assert set(res.keys()) == {"rows", "summary"}

def test_continuation_forward_fill():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"; _xlsx(ROWS, HEADERS, p)
        res = run_batch(str(p))
        row2 = res["rows"][1]
        assert row2["commodity_matched"] == "Citrus fruits" and row2["sample_id"] == "cit-1"

def test_missing_required_column_rejected():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"
        _xlsx([["cit-1", "Orange", "2.4-D"]], ["Sample ID", "Sample Name", "Detected Pesticide Name"], p)
        res = run_batch(str(p))
        assert "error" in res and "Concentration" in res["error"]

def test_non_xlsx_rejected():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.txt"; p.write_text("not a workbook")
        res = run_batch(str(p))
        assert "error" in res

def test_parse_conc_nd_variants():
    for tok in ["ND", "nd", "N.D.", "Nd", "<LOQ", "< LOD", "غير موجود"]:
        val, is_nd = _parse_conc(tok)
        assert is_nd is True, f"{tok!r} should be ND, got {(val, is_nd)}"
    assert _parse_conc("0.5") == (0.5, False)

def test_group_inheritance_lemon_to_citrus():
    # GSO lists 2.4-D under the group "Citrus fruits" (MRL 1.0) and also has a narrow
    # "Lemon" commodity with no 2.4-D row. A lemon sample must inherit the group's
    # MRL, not fall to default-0.01.
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"
        _xlsx([["lem-1", "Lemon", "2.4-D", "0.5"]], HEADERS, p)
        row = run_batch(str(p))["rows"][0]
        assert row["rule"] == "mrl" and str(row["mrl_source"]).startswith("GSO"), row

def test_learn_appends_commodity_and_alias():
    with tempfile.TemporaryDirectory() as d:
        cmap = Path(d) / "cmap.csv"; alias = Path(d) / "alias.csv"
        res = learn([{"type": "commodity", "key": "rocket leaves", "value": "Leafy vegetables"},
                     {"type": "alias", "key": "glyphosat", "value": "Glyphosate"}],
                    cmap_path=cmap, alias_path=alias)
        assert res["learned"] == 2
        assert "rocket leaves" in cmap.read_text(encoding="utf-8") and "Leafy vegetables" in cmap.read_text(encoding="utf-8")
        assert "glyphosat" in alias.read_text(encoding="utf-8") and "Glyphosate" in alias.read_text(encoding="utf-8")


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
