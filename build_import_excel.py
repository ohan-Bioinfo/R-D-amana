"""Build Import-Samples-Live.xlsx — the LIMS import template (Import-Samples.xlsx)
re-filled from the live dashboard data (microbiology/cleaned 2024-2026 +
chemistry/cleaned 2024-2026). Reference/option sheets are copied verbatim from
the template; only 'Samples' and 'Sample Tests' are regenerated.

Run: microbiology/.venv/bin/python build_import_excel.py
"""
from __future__ import annotations
import re
from pathlib import Path
import numpy as np
import pandas as pd
import openpyxl

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "data" / "datatobeexport" / "Import-Samples.xlsx"
OUTPUT = ROOT / "data" / "datatobeexport" / "Import-Samples-Live.xlsx"
MICRO_LIVE = ROOT / "microbiology" / "cleaned"
CHEM_LIVE = ROOT / "chemistry" / "cleaned"
MICRO_YEARS = (2024, 2025, 2026)

MICRO_LAB = "مختبر الميكروبيولوجي"
MICRO_SECTION = "قسم الأحياء الدقيقة"
CHEM_LAB = "مختبر الكيمياء"
CHEM_SECTION_BY_FILE = {
    "food_chemistry": "قسم تحليل كيمياء الأغذية",
    "jam": "قسم تحليل كيمياء الأغذية",
    "honey": "قسم تحليل كيمياء الأغذية",
    "pesticides": "قسم تحليل المبيدات",
    "aflatoxins": "قسم تحليل السموم الفطرية",
    "heavy_metals": "قسم تحليل المعادن الثقيلة",
    "water_analysis": "قسم تحليل كيمياء المياه",
    "hormones_antibiotics": "قسم تحليل المضادات الحيوية والهرمونات",
}
AR_RE = re.compile(r"[\u0600-\u06FF]")
SAMPLES_HEADER = ["Sample Code", "Sample Date", "Sample Type", "Establishment",
                  "Laboratories", "Sections", "Sample Sub Type", "Notes",
                  "Sample Purpose", "Technical Specification", "Production Type",
                  "Sample Name", "Weight", "Unit", "Manufacturer",
                  "Sample Measurements", "Sample Source Description", "Country of Origin"]
TESTS_HEADER = ["Sample Code", "Test", "Min", "Max", "Concentration", "Result",
                "Laboratory", "Section", "Method", "Specification", "Insturment", "Notes"]


def _scalar(v):
    """Cell value -> python scalar or None (handles pd.NA / NaT / arrays)."""
    if v is None or isinstance(v, (list, tuple, np.ndarray)):
        return v
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def _s(v):
    v = _scalar(v)
    if v is None:
        return None
    if isinstance(v, pd.Timestamp):
        return v
    return str(v)


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _code(year: int, raw) -> str | None:
    """Year-namespaced Sample Code. Yearly LIMS numbering resets, so a bare id
    collides across years; prefixing the file-year makes it globally unique."""
    raw = _s(raw)
    if raw is None or str(raw).strip() == "":
        return None
    return f"{year}-{str(raw).strip()}"


def _clean_date(v):
    """Keep a plausible sampling date (2017 < year < 2027); else None.
    Guards against garbage parses (e.g. year 204) landing in Sample Date."""
    v = _scalar(v)
    if v is None:
        return None
    try:
        y = v.year
    except AttributeError:
        return None
    return v if 2017 < y < 2027 else None


def _as_list(v) -> list:
    v = _scalar(v)
    if v is None:
        return []
    if isinstance(v, (list, tuple, np.ndarray)):
        return [str(x) for x in v]
    return [str(v)]


def _eng_part(s: str | None) -> str | None:
    """'Fruit and Vegetables الفواكه والخضار' -> 'Fruit and Vegetables';
    'الموز (Banana)' -> 'Banana'."""
    if not s:
        return None
    s = str(s).strip().strip('"').strip()
    m = AR_RE.search(s)
    if m is None:
        return s
    before, after = s[:m.start()].strip(" -("), s[m.end():]
    for cand in (before, re.sub(r"^[^()]*\(", "", after).rstrip(")")):
        cand = cand.strip()
        if cand and not AR_RE.search(cand):
            return cand
    return None


