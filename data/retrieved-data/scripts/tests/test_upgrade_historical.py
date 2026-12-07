"""Plain-assert tests for the historical GSO lift (aside, additive, no regression).
Run: microbiology/.venv/bin/python retrieved-data/scripts/tests/test_upgrade_historical.py
"""
import json
import sys
import tempfile
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
import upgrade_historical as U  # noqa: E402


# --- pure merge policy: existing codes preserved, nulls filled, never regress ---
def test_additive_fill_preserves_existing_and_fills_nulls():
    base = pd.Series(["K-1", None, "G-2", None])
    enriched = pd.Series(["P-4", "L-9", None, None])
    out = U.additive_fill(base, enriched)
    assert list(out[:3]) == ["K-1", "L-9", "G-2"]       # base kept, null filled
    assert out.isna().tolist() == [False, False, False, True]  # both-null stays null
    assert int((base.notna() & out.isna()).sum()) == 0  # no row lost its code


def test_additive_fill_base_wins_on_conflict():
    # existing (recovery) code must never be overwritten by a name-map guess
    assert list(U.additive_fill(pd.Series(["K-1"]), pd.Series(["P-4"]))) == ["K-1"]


# --- swab detection: real swabs are not codeable and must be excluded from gaps ---
def test_is_swab_name_detects_arabic_and_english():
    assert U.is_swab_name("مسحة سطح") is True
    assert U.is_swab_name("مسحه") is True
    assert U.is_swab_name("Surface Swab") is True
    assert U.is_swab_name("دجاج مشوي") is False
    assert U.is_swab_name(None) is False


def test_apply_gso_overrides_sets_code_by_name():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "micro.parquet"
        pd.DataFrame({
            "sample_name": ["زبادي طازج", "something else"],
            "gso_code_canonical": pd.array([None, None], dtype="string"),
        }).to_parquet(p)
        csv = Path(td) / "ov.csv"
        csv.write_text("sample_name,gso_code\nزبادي طازج,K-1\n", encoding="utf-8")
        n = U.apply_gso_overrides(p, csv)
        assert n == 1
        out = pd.read_parquet(p)
        assert out.loc[out["sample_name"] == "زبادي طازج", "gso_code_canonical"].iloc[0] == "K-1"
    # absent file is a no-op, not an error
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "micro.parquet"
        pd.DataFrame({"sample_name": ["x"], "gso_code_canonical": pd.array([None], dtype="string")}).to_parquet(p)
        assert U.apply_gso_overrides(p, Path(td) / "missing.csv") == 0


# --- integration against the real archive copy (additive + idempotent) ---
def test_lift_gso_micro_lifts_and_never_regresses():
    arch = U.MICRO_DIR / "micro_2023.parquet"
    before = pd.read_parquet(arch)["gso_code_canonical"]
    res = U.lift_gso_micro([2023])
    after = pd.read_parquet(arch)["gso_code_canonical"]
    b, a = res[2023]
    assert a >= 0.45                                   # achieved ~0.586 in the spike
    assert a >= b                                      # monotonic, never drops
    assert int((before.notna() & after.isna()).sum()) == 0  # no existing code lost


def test_lift_gso_micro_no_false_swabs():
    U.lift_gso_micro([2023])
    df = pd.read_parquet(U.MICRO_DIR / "micro_2023.parquet")
    uncoded = df[df["gso_code_canonical"].isna()]
    assert int((uncoded["sample_type"] == "swab").sum()) == 0


def test_lift_gso_micro_idempotent():
    U.lift_gso_micro([2023])
    a1 = pd.read_parquet(U.MICRO_DIR / "micro_2023.parquet")["gso_code_canonical"].notna().mean()
    U.lift_gso_micro([2023])
    a2 = pd.read_parquet(U.MICRO_DIR / "micro_2023.parquet")["gso_code_canonical"].notna().mean()
    assert abs(a1 - a2) < 1e-9


def test_write_gso_gaps_excludes_swabs():
    U.lift_gso_micro([2023])
    U.write_gso_gaps([2023])
    gaps = U.GAPS_DIR / "gso_uncoded.csv"
    assert gaps.exists()
    g = pd.read_csv(gaps)
    assert not g["sample_name"].map(U.is_swab_name).any()


def test_main_writes_summary_and_leaves_live_untouched():
    import subprocess
    live = ["departments/microbiology/cleaned", "departments/chemistry/cleaned", "data/Lims-data-retrived/cleaned_recovery"]
    repo = HERE.parents[4]
    before = subprocess.run(["git", "status", "--porcelain", *live], cwd=repo,
                            capture_output=True, text=True).stdout
    U.main()
    after = subprocess.run(["git", "status", "--porcelain", *live], cwd=repo,
                           capture_output=True, text=True).stdout
    assert before == after, "live/source parquets must be byte-untouched by the upgrade"
    s = json.loads((U.OUT / "upgrade_summary.json").read_text())
    assert "micro" in s
    assert s["micro"]["2023"]["gso_after"] >= s["micro"]["2023"]["gso_before"]
    assert s["micro"]["2023"]["gso_after"] >= 0.45


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok {fn.__name__}")
    print(f"\n{len(fns)} passed")
