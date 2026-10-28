import sys
from pathlib import Path
import pandas as pd
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
import build_retrieved as B  # noqa: E402


def test_norm_key_strips_r01_and_case():
    assert B.norm_key("AL-0065-R01") == "al-0065"
    assert B.norm_key("al-0065") == "al-0065"
    assert B.norm_key("JUI-0455-r1") == "jui-0455"
    assert B.norm_key(None) == "" and B.norm_key(float("nan")) == ""


def test_micro_key_prefers_barcode():
    assert B.micro_key({"barcode": "UBOT-0582-R01", "sample_id": "010124.xlsx_1"}) == "ubot-0582"
    assert B.micro_key({"barcode": None, "sample_id": "jui-0405-r01"}) == "jui-0405"


def test_union_concat_fills_missing():
    a = pd.DataFrame({"x": [1], "y": [2]})
    b = pd.DataFrame({"y": [3], "z": [4]})
    out = B.union_concat([a, b])
    assert list(out.columns) == ["x", "y", "z"]
    assert len(out) == 2 and pd.isna(out.iloc[1]["x"]) and pd.isna(out.iloc[0]["z"])


if __name__ == "__main__":
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            fn(); print(f"  ok {n}")
    print("build_retrieved: all passed")
