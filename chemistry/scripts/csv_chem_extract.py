"""Extract the 2026 CHEMISTRY results that are mixed into the microbiology
SENAITE Sample-*.csv exports (drive subfolder) and pivot them into the per-
section wide xlsx layout clean_chemistry.py ingests.

The Sample CSVs are long-format (one row per test) and combine micro + chem
tests per sample. The chem tests belong in the chemistry dashboard:
  water_analysis  — pH, nitrate, chloride, hardness, TDS, conductivity, ...
  honey           — moisture, HMF, sucrose/fructose/glucose, acidity, sensory
  food_chemistry  — moisture, concentration, sensory
  pesticides      — detected pesticide residues (long format)

No date column exists; the month comes from the barcode (…-26-07-… = Jul 2026),
so each sample is stamped the 1st of that month (flagged day_approximate by a
caller, consistent with the micro treatment). Location is absent in these
exports, so sector stays null (same as the aflatoxin 2026 data).

Run: microbiology/.venv/bin/python chemistry/scripts/csv_chem_extract.py
"""
from __future__ import annotations

import calendar
import csv
import glob
import re
import sys
from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parent.parent          # chemistry/
SRC_GLOB = str(ROOT.parent / "microbiology" / "2026-original" / "2026" / "source_csv" / "Sample-*.csv")
OUT_DIR = ROOT / "raw" / "2026" / "drive_chem"

_BC = re.compile(r"^[A-Z]+-[A-Z]+-(\d\d)-(\d\d)-\d+$")

# CSV test-name -> (section, schema header to write). Only chem tests listed;
# anything not here is micro and ignored by this extractor.
WATER = {
    "Temperature C": "Temperature C", "PH": "pH", "Electrical conductivity": "Electrical conductivity",
    "Total dissolved salt TDS ppm": "Total dissolved salt TDS", "Dissolved Oxygen": "Dissolved Oxygen",
    "Turbidity (NTU)": "Turbidity", "Free chlorine": "Free chlorine", "total chlorine": "total chlorine",
    "Total Hardness": "total hardness", "Total Alkalinity": "total alkalinity", "Carbonate": "Carbonate",
    "Floride": "floride", "Chloride": "chloride", "Nitrite": "nitrite", "Bromide": "bromide",
    "Nitrate": "nitrate", "Phosphate": "phosphate", "Sulphate": "sulphate", "Sodium": "sodium",
    "Ammonium": "ammonium", "Potassium": "potassium", "Magnesium": "magnesium", "Calcium": "calicum",
}
HONEY = {
    "Moisture": "Moisture", "HMF": "HMF %", "Maltose": "Maltose", "Fructose + Glucose": "(Glucose + Fructose) %",
    "Fructose": "Fructose %", "Sucrose": "Sucrose", "Glucose": "Glucose %", "Acidity": "الحموضه",
    "Concentration": "Concentration", "Sensory Tests": "اختبارات حسية",
}
FOOD = {
    "Moisture": "Moisture", "Concentration": "Concentration", "Sensory Tests": "اختبار حسي القوام",
}
# which CSV tests mark a sample as belonging to each section
SECTIONS = {
    "water_analysis": WATER,
    "honey": HONEY,
    "food_chemistry": FOOD,
}
# honey samples (sugar panel) must win over food_chemistry (both have Moisture);
# a sample is honey if it has any honey-specific sugar test.
HONEY_MARKERS = {"HMF", "Maltose", "Fructose + Glucose", "Fructose", "Sucrose", "Glucose"}
WATER_MARKERS = set(WATER) - {"Temperature C"}   # temperature alone isn't enough

VALID_TOK = "Matching"
INVALID_TOK = "Not Matching"


def month_from_barcode(bc):
    m = _BC.match(str(bc).strip())
    return (2000 + int(m.group(1)), int(m.group(2))) if m else None


