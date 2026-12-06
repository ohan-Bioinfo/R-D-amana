"""EU snapshot importer tests.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_build_eu.py
"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pathlib import Path
from build_eu_mrl import build_dataframe

CSV = """Pesticide,Product,MRL (mg/kg)
Boscalid,Apples,2
Chlorpyrifos,Oranges,0.01
"""


def _write(tmp):
    p = Path(tmp) / "eu.csv"; p.write_text(CSV, encoding="utf-8"); return p


def test_eu_rows_and_schema():
    with tempfile.TemporaryDirectory() as d:
        df = build_dataframe(_write(d), version="2026-12")
        assert len(df) == 2
        assert set(["substance", "commodity", "mrl_mgkg", "source", "version",
                    "is_prohibited", "is_lod"]).issubset(df.columns)

def test_eu_source_and_values():
    with tempfile.TemporaryDirectory() as d:
        df = build_dataframe(_write(d), version="2026-12")
        row = df[(df.substance == "Boscalid") & (df.commodity == "Apples")].iloc[0]
        assert row.mrl_mgkg == 2.0
        assert "EU" in row.source and row.version == "2026-12"


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
