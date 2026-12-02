"""Turn a flat section-export CSV into the monthly-sheet raw .xlsx layout the
chemistry cleaner expects (chemistry/scripts/clean_chemistry.py).

The lab's section exports arrive as a single CSV with bilingual headers spanning
one or more years. The cleaner, however, iterates monthly sheets of a workbook
(require_monthly_sheet) and keys columns on the English line of each bilingual
header. This tool bridges the two: it keeps only rows sampled in `year`, groups
them into month sheets named like 'Sep-2026', and writes the original bilingual
headers verbatim so header_en() still matches the schema aliases.

Row dates are parsed with the cleaner's own parse_date (day-first), so mixed
forms like '26-09-2026' and '3/10/2026' are read consistently.

Run: microbiology/.venv/bin/python chemistry/scripts/csv_to_raw_xlsx.py \
         "<src.csv>" <year> "<out.xlsx>"
"""
from __future__ import annotations

import calendar
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import parse_date  # noqa: E402


def _sampling_col(cols) -> str:
    for c in cols:
        if str(c).strip().lower().startswith("sampling date"):
            return c
    raise ValueError("no 'Sampling Date' column found in CSV")


def csv_to_raw_xlsx(csv_path: Path, year: int, out_path: Path) -> int:
    """Write rows sampled in `year` from `csv_path` into `out_path`, one sheet
    per sampling month (e.g. 'Sep-2026'). Returns the number of rows written.
    Headers are preserved verbatim (bilingual, with newlines)."""
    csv_path, out_path = Path(csv_path), Path(out_path)
    df = pd.read_csv(csv_path, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    date_col = _sampling_col(df.columns)

    parsed = df[date_col].map(parse_date)
    keep = parsed.map(lambda d: d is not None and d.year == year)
    sub = df[keep].copy()
    months = parsed[keep].map(lambda d: d.month)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(out_path, engine="openpyxl") as xl:
        for m in sorted(months.unique()):
            sheet = f"{calendar.month_abbr[m]}-{year}"      # 'Sep-2026'
            sub[months == m].to_excel(xl, sheet_name=sheet, index=False)
    return int(len(sub))


if __name__ == "__main__":
    src, yr, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    n = csv_to_raw_xlsx(Path(src), yr, Path(out))
    print(f"wrote {n} rows ({yr}) -> {out}")
