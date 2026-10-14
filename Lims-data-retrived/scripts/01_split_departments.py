import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_paths as P
import section_map as SM
import pandas as pd

def _sample_year() -> pd.Series:
    s = P.raw("Samples")[["SampleID", "DateSampled"]].copy()
    s = s[s["SampleID"].notna()]  # 4 null-ID rows; excluded from lookup, not from results
    dt = pd.to_datetime(s["DateSampled"], errors="coerce", utc=True)
    s["year"] = dt.dt.tz_convert("Asia/Riyadh").dt.year.astype("Int64")
    return s.set_index("SampleID")["year"]

def load_split() -> pd.DataFrame:
    r = P.raw("Results").copy()
    ds = r["Category"].map(SM.classify_category)      # Series of (dept, section) tuples
    r["dept"] = ds.map(lambda t: t[0])
    r["section"] = ds.map(lambda t: t[1])
    r["review_state"] = r["ReviewState"]
    yr = _sample_year()
    r["year"] = r["SampleID"].map(yr).astype("Int64")
    return r

def main():
    df = load_split()
    df.to_parquet(P.RAW / "_results_split.parquet")
    print("dept counts:\n", df["dept"].value_counts())
    print("rows:", len(df))

if __name__ == "__main__":
    main()
