"""Historical upgrade (ASIDE) — lift GSO coverage on the recovered historical
micro years inside the retrieved-data archive, without touching live or source.

Design: the naive recipe (assign names, then enrich_wide) *overwrites*
gso_code_canonical wholesale and types every uncoded row as a swab — it
regresses ~270 already-coded rows and mislabels ~3,600 real food samples.
Instead this is an ADDITIVE lift: reuse enrich_gso's learned-map logic on a
throwaway scratch copy, then only FILL rows that are currently uncoded (an
existing code is never erased) and never fabricate swab typing.

Writes only under retrieved-data/. Reads live microbiology/cleaned/ read-only.
Run: microbiology/.venv/bin/python retrieved-data/scripts/upgrade_historical.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parents[1]          # retrieved-data/
REPO = OUT.parent.parent                            # repo root (retrieved-data now under data/)
MICRO_DIR = OUT / "data" / "micro"
GAPS_DIR = OUT / "gaps"
SUMMARY = OUT / "upgrade_summary.json"
OVERRIDES_CSV = OUT / "maps" / "gso_name_overrides.csv"   # user-supplied, optional
LONG24 = REPO / "departments" / "microbiology" / "cleaned" / "data2024_long.parquet"

HIST_MICRO_YEARS = [2018, 2019, 2020, 2023]

sys.path.insert(0, str(REPO / "departments" / "microbiology" / "scripts"))
import enrich_gso as eg  # noqa: E402

_SWAB_KW = ("مسح", "swab")  # مسحة / مسحه / مسحات all contain مسح


def is_swab_name(name) -> bool:
    """True when the sample name is an environmental swab (legitimately has no
    GSO code, so it must be excluded from the uncoded-gaps list)."""
    if not isinstance(name, str):
        return False
    n = name.casefold()
    return any(k in n for k in _SWAB_KW)


def additive_fill(base: pd.Series, enriched: pd.Series) -> pd.Series:
    """Merge policy: keep every existing (recovery) code; fill only the nulls
    from the name-map enrichment. An existing code is never overwritten."""
    base = base.reset_index(drop=True)
    enriched = enriched.reset_index(drop=True)
    return base.where(base.notna(), enriched)


def apply_gso_overrides(path: Path, overrides_csv: Path) -> int:
    """Set gso_code_canonical from a user map (sample_name,gso_code) by
    normalized-name match. No-op (returns 0, writes nothing) if the file is
    absent. User overrides win over any existing code."""
    overrides_csv = Path(overrides_csv)
    if not overrides_csv.exists():
        return 0
    ov = pd.read_csv(overrides_csv)
    m = {}
    for r in ov.itertuples(index=False):
        key = eg._norm_name_2025(getattr(r, "sample_name"))
        if key:
            m[key] = getattr(r, "gso_code")
    df = pd.read_parquet(path)
    canon = list(df["gso_code_canonical"])
    n = 0
    for i, nm in enumerate(df["sample_name"]):
        key = eg._norm_name_2025(nm)
        if key in m:
            canon[i] = m[key]
            n += 1
    df["gso_code_canonical"] = pd.array(canon, dtype="string")
    df.to_parquet(path, compression="zstd", index=False)
    return n


def _enrich_scratch(year: int, codes_map: dict) -> pd.Series:
    """Run the learned-name GSO assignment on a THROWAWAY copy and return the
    enriched canonical codes (positional). The scratch copy's swab typing and
    category stomping are discarded — only the codes come back."""
    src = MICRO_DIR / f"micro_{year}.parquet"
    df0 = pd.read_parquet(src)
    with tempfile.TemporaryDirectory() as td:
        scratch = Path(td) / f"micro_{year}.parquet"
        df0.to_parquet(scratch, compression="zstd", index=False)
        eg.assign_2025_codes_by_name(scratch, LONG24)
        eg.enrich_wide(scratch, codes_map, str(year), derive_categories=True)
        return pd.read_parquet(scratch)["gso_code_canonical"].reset_index(drop=True)


def _derive_gso_fields(df: pd.DataFrame, codes_map: dict) -> None:
    """Re-derive the GSO name/category lookup columns from the merged canonical
    code (coded rows get names; uncoded rows stay null). category_canonical /
    sample_type are deliberately left untouched — no false swab typing."""
    canon = list(df["gso_code_canonical"])

    def lk(field):
        return [codes_map.get(c, {}).get(field) if pd.notna(c) else None for c in canon]

    df["gso_product_name_en"] = pd.array(lk("name_en"), dtype="string")
    df["gso_product_name_ar"] = pd.array(lk("name_ar"), dtype="string")
    df["gso_category_letter"] = pd.array(lk("category_letter"), dtype="string")
    df["gso_category_name_en"] = pd.array(lk("category_name_en"), dtype="string")
    df["gso_sub_products_ar"] = pd.array(lk("sub_products_ar"), dtype="string")


def lift_gso_micro(years: list[int]) -> dict[int, tuple[float, float]]:
    """Additively lift GSO coverage on each historical micro year's archive
    copy. Returns {year: (coverage_before, coverage_after)}."""
    codes_map, _ = eg.load_reference()
    result: dict[int, tuple[float, float]] = {}
    for y in years:
        p = MICRO_DIR / f"micro_{y}.parquet"
        if not p.exists():
            print(f"  {y}: archive copy missing — skipped (run build_retrieved.py first)")
            continue
        before = float(pd.read_parquet(p, columns=["gso_code_canonical"])
                       ["gso_code_canonical"].notna().mean())
        apply_gso_overrides(p, OVERRIDES_CSV)          # user overrides first (if any)
        df = pd.read_parquet(p)
        enriched = _enrich_scratch(y, codes_map)
        merged = additive_fill(df["gso_code_canonical"], enriched)
        df["gso_code_canonical"] = pd.array(list(merged), dtype="string")
        _derive_gso_fields(df, codes_map)
        df.to_parquet(p, compression="zstd", index=False)
        after = float(df["gso_code_canonical"].notna().mean())
        result[y] = (round(before, 4), round(after, 4))
        print(f"  {y}: GSO {before*100:.1f}% -> {after*100:.1f}%  (n={len(df)})")
    return result


def write_gso_gaps(years: list[int]) -> int:
    """Write gaps/gso_uncoded.csv (sample_name,row_count desc) for rows still
    uncoded after the lift, excluding environmental swabs. Returns distinct
    uncoded names."""
    GAPS_DIR.mkdir(parents=True, exist_ok=True)
    frames = []
    for y in years:
        p = MICRO_DIR / f"micro_{y}.parquet"
        if not p.exists():
            continue
        df = pd.read_parquet(p, columns=["sample_name", "gso_code_canonical"])
        unc = df[df["gso_code_canonical"].isna()]
        unc = unc[~unc["sample_name"].map(is_swab_name)]
        frames.append(unc[["sample_name"]])
    out = GAPS_DIR / "gso_uncoded.csv"
    if not frames or not len(pd.concat(frames)):
        pd.DataFrame({"sample_name": [], "row_count": []}).to_csv(out, index=False)
        return 0
    allu = pd.concat(frames)
    agg = (allu.groupby("sample_name").size().reset_index(name="row_count")
           .sort_values("row_count", ascending=False))
    agg.to_csv(out, index=False, encoding="utf-8")
    return int(agg["sample_name"].nunique())


def main() -> int:
    years = [y for y in HIST_MICRO_YEARS if (MICRO_DIR / f"micro_{y}.parquet").exists()]
    print(f"Historical GSO lift (aside) — micro years {years}")
    cov = lift_gso_micro(years)
    uncoded = write_gso_gaps(years)
    summary = {"micro": {str(y): {"gso_before": b, "gso_after": a}
                         for y, (b, a) in cov.items()}}
    SUMMARY.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {SUMMARY.name}; {uncoded} distinct uncoded names -> gaps/gso_uncoded.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
