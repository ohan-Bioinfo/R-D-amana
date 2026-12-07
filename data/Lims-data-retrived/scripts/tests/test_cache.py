import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lib_paths as P

def main():
    assert P.RAW.exists(), "run 00_cache_sheets.py first"
    s = P.raw("Samples")
    assert len(s) == 49264, f"Samples rows = {len(s)}"
    assert "SampleID" in s.columns
    r = P.raw("Results")
    assert len(r) == 227599, f"Results rows = {len(r)}"
    assert {"Category", "Keyword", "Verdict", "Min", "Max"} <= set(r.columns)
    print("test_cache OK")

if __name__ == "__main__":
    main()
