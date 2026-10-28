"""Build retrieved-data/: unify recovered (2018-2023) + live (2024-2026) cleaned
parquets into one schema per lab per year, tagged by source, with a
recovered-vs-live conflict report for 2024/2025.
Spec: docs/superpowers/specs/2026-10-28-retrieved-data-design.md
Run: microbiology/.venv/bin/python retrieved-data/scripts/build_retrieved.py"""
from __future__ import annotations
import json
import re
from pathlib import Path
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "retrieved-data"
RECOV = REPO / "Lims-data-retrived" / "cleaned_recovery"
VALID = REPO / "Lims-data-retrived" / "_validation"
MICRO_LIVE = REPO / "microbiology" / "cleaned"
CHEM_LIVE = REPO / "chemistry" / "cleaned"

MICRO_RECOV_YEARS = [2018, 2019, 2020, 2023]
MICRO_LIVE_YEARS = [2024, 2025, 2026]
CHEM_SECTIONS = ["food_chemistry", "pesticides", "aflatoxins", "heavy_metals",
                 "honey", "water_analysis"]
RECOV_YEARS = [2018, 2019, 2020, 2021, 2023]
LIVE_YEARS = [2024, 2025, 2026]

_R01 = re.compile(r"-r0?1$")


def norm_key(v) -> str:
    if v is None:
        return ""
    try:
        if isinstance(v, float) and pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    s = str(v).strip().lower()
    if s in ("", "nan", "<na>", "nat"):
        return ""
    return _R01.sub("", s)


def micro_key(row: dict) -> str:
    return norm_key(row.get("barcode")) or norm_key(row.get("sample_id"))


def chem_src(section: str, year: int, live: bool) -> Path:
    base = CHEM_LIVE if live else RECOV / "chem"
    return base / f"chem_{section}_{year}.parquet"


def union_concat(frames: list[pd.DataFrame]) -> pd.DataFrame:
    cols: list[str] = []
    for f in frames:
        for c in f.columns:
            if c not in cols:
                cols.append(c)
    return pd.concat([f.reindex(columns=cols) for f in frames], ignore_index=True)
