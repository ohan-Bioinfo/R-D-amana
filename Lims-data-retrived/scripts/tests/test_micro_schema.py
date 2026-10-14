import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import importlib, pandas as pd
clean = importlib.import_module("10_clean_micro")
EXIST = pd.read_parquet(os.path.join(os.path.dirname(__file__),
        "../../../microbiology/cleaned/data2024.parquet"))

def main():
    wide, long = clean.build_year(2023)   # a delivered year with plenty of micro rows
    # schema parity: every existing wide column present with same dtype (ignore appended review_state)
    for c in EXIST.columns:
        assert c in wide.columns, f"missing wide column {c}"
        assert str(wide[c].dtype) == str(EXIST[c].dtype), f"{c}: {wide[c].dtype} vs {EXIST[c].dtype}"
    assert "review_state" in wide.columns
    # one wide row per micro sample in 2023
    assert wide["barcode"].is_unique, "wide must be one row per sample"
    # failure logic sanity: above-max rows produce is_failure True somewhere
    assert wide["is_failure"].fillna(False).any()
    # long result_numeric numeric dtype
    assert str(long["result_numeric"].dtype) == "Float64"
    print("test_micro_schema OK rows:", len(wide), len(long))

if __name__ == "__main__":
    main()
