"""Build the normalized GSO 382:2021 MRL reference database.

Reads the converted master CSV (Category, Substance, Commodity, MRL, Remark) and
emits a parquet with one row per (substance, commodity) carrying a parsed numeric
MRL plus provenance/flags. Unparseable or prohibited limits keep mrl_mgkg = None
and are flagged rather than guessed.

Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/build_mrl_db.py
"""
from __future__ import annotations
import re
from pathlib import Path

import pandas as pd

SOURCE = "GSO 382:2021"
VERSION = "2021"
_UNIT_RE = re.compile(r"\s*mg\s*/\s*kg\s*$", re.IGNORECASE)
_NUM_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")

REF_CSV = Path(__file__).resolve().parents[1] / "reference" / "gso_382_2021_mrl.csv"
OUT_PARQUET = Path(__file__).resolve().parents[1] / "reference_db" / "gso_mrl_2021.parquet"


def parse_mrl(raw: str) -> tuple[float | None, bool, bool]:
    """(mrl_mgkg, is_prohibited, is_unparseable).

    "X mg/kg" -> (X, False, False); "Prohibited" -> (None, True, False);
    anything that is not a single clean number after stripping the unit
    (blank, "undefined", thousands-comma "1,000") -> (None, False, True).
    """
    s = ("" if raw is None else str(raw)).strip()
    if s.lower() == "prohibited":
        return (None, True, False)
    body = _UNIT_RE.sub("", s).strip()
    if _NUM_RE.match(body):
        return (float(body), False, False)
    return (None, False, True)


def build_dataframe(ref_csv_path: str | Path = REF_CSV) -> pd.DataFrame:
    src = pd.read_csv(ref_csv_path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    recs, mrl_vals = [], []
    for r in src.itertuples(index=False):
        mrl, prohibited, unparseable = parse_mrl(r.MRL)
        mrl_vals.append(mrl)
        remark = (r.Remark or "").strip()
        recs.append({
            "category": r.Category,
            "substance": r.Substance,
            "commodity": r.Commodity,
            "mrl_raw": r.MRL,
            "is_lod": "limit of determination" in remark.lower(),
            "is_prohibited": prohibited,
            "is_unparseable": unparseable,
            "remark": remark,
            "source": SOURCE,
            "version": VERSION,
        })
    df = pd.DataFrame.from_records(recs)
    # Build mrl_mgkg as an explicit object Series so real None (not NaN) survives —
    # "no numeric limit" (prohibited / unparseable) must stay distinguishable.
    df.insert(3, "mrl_mgkg", pd.Series(mrl_vals, dtype=object))
    return df


def main() -> None:
    df = build_dataframe()
    OUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT_PARQUET, index=False)
    print(f"wrote {OUT_PARQUET}  ({len(df)} rows, "
          f"{int(df.mrl_mgkg.notna().sum())} numeric MRLs, "
          f"{int(df.is_prohibited.sum())} prohibited, "
          f"{int(df.is_unparseable.sum())} unparseable, "
          f"{int(df.is_lod.sum())} LOD-level)")


if __name__ == "__main__":
    main()