def parse_samples(csv_path: Path) -> list[dict]:
    """One dict per sample: barcode, sample_type, sample_name, (year,month),
    and tests={test_name: {'result','limit','validity'}}."""
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    out, cur = [], None
    for r in rows[2:]:
        if len(r) >= 16 and _BC.match(str(r[0]).strip()):
            cur = {"barcode": r[0].strip(), "sample_type": str(r[3]).strip(),
                   "sample_name": str(r[4]).strip(), "ym": month_from_barcode(r[0]),
                   "tests": {}}
            out.append(cur)
            _add_test(cur, r[8], r[9], r[10], r[14] if len(r) > 14 else "")
        elif len(r) == 10 and cur is not None:
            _add_test(cur, r[3], r[4], r[5], r[9])
    return out


def _add_test(sample, test, limit, result, validity):
    t = str(test).strip()
    if t:
        sample["tests"][t] = {"result": str(result).strip(), "limit": str(limit).strip(),
                              "validity": str(validity).strip()}


def _section_of(sample) -> str | None:
    ts = set(sample["tests"])
    if ts & HONEY_MARKERS:
        return "honey"
    if ts & WATER_MARKERS:
        return "water_analysis"
    if ts & set(FOOD):
        return "food_chemistry"
    return None


def _sample_validity(sample, test_map) -> str:
    """Aggregate the section's per-test verdicts: invalid if any Not Matching."""
    verdicts = [sample["tests"][t]["validity"] for t in sample["tests"] if t in test_map]
    if any(v == INVALID_TOK for v in verdicts):
        return INVALID_TOK
    return VALID_TOK if any(v == VALID_TOK for v in verdicts) else ""


def build_section_xlsx(section: str, samples: list[dict], out_path: Path) -> int:
    """Write the section's samples into a wide, clean_chemistry-ingestible xlsx
    (one sheet per month). Returns sample count."""
    tmap = SECTIONS[section]
    headers = ["Sampling Date", "Sample ID", "Sample Name", "Sample Category",
               "Valid/ Invalid"] + list(dict.fromkeys(tmap.values()))
    by_month: dict[tuple, list[dict]] = {}
    for s in samples:
        if _section_of(s) != section or s["ym"] is None:
            continue
        by_month.setdefault(s["ym"], []).append(s)
    if not by_month:
        return 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    n = 0
    # honey is a single-sheet section (schema only_sheets:["Honey"]); everything
    # else uses monthly sheets. Single-sheet derives the month from each row's date.
    single = {"honey": "Honey"}.get(section)
    groups = {single: [s for m in sorted(by_month) for s in by_month[m]]} if single \
        else {f"{calendar.month_abbr[mo]}-{yr}": by_month[(yr, mo)] for (yr, mo) in sorted(by_month)}
    for sheet_name, sheet_samples in groups.items():
        ws = wb.create_sheet(sheet_name)
        for j, h in enumerate(headers, start=1):
            ws.cell(row=1, column=j, value=h)
        rr = 2
        for s in sheet_samples:
            syr, smo = s["ym"]
            vals = {"Sampling Date": f"01/{smo:02d}/{syr}", "Sample ID": s["barcode"],
                    "Sample Name": s["sample_name"], "Sample Category": s["sample_type"],
                    "Valid/ Invalid": _sample_validity(s, tmap)}
            for csv_test, header in tmap.items():
                if csv_test in s["tests"]:
                    vals[header] = s["tests"][csv_test]["result"]
            for j, h in enumerate(headers, start=1):
                if h in vals and vals[h] != "":
                    ws.cell(row=rr, column=j, value=vals[h])
            rr += 1
            n += 1
    wb.save(out_path)
    return n


def main() -> int:
    samples = []
    for f in sorted(glob.glob(SRC_GLOB)):
        samples += parse_samples(Path(f))
    print(f"parsed {len(samples)} samples from {len(glob.glob(SRC_GLOB))} CSVs")
    for section in SECTIONS:
        out = OUT_DIR / f"{section}_2026.xlsx"
        n = build_section_xlsx(section, samples, out)
        print(f"  {section}: {n} samples -> {out.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
