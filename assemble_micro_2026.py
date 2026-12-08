"""Assemble microbiology 2026 = SENAITE recovery (Jan–Mar) + lab CSV exports (Apr–Oct).

The lab's daily RE reports cover Jan–Mar only partially; the SENAITE recovery dump
(data/Lims-data-retrived/_extract/micro/) holds the complete, authoritative Jan–Mar
micro (1,781 samples, keyed by SampleID → locatable from the master). The lab
SENAITE Sample CSVs provide Apr–Oct (source_file "CSV-YYYY-MM.xlsx"). This replaces
the partial RE Jan–Mar with the recovery version and keeps the CSV months.

Idempotent: keeps only CSV-* rows from the current output (drops any prior RE- or
recovery rows) and re-adds the recovery, so re-running is safe.

Run: departments/microbiology/.venv/bin/python assemble_micro_2026.py
Then: recover_locations.py 2026  (locates the recovery Jan–Mar via SampleID↔master)
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
REC = ROOT / "data" / "Lims-data-retrived" / "_extract" / "micro"
LIVE = ROOT / "departments" / "microbiology" / "cleaned"


def union_concat(frames: list[pd.DataFrame]) -> pd.DataFrame:
    cols: list[str] = []
    for f in frames:
        for c in f.columns:
            if c not in cols:
                cols.append(c)
    return pd.concat([f.reindex(columns=cols) for f in frames], ignore_index=True)


def assemble() -> None:
    for live_name, rec_name in [("data2026.parquet", "micro_wide_2026.parquet"),
                                ("data2026_long.parquet", "micro_long_2026.parquet")]:
        cur = pd.read_parquet(LIVE / live_name)
        lab_csv = cur[cur["source_file"].astype(str).str.startswith("CSV-")]
        rec = pd.read_parquet(REC / rec_name)
        out = union_concat([rec, lab_csv])
        out.to_parquet(LIVE / live_name, index=False)
        print(f"  {live_name}: recovery {len(rec)} (Jan–Mar) + lab CSV {len(lab_csv)} (Apr–Oct) = {len(out)}")


if __name__ == "__main__":
    assemble()