class Refs:
    def __init__(self, wb):
        st = wb["Sample Types"]
        self.gso2type = {str(r[1]).strip(): r[0]
                         for r in st.iter_rows(min_row=2, values_only=True) if r and r[1]}
        sub = wb["Sample Sub Types"]
        self.sub_by_name = {}
        for r in sub.iter_rows(min_row=2, values_only=True):
            if not r or not r[2]:
                continue
            self.sub_by_name.setdefault(_norm(str(r[2])), (r[0], r[1]))
        t = wb["Tests"]
        self.test_limits = {}   # norm name -> (min, max, unit)
        for r in t.iter_rows(min_row=2, values_only=True):
            if not r:
                continue
            for name in (r[1], r[2]):
                if name:
                    self.test_limits.setdefault(
                        _norm(str(name)),
                        (None if r[7] in (None, "NULL") else r[7],
                         None if r[8] in (None, "NULL") else r[8],
                         None if r[9] in (None, "NULL") else r[9]))


def micro_rows(refs: Refs):
    samples, tests = [], []
    for y in MICRO_YEARS:
        df = pd.read_parquet(MICRO_LIVE / f"data{y}.parquet")
        for t in df.itertuples(index=False):
            g = _s(getattr(t, "gso_code_canonical", None)) or _s(getattr(t, "gso_code", None))
            code = _code(y, _s(getattr(t, "barcode", None)) or _s(getattr(t, "sample_id", None)))
            if code is None:
                continue
            cat = _s(getattr(t, "category_en", None))
            sub = refs.sub_by_name.get(_norm(cat)) if cat else None
            notes = "; ".join([*_as_list(getattr(t, "data_quality_flags", None)),
                               *(["FAILED"] if _scalar(getattr(t, "is_failure", None)) else [])]) or None
            samples.append([code, _clean_date(getattr(t, "sampling_date", None)),
                            refs.gso2type.get(str(g).strip()) if g else None,
                            _s(getattr(t, "facility_name", None)),
                            MICRO_LAB, MICRO_SECTION,
                            sub[0] if sub else None, notes,
                            None, None, None,
                            _s(getattr(t, "sample_name", None)),
                            None, None, None, None,
                            _s(getattr(t, "municipality", None)) or _s(getattr(t, "facility_chain", None)),
                            None])
            for name in _as_list(getattr(t, "invalid_tests", None)):
                lim = refs.test_limits.get(_norm(name)) or (None, None, None)
                tests.append([code, name, lim[0], lim[1], None, "not matching",
                              MICRO_LAB, MICRO_SECTION, None, None, None,
                              f"live micro {y}; unit={lim[2]}" if lim[2] else f"live micro {y}"])
    return samples, tests


