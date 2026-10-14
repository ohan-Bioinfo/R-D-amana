import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import importlib, pandas as pd
clean = importlib.import_module("20_clean_chem")
BASE = os.path.join(os.path.dirname(__file__), "../../../chemistry/cleaned")

def cols(section):
    return list(pd.read_parquet(f"{BASE}/chem_{section}_2024.parquet").columns)

def main():
    # heavy_metals 2019 has 1172 rows — a solid delivered-year section
    df = clean.build_section_year("heavy_metals", 2019)
    want = cols("heavy_metals")
    for c in want:
        assert c in df.columns, f"missing column {c}"
    assert "review_state" in df.columns
    # value/nd/limit triple populated for arsenic somewhere
    assert df["arsenic_value"].notna().any()
    # pesticides long: one row per (sample, pesticide)
    pes = clean.build_section_year("pesticides", 2019)
    assert "pesticide_name" in pes.columns and "exceeds_limit" in pes.columns
    assert len(pes) >= pes["sample_id"].nunique()
    print("test_chem_schema OK")

if __name__ == "__main__":
    main()
