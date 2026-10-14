import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import importlib
split = importlib.import_module("01_split_departments")

def main():
    df = split.load_split()
    assert len(df) == 227599, len(df)
    vc = df["dept"].value_counts().to_dict()
    assert vc.get("micro") == 120937, vc
    assert vc.get("chem") == 106487, vc
    assert vc.get("nonanalytical") == 175, vc
    sec = df[df.dept == "chem"]["section"].value_counts().to_dict()
    assert sec.get("aflatoxins") == 13226, sec
    assert sec.get("food_chemistry") == 42247, sec
    assert sec.get("pesticides") == 11010, sec
    # year present and typed
    assert str(df["year"].dtype) == "Int64"
    print("test_split_departments OK")

if __name__ == "__main__":
    main()
