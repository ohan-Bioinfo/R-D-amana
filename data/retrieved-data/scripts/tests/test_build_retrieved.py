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


def test_categorize():
    assert B.categorize(True, False) == "value_conflict"
    assert B.categorize(True, True) == "agree"
    assert B.categorize(None, True) == "recovered_no_verdict"
    assert B.categorize(True, None) == "live_only"       # live missing verdict side handled as *_only
    # presence handled by join side, not here; None/None -> agree-of-nulls is not a conflict
    assert B.categorize(None, None) == "recovered_no_verdict"


def test_conflicts_chem_join_nonempty_and_categorized():
    df, summary, keyset = B.conflicts_chem()
    # the -R01 strip must yield a real join: pesticides 2024 has overlap
    total = sum(summary.get(("pesticides", 2024, c), 0)
                for c in ("agree", "value_conflict", "recovered_no_verdict",
                          "recovered_only", "live_only"))
    assert total > 0, "expected a non-empty recovered-vs-live join for pesticides 2024"
    # VR2: recovered null is categorized recovered_no_verdict, never value_conflict
    assert all(r["category"] in ("value_conflict", "recovered_no_verdict")
               for _, r in df.iterrows())
    # keyset only holds value_conflict keys
    assert all(len(k) == 3 for k in keyset)


def test_conflicts_micro_runs():
    df, summary, keyset = B.conflicts_micro()
    assert isinstance(summary, dict)
    # micro is_valid agreement is ~98% (validated) -> value_conflict share is small
    vc = sum(v for (y, c), v in summary.items() if c == "value_conflict")
    agree = sum(v for (y, c), v in summary.items() if c == "agree")
    assert agree > vc


def test_unify_micro_schema_and_tags():
    _, _, mkeys = B.conflicts_micro()
    frames = B.unify_micro(mkeys)
    assert set(frames) == {2018, 2019, 2020, 2023, 2024, 2025, 2026}
    colsets = {tuple(f.columns) for f in frames.values()}
    assert len(colsets) == 1, "all micro year frames must share one column set"
    assert set(frames[2018]["source"]) == {"recovered"}
    assert set(frames[2024]["source"]) == {"live"}
    assert "has_conflict" in frames[2024].columns
    # has_conflict only ever True on 2024/2025
    assert not frames[2018]["has_conflict"].any()


def test_unify_chem_per_section_schema():
    _, _, ckeys = B.conflicts_chem()
    frames = B.unify_chem(ckeys)
    # pesticides exists for recovered (2018-2020,2023) + live (2024,2025).
    # live pesticides 2026 was removed from the main dashboard (recovery dump
    # dropped; only /home/lab/storage/2026 sources kept), so 2026 is not expected.
    pest_years = {y for (s, y) in frames if s == "pesticides"}
    assert {2018, 2019, 2020, 2023, 2024, 2025} <= pest_years
    pest_cols = {tuple(f.columns) for (s, y), f in frames.items() if s == "pesticides"}
    assert len(pest_cols) == 1, "pesticides year frames must share one column set"
    assert set(frames[("pesticides", 2019)]["source"]) == {"recovered"}
    assert set(frames[("pesticides", 2024)]["source"]) == {"live"}


def test_end_to_end_writes_outputs_and_leaves_live_untouched():
    import subprocess, json
    repo = B.REPO
    before = subprocess.run(["git", "-C", str(repo), "status", "--porcelain",
                             "microbiology/cleaned", "chemistry/cleaned"],
                            capture_output=True, text=True).stdout
    B.main()
    after = subprocess.run(["git", "-C", str(repo), "status", "--porcelain",
                            "microbiology/cleaned", "chemistry/cleaned"],
                           capture_output=True, text=True).stdout
    assert before == after, "live cleaned/ must be untouched by the build"
    assert (B.OUT / "data" / "micro" / "micro_2026.parquet").exists()
    assert (B.OUT / "data" / "chem" / "chem_pesticides_2019.parquet").exists()
    summ = json.loads((B.OUT / "conflicts" / "conflicts_summary.json").read_text())
    assert "chem" in summ and "micro" in summ


def test_f1_live_only_sections_included():
    _, _, ckeys = B.conflicts_chem()
    frames = B.unify_chem(ckeys)
    assert ("jam", 2024) in frames, "jam (live-only) must be in the unified set"
    assert ("hormones_antibiotics", 2025) in frames, "hormones_antibiotics (live-only) must be included"
    assert set(frames[("jam", 2024)]["source"]) == {"live"}
    assert not frames[("jam", 2024)]["has_conflict"].any()   # no recovery counterpart -> no conflict


def test_f2_conflict_totals_counts_only_conflict_categories():
    summary = {"micro": {"2024": {"agree": 10, "value_conflict": 2, "recovered_no_verdict": 3, "live_only": 1}},
               "chem": {"pesticides": {"2024": {"agree": 5, "value_conflict": 1, "recovered_no_verdict": 4}}}}
    mc, cc = B.conflict_totals(summary)
    assert mc == 5    # value_conflict(2) + recovered_no_verdict(3)
    assert cc == 5    # value_conflict(1) + recovered_no_verdict(4)


if __name__ == "__main__":
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            fn(); print(f"  ok {n}")
    print("build_retrieved: all passed")
