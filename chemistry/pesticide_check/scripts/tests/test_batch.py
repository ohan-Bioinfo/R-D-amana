"""Task 4 tests — batch runner, approve/audit, CLI helpers.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_batch.py
"""
import sys, os, json, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path
import openpyxl
from check import run_batch, approve_batch, BATCHES, _parse_conc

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

def test_approve_writes_audit():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"; _xlsx(ROWS, HEADERS, p)
        bid = run_batch(str(p))["batch_id"]
        approve_batch({"batch_id": bid, "reviewer": "Dr. X", "overrides": [], "new_mappings": []})
        audit = json.loads((BATCHES / bid / "audit.json").read_text(encoding="utf-8"))
        assert audit["reviewer"] == "Dr. X" and "timestamp" in audit

def test_parse_conc_nd_variants():
    # I1: case-insensitive ND, trailing-dot, and <LOQ/<LOD all resolve to not-detected.
    for tok in ["ND", "nd", "N.D.", "Nd", "<LOQ", "< LOD", "غير موجود"]:
        val, is_nd = _parse_conc(tok)
        assert is_nd is True, f"{tok!r} should be ND, got {(val, is_nd)}"
    assert _parse_conc("0.5") == (0.5, False)

def test_approve_rejects_bad_batch_id():
    # I3: path traversal via client-supplied batch_id must be refused.
    res = approve_batch({"batch_id": "../../etc/evil", "reviewer": "x",
                         "overrides": [], "new_mappings": []})
    assert "error" in res

def test_approve_requires_override_reason():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"; _xlsx(ROWS, HEADERS, p)
        bid = run_batch(str(p))["batch_id"]
        res = approve_batch({"batch_id": bid, "reviewer": "x",
                             "overrides": [{"row_index": 0, "verdict": "conforming"}],  # no reason
                             "new_mappings": []})
        assert "error" in res and "reason" in res["error"].lower()

def test_approve_out_of_range_override_no_crash():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"; _xlsx(ROWS, HEADERS, p)
        bid = run_batch(str(p))["batch_id"]
        res = approve_batch({"batch_id": bid, "reviewer": "x",
                             "overrides": [{"row_index": 9999, "verdict": "conforming", "reason": "x"}],
                             "new_mappings": []})
        assert "error" in res  # rejected cleanly, not an IndexError/500

def test_approve_appends_mapping():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"; _xlsx(ROWS, HEADERS, p)
        bid = run_batch(str(p))["batch_id"]
        cmap = Path(d) / "cmap.csv"; cmap.write_text("keyword,gso_commodity\n", encoding="utf-8")
        approve_batch({"batch_id": bid, "reviewer": "X", "overrides": [],
                       "new_mappings": [{"type": "commodity", "key": "rocket", "value": "Leafy vegetables"}]},
                      cmap_path=cmap)
        txt = cmap.read_text(encoding="utf-8")
        assert "rocket" in txt and "Leafy vegetables" in txt


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