def chem_rows(refs: Refs):
    samples, tests = [], []
    for section_key, section_ar in CHEM_SECTION_BY_FILE.items():
        for p in sorted(CHEM_LIVE.glob(f"chem_{section_key}_*.parquet")):
            ym = re.search(r"_(\d{4})\.parquet$", p.name)
            year = int(ym.group(1)) if ym else 0
            df = pd.read_parquet(p)
            long_pest = "pesticide_name" in df.columns
            val_stems = [c[:-6] for c in df.columns
                         if c.endswith("_value") and not c.endswith("_limit_value")]
            for t in df.itertuples(index=False):
                code = _code(year, _s(getattr(t, "sample_id", None)))
                if code is None:
                    continue
                cat = _s(getattr(t, "sample_category", None))
                eng = _eng_part(cat)
                sub = refs.sub_by_name.get(_norm(eng)) if eng else None
                fail = _s(getattr(t, "failed_tests_derived", None)) or \
                       _s(getattr(t, "invalid_test", None))
                notes = _s(getattr(t, "sample_notes", None))
                samples.append([code, _clean_date(getattr(t, "sampling_date", None)),
                                sub[1] if sub else None,
                                _s(getattr(t, "facility_name", None)),
                                CHEM_LAB, section_ar,
                                sub[0] if sub else None, notes,
                                None, None, None,
                                _s(getattr(t, "sample_name", None)),
                                None, None, None, None,
                                _s(getattr(t, "municipality", None)) or _s(getattr(t, "district_name", None)),
                                None])
                if long_pest:
                    name = _s(getattr(t, "pesticide_name", None))
                    if not name:
                        continue
                    conc = "ND" if _scalar(getattr(t, "concentration_is_nd", None)) \
                        else _scalar(getattr(t, "concentration_ppm", None))
                    ex = _scalar(getattr(t, "exceeds_limit", None))
                    tests.append([code, name, None, _scalar(getattr(t, "limit_ppm", None)),
                                  conc, "not matching" if ex else "matching",
                                  CHEM_LAB, section_ar,
                                  _s(getattr(t, "analyzer", None)), _s(getattr(t, "specification", None)),
                                  None, _s(getattr(t, "testing_notes", None))])
                else:
                    for stem in val_stems:
                        val = _scalar(getattr(t, f"{stem}_value", None))
                        nd = _scalar(getattr(t, f"{stem}_nd", None))
                        if val is None and not nd:
                            continue
                        display = stem.replace("_", " ").title()
                        if display.lower() == "Ph".lower():
                            display = "pH"
                        is_fail = fail and _norm(fail) == _norm(display)
                        tests.append([code, display, None,
                                      _scalar(getattr(t, f"{stem}_limit_value", None)),
                                      "ND" if (nd and val is None) else val,
                                      "not matching" if is_fail else "matching",
                                      CHEM_LAB, section_ar, None, None, None, None])
    return samples, tests


def _rewrite_sheet(ws, header, rows):
    from copy import copy
    ws.delete_rows(1, ws.max_row)
    ws.append(header)
    for r in rows:
        ws.append(r)
    for cell in ws[1]:
        f = copy(cell.font)
        f.bold = True
        cell.font = f
    date_col = header.index("Sample Date") + 1 if "Sample Date" in header else None
    if date_col:
        for row in ws.iter_rows(min_row=2, min_col=date_col, max_col=date_col):
            row[0].number_format = "yyyy-mm-dd"


def build_rows(refs: Refs):
    """Return (samples, tests) with year-namespaced Sample Codes, Samples deduped
    to exactly one row per code. A sample tested in several sections contributes
    one Samples row and keeps all its Sample Tests rows (FK preserved)."""
    ms, mt = micro_rows(refs)
    cs, ct = chem_rows(refs)
    seen, samples, collapsed = set(), [], 0
    for row in ms + cs:
        code = row[0]
        if code in seen:
            collapsed += 1
            continue
        seen.add(code)
        samples.append(row)
    tests = mt + ct
    build_rows.last_collapsed = collapsed          # for main()'s report
    return samples, tests


def main():
    wb = openpyxl.load_workbook(TEMPLATE)
    refs = Refs(wb)
    samples, tests = build_rows(refs)
    print(f"samples (deduped, one row per code): {len(samples)}; "
          f"collapsed {getattr(build_rows, 'last_collapsed', 0)} multi-section/duplicate rows")
    print(f"sample tests: {len(tests)}")
    _rewrite_sheet(wb["Samples"], SAMPLES_HEADER, samples)
    _rewrite_sheet(wb["Sample Tests"], TESTS_HEADER, tests)

    about = wb.create_sheet("_About", 0)
    about.append(["Import-Samples-Live.xlsx — generated from live dashboard data"])
    about.append(["Source", "microbiology/cleaned/data{2024,2025,2026}.parquet + chemistry/cleaned/chem_*_{2024..2026}.parquet"])
    about.append(["Template", "Import-Samples.xlsx (reference sheets copied verbatim)"])
    about.append(["Samples", "one row per live sample; Sample Type id matched by GSO code (micro) or sample sub type (chem); fields with no live counterpart left blank"])
    about.append(["Sample Tests", "chem: one row per measured parameter (ND = not detected); pesticides are one row per pesticide; micro: only failed/invalid tests are known in the live wide data, so only those appear"])
    about.append(["Result", "matching / not matching"])
    import datetime
    about.append(["Generated", datetime.datetime.now().isoformat(timespec="seconds")])
    wb.save(OUTPUT)
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
