"""Tests for the integrated risk-assessment aggregation + model.

Run: departments/microbiology/.venv/bin/python departments/risk/scripts/tests/test_risk_model.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd

import risk_model as M

CENTRAL = "فرع أمانة في المنطقة الوسطى"
EAST = "فرع أمانة في الشرق"


def mk_chem(rows):
    # rows: list of (sample_id, sector, is_valid)
    return pd.DataFrame(rows, columns=["sample_id", "sector", "is_valid"])


def test_chem_sample_failing_one_section_is_noncompliant_once():
    df = mk_chem([("S1", CENTRAL, True), ("S1", CENTRAL, False)])
    s = M.collapse_chem(df)
    assert len(s) == 1
    assert bool(s.iloc[0]["nc"]) is True
    assert bool(s.iloc[0]["known"]) is True


def test_unknown_verdict_excluded_from_denominator():
    # a sample with all-null is_valid is known=False -> not in NC denominator
    df = mk_chem([("S2", EAST, None)])
    s = M.collapse_chem(df)
    assert bool(s.iloc[0]["known"]) is False
    assert M.nc_pct(nc=0, known=0) == 0.0


def test_nc_pct_basic():
    assert M.nc_pct(nc=3, known=12) == 25.0


def test_priority_zero_when_no_spread():
    assert M.priority(10.0, 10.0, 0.0, 0.0) == 0.0


def test_priority_rewards_risk_and_gap():
    # high NC + low coverage should outrank low NC + high coverage
    hi = M.priority(22.0, 5.0, 22.0, 40.0)
    lo = M.priority(8.0, 40.0, 22.0, 40.0)
    assert hi > lo


def test_unmapped_sector_is_unassigned():
    assert M.SECTOR_EN.get("فرع أمانة في مكان آخر") is None
    assert len(M.SECTOR_EN) == 5


def test_allocate_sums_to_target_and_nonnegative():
    secs = M._with_priority([
        {"en": "A", "nc_pct": 22, "cov": 5},
        {"en": "B", "nc_pct": 8, "cov": 40},
    ])
    a = M.allocate(secs, 1000)
    assert all(v >= 0 for v in a.values())
    assert abs(sum(a.values()) - 1000) <= 2


def test_blind_spots_flags_only_micro_light_sectors():
    secs = [{"en": "A", "micro": 1, "total": 10},   # 10% micro -> blind spot
            {"en": "B", "micro": 8, "total": 10},    # 80% micro -> not
            {"en": "C", "micro": 0, "total": 0}]     # empty -> not (no div0)
    assert M.blind_spots(secs) == ["A"]


def test_blind_spots_empty_on_real_data():
    # after the 2024 location recovery, no located sector is <20% micro
    assert M.build_payload()["blind_spots"] == []


def test_norm_muni_strips_baladi_prefix():
    assert M.norm_muni("بلدية العليا") == "العليا"
    assert M.norm_muni("العليا") == "العليا"
    assert M.norm_muni("  بلدية  نمار ") == "نمار"
    assert M.norm_muni(None) is None


def test_payload_has_municipalities_under_each_sector():
    p = M.build_payload()
    for s in p["sectors"]:
        assert "munis" in s and len(s["munis"]) >= 1, s["en"]
        assert all("nc_pct" in m and "total" in m and "estabs" in m for m in s["munis"])
        # municipality totals can't exceed the sector (rows with null muni are dropped)
        assert sum(m["total"] for m in s["munis"]) <= s["total"]


def test_establishments_listed_where_recorded():
    p = M.build_payload()
    any_estab = any(mu["estabs"] for s in p["sectors"] for mu in s["munis"])
    assert any_estab, "no establishments surfaced anywhere"


def test_allocate_empty_when_no_priority():
    secs = M._with_priority([{"en": "A", "nc_pct": 0, "cov": 0}])
    # single sector, zero spread -> priorities all 0 -> empty allocation
    assert M.allocate(secs, 1000) == {}


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok {fn.__name__}")
    print(f"\n{len(fns)} passed")
