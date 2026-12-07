import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_paths as P
import pandas as pd

def main():
    P.RAW.mkdir(parents=True, exist_ok=True)
    xl = pd.ExcelFile(P.WORKBOOK)
    for sheet in xl.sheet_names:
        df = xl.parse(sheet)
        df.columns = [str(c) for c in df.columns]
        df = df.astype("string")   # raw strings; no type coercion yet
        df.to_parquet(P.RAW / f"{sheet}.parquet")
        print(f"{sheet}: {df.shape}")
    print("DONE")

if __name__ == "__main__":
    main()
