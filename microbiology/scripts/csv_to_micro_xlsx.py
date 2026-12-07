"""Convert the Apr–Oct 2026 SENAITE micro CSV exports into the minimal xlsx
shape clean_2024.py ingests, so the full 2026 micro year flows through the
existing (validated) daily-report cleaner.

Each CSV is one month of long-format results. Layout (verified across all 7):
  * a 16-field row starts a sample (Barcodes, S.No, GSO Code, Sample Type,
    Sample Name, 10¹,10²,10³, Test, Limits, Results, Vitek,Vidas,RT-PCR,
    Validity, Final Report);
  * following 10-field rows are the sample's remaining tests, with the 5 merged
    sample cells dropped → their fields map to columns [10¹ … Validity].

The CSVs carry no date column — only the month, encoded in the barcode
(`…-26-07-…` = Jul 2026). We therefore stamp every sample with the 1st of that
month (banner `Results of 01/MM/2026`) and clean_2024 flags nothing; a caller
marks these rows `day_approximate` afterwards.

M.S.No (clean_2024's required sample key) is synthesised from S.No.

Run: microbiology/.venv/bin/python microbiology/scripts/csv_to_micro_xlsx.py
"""
from __future__ import annotations

import csv
import glob
import re
import sys
from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parent.parent          # microbiology/
# the original SENAITE exports, preserved in-repo for reproducibility
SRC_GLOB = str(ROOT / "2026-original" / "2026" / "source_csv" / "Sample-*.csv")
OUT_DIR = ROOT / "2026-original" / "2026" / "csv"

_BC = re.compile(r"^[A-Z]+-[A-Z]+-(\d\d)-(\d\d)-\d+$")

# Chemistry tests mixed into these combined SENAITE exports — they belong to the
# chemistry dashboard (see chemistry/scripts/csv_chem_extract.py), not micro, so
# they're skipped here to keep micro test-stats/panel-completeness clean.
CHEM_TESTS = frozenset({
    "Temperature C", "PH", "Electrical conductivity", "Total dissolved salt TDS ppm",
    "Dissolved Oxygen", "Turbidity (NTU)", "Free chlorine", "total chlorine",
    "Total Hardness", "Total Alkalinity", "Carbonate", "Floride", "Chloride",
    "Nitrite", "Bromide", "Nitrate", "Phosphate", "Sulphate", "Sodium",
    "Ammonium", "Potassium", "Magnesium", "Calcium",
    "Moisture", "HMF", "Maltose", "Fructose + Glucose", "Fructose", "Sucrose",
    "Glucose", "diastase enzyme", "Acidity", "Concentration", "Sensory Tests",
    "textures test", "Detection of pesticide residues",
})

# clean_2024 header aliases (exact). Confirmatory Vitek/Vidas/RT-PCR are optional
# and ~always blank here, so omitted.
OUT_HEADERS = ["Barcodes", "M.S.No", "S.No", "GSO code", "Sample Name",
               "10 1", "10 2", "10 3", "Test", "GSO 1016 Limits", "Results",
               "Validity", "Final Report"]


def month_from_barcode(barcode: str):
    m = _BC.match(str(barcode).strip())
    if not m:
        return None
    yy, mm = m.groups()
    return 2000 + int(yy), int(mm)


def parse_records(data_rows) -> list[dict]:
    """Flatten a CSV's data rows (header+subheader already removed) into one
    record per test, each carrying its sample's identity."""
    recs: list[dict] = []
    cur: dict | None = None
    for r in data_rows:
        if not r or not any(str(c).strip() for c in r):
            continue
        if _BC.match(str(r[0]).strip()):                       # new sample (16-field)
            cur = {"barcode": r[0].strip(), "s_no": r[1].strip(),
                   "gso_code": r[2].strip(), "sample_name": r[4].strip(),
                   "final_report": (r[15].strip() if len(r) > 15 else "")}
            if r[8].strip() not in CHEM_TESTS:
                recs.append({**_sample_cols(cur),
                             "conc_10_1": r[5], "conc_10_2": r[6], "conc_10_3": r[7],
                             "test": r[8].strip(), "limit_raw": r[9], "result_raw": r[10],
                             "validity": (r[14].strip() if len(r) > 14 else "")})
        elif cur is not None:                                  # continuation test (10-field)
            g = (r + [""] * 10)[:10]
            if g[3].strip() not in CHEM_TESTS:
                recs.append({**_sample_cols(cur),
                             "conc_10_1": g[0], "conc_10_2": g[1], "conc_10_3": g[2],
                             "test": g[3].strip(), "limit_raw": g[4], "result_raw": g[5],
                             "validity": g[9].strip()})
    return recs


def _sample_cols(cur: dict) -> dict:
    return {"barcode": cur["barcode"], "m_s_no": cur["s_no"], "s_no": cur["s_no"],
            "gso_code": cur["gso_code"], "sample_name": cur["sample_name"],
            "final_report": cur["final_report"]}


def convert(csv_path: Path, out_path: Path) -> int:
    """Write an ingestible xlsx from one monthly CSV. Returns sample count."""
    csv_path, out_path = Path(csv_path), Path(out_path)
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    recs = parse_records(rows[2:])                 # skip header + Vitek/Vidas/RT-PCR subheader
    # resolve the month from the first parseable barcode
    ym = next((month_from_barcode(r["barcode"]) for r in recs
               if month_from_barcode(r["barcode"])), None)
    if ym is None:
        raise ValueError(f"no month-bearing barcode in {csv_path.name}")
    year, month = ym

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Final Report"
    ws.cell(row=1, column=5, value=f"Results of 01/{month:02d}/{year}")   # banner date, col E
    for j, h in enumerate(OUT_HEADERS, start=1):
        ws.cell(row=2, column=j, value=h)
    def _int(v):
        # clean_2024 keeps m_s_no/s_no only when numeric; write real ints
        try:
            return int(str(v).strip())
        except (ValueError, TypeError):
            return None
    for i, rec in enumerate(recs, start=3):
        vals = [rec["barcode"], _int(rec["m_s_no"]), _int(rec["s_no"]), rec["gso_code"],
                rec["sample_name"], rec["conc_10_1"], rec["conc_10_2"], rec["conc_10_3"],
                rec["test"], rec["limit_raw"], rec["result_raw"], rec["validity"],
                rec["final_report"]]
        for j, v in enumerate(vals, start=1):
            ws.cell(row=i, column=j, value=v)
    wb.save(out_path)
    n_samples = len({r["barcode"] for r in recs})
    return n_samples


def main() -> int:
    files = sorted(glob.glob(SRC_GLOB))
    total = 0
    for f in files:
        # name by month so source_file is distinct and flaggable (CSV-YYYY-MM)
        with open(f, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.reader(fh))
        recs = parse_records(rows[2:])
        ym = next((month_from_barcode(r["barcode"]) for r in recs
                   if month_from_barcode(r["barcode"])), None)
        if ym is None:
            print(f"  [skip] {Path(f).name}: no month barcode")
            continue
        out = OUT_DIR / f"CSV-{ym[0]}-{ym[1]:02d}.xlsx"
        n = convert(Path(f), out)
        total += n
        print(f"  {Path(f).name} → {out.name}  ({n} samples, {ym[0]}-{ym[1]:02d})")
    print(f"total {total} samples across {len(files)} monthly CSVs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
