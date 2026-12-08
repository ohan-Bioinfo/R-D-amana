"""Task 5 tests — stdlib server bridge to the venv CLI.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_pesticide_bridge.py
"""
import sys, os, tempfile
from pathlib import Path
REPO = next(a for a in Path(__file__).resolve().parents if (a / "server.py").exists())
sys.path.insert(0, str(REPO))
import openpyxl
import pesticide_bridge as pb

HEADERS = ["Sample ID", "Sample Name", "Detected Pesticide Name", "Concentration (ppm)"]
ROWS = [
    ["cit-1", "Orange", "2.4-D", "0.5"],
    ["", "", "Abamectin", "0.5"],
    ["egg-1", "Eggs", "2.4-D", "ND"],
    ["unk-1", "Orange", "Zzzunknownpesticide", "0.5"],
    ["cit-2", "Lemon", "2.4-D", "2.0"],
]


def _bytes():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "s.xlsx"
        wb = openpyxl.Workbook(); ws = wb.active
        ws.append(HEADERS)
        for r in ROWS:
            ws.append(r)
        wb.save(p)
        return p.read_bytes()


def test_check_roundtrip():
    code, res = pb.check(_bytes(), "s.xlsx")
    assert code == 200, res
    assert res["summary"]["needs_review"] == 1, res["summary"]

def test_bad_bytes_error():
    code, res = pb.check(b"not a workbook", "x.xlsx")
    assert code >= 400 and "error" in res

def test_learn_roundtrip():
    code, res = pb.learn({"mappings": []})
    assert code == 200 and res.get("ok") is True


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
