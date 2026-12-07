"""Tests for recovering 2026 chem location/sector from the LIMS master Client.

Run: microbiology/.venv/bin/python chemistry/scripts/tests/test_enrich_chem_location.py
"""
import os
import sys
import tempfile
from pathlib import Path

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import enrich_chem_location as E  # noqa: E402


def _frame(ids):
    n = len(ids)
    return pd.DataFrame({
        "sample_id": pd.array(ids, dtype="string"),
        "municipality": pd.array([None] * n, dtype="string"),
        "sector": pd.array([None] * n, dtype="string"),
        "sector_flag": pd.array(["no_municipality"] * n, dtype="string"),
    })


def test_maps_client_to_municipality_and_sector():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "chem_x_2026.parquet"
        _frame(["1-0001-r01", "1-0002-r01", "1-0003-r01", "9-9999-r01"]).to_parquet(p)
        cmap = {
            "1-0001-r01": "بلدية العليا",                 # maps to a sector
            "1-0002-r01": "( Private Sample) عينة خاصة",   # private
            "1-0003-r01": "لجنة مختبرات الوزارة",          # unmapped client
        }
        st = E.enrich_file(p, cmap)
        out = pd.read_parquet(p).set_index("sample_id")
        # mapped بلدية
        assert out.loc["1-0001-r01", "municipality"] == "بلدية العليا"
        assert out.loc["1-0001-r01", "sector"] == "فرع أمانة في المنطقة الوسطى"
        assert pd.isna(out.loc["1-0001-r01", "sector_flag"])
        # private sample → municipality normalised, sector None, flag private
        assert out.loc["1-0002-r01", "municipality"] == "عينة خاصة"
        assert out.loc["1-0002-r01", "sector_flag"] == "private"
        # unmapped client → municipality cleared, flagged no_municipality (not guessed)
        assert pd.isna(out.loc["1-0003-r01", "municipality"])
        assert out.loc["1-0003-r01", "sector_flag"] == "no_municipality"
        # sample not in the master → left untouched
        assert pd.isna(out.loc["9-9999-r01", "municipality"])
        assert st["matched"] == 3


def test_idempotent():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "chem_x_2026.parquet"
        _frame(["1-0001-r01"]).to_parquet(p)
        cmap = {"1-0001-r01": "بلدية العليا"}
        E.enrich_file(p, cmap)
        first = pd.read_parquet(p)
        E.enrich_file(p, cmap)
        second = pd.read_parquet(p)
        assert first.equals(second)


def test_integration_recovers_2026_sectors():
    import os
    food_p = "chemistry/cleaned/chem_food_chemistry_2026.parquet"
    if not os.path.exists(food_p):
        # Recovery-sourced chem 2026 was removed from the main dashboard (only
        # /home/lab/storage/2026 sources kept); the current 2026 chem (aflatoxins/
        # water/honey) isn't in the LIMS master, so there's nothing to enrich here.
        print("  [skip] no recovery-sourced chem 2026 — enricher integration N/A")
        return
    E.main(2026)
    food = pd.read_parquet(food_p)
    recovered = food["sector"].notna() | (food["sector_flag"] == "private")
    assert recovered.mean() > 0.9, recovered.mean()      # location recovered for nearly all
    # aflatoxins are not in the master → must remain unmapped, never fabricated
    afl = pd.read_parquet("chemistry/cleaned/chem_aflatoxins_2026.parquet")
    assert afl["sector"].notna().sum() == 0


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok {fn.__name__}")
    print(f"\n{len(fns)} passed")
