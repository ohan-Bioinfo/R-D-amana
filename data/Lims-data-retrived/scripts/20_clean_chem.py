"""Task 6: chemistry transformer for the recovered LIMS database.

Reads the department-split chem results (01_split_departments) + cached
Samples sheet and emits the existing cleaned chem schemas:

  chem_<section>_<year>.parquet  — one row per sample (fixed-panel sections)
                                 or one row per (sample, analyte) (pesticides,
                                 veterinary_drugs)

Delivered years (2018, 2019, 2020, 2021, 2023) -> cleaned_recovery/chem/
Validation years (2024, 2025)              -> _validation/

Reuse, don't rewrite: per-analyte mapping comes from keyword_crosswalk
(Task 4), N.D/limit/date parsing and parquet writing from
chemistry/scripts/_common.py, category/sector assignment from
chemistry/scripts/categories.py and sectors.py. Nothing is dropped — every
record is kept with a review_state column appended.

Crosswalk EXTRAS (real analytes with no column in the existing schema, e.g.
gallium/thallium in heavy_metals, sodium/potassium in water_analysis) are
never guessed: their cells are skipped and the analyte names are aggregated
into `testing_notes` (the existing free-text column used for exactly this
kind of note), preserving column parity with the production files. Any
keyword that is neither mapped nor a documented extra raises — silent drops
are a bug.
"""
from __future__ import annotations

import functools
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_paths as P

P.add_repo_scripts()
import keyword_crosswalk as kw  # noqa: E402
import categories  # noqa: E402  (chemistry/scripts)
import sectors  # noqa: E402  (chemistry/scripts)
import _common  # noqa: E402  (chemistry/scripts)

SOURCE_FILE = "LIMS_Recovery_Master.xlsx"

# The DB Verdict column has four values (in-range / above-max / below-min /
# not-evaluated). below-min is deliberately NOT a failure here: the monthly
# export sheets' per-sample status was a human decision that treated below-min
# inconsistently (e.g. TDS 75 vs min 100 -> "مطابقة" for Ubot-0585 but
# "Invalid" for Ubot-0899 at TDS 12). Recovery keeps below-min visible in
# validity_raw instead of guessing (see RECONCILIATION.md "Known differences").
VERDICT_TO_VALIDITY = {"in-range": True, "above-max": False, "not-evaluated": None}

PREFIX = [
    "source_file", "year", "sheet_name", "sheet_year_month", "sampling_date",
    "receiving_date", "testing_date", "sample_id_raw", "sample_id",
    "sample_name", "sample_category", "facility_name", "district_name",
    "street_name", "municipality", "license_number", "analysis_section",
    "validity_raw", "is_valid", "invalid_test", "sample_notes", "testing_notes",
]

SUFFIX = [
    "n_failed_tests_derived", "failed_tests_derived", "validity_status",
    "sample_category_canonical", "category_flag", "sample_name_group",
    "sector", "sector_flag",
]

HEAVY_METALS = [
    "silver", "aluminum", "arsenic", "barium", "beryllium", "cadmium",
    "cobalt", "chromium", "cesium", "copper", "iron", "manganese", "nickel",
    "lead", "rubidium", "selenium", "strontium", "uranium", "mercury",
    "vanadium", "zinc", "calcium", "potassium", "magnesium", "sodium",
]

WATER_TESTS = [
    "temperature", "ph", "ec", "tds", "do", "turbidity", "free_chlorine",
    "total_chlorine", "total_hardness", "total_alkalinity", "fluoride",
    "chloride", "nitrate", "nitrite", "sulphate",
]

# section -> panel definition. "order" lists result_keys in output-column
# order; "limit" is the set with a `<rk>_limit_value` column; "limit_col"
# overrides that column name; "text" maps a result_key to its `<...>_text`
# column (sensory results carry raw text, not floats).
PANELS = {
    "heavy_metals": {
        "order": HEAVY_METALS,
        "limit": set(HEAVY_METALS),
        "limit_col": {},
        "text": {},
    },
    "aflatoxins": {
        "order": ["total_ppb", "g2_ppb", "g1_ppb", "b2_ppb", "b1_ppb"],
        "limit": {"total_ppb"},
        "limit_col": {"total_ppb": "limit_ppb_value"},
        "text": {},
    },
    "honey": {
        "order": ["glucose", "fructose", "glucose_plus_fructose", "sucrose",
                  "maltose", "hmf", "concentration", "moisture", "acidity"],
        "limit": {"glucose_plus_fructose", "sucrose", "hmf", "concentration",
                  "moisture", "acidity"},
        "limit_col": {},
        "text": {"sensory": "sensory_text"},
    },
    "water_analysis": {
        "order": WATER_TESTS,
        "limit": set(),
        "limit_col": {},
        "text": {},
    },
    "food_chemistry": {
        "order": ["moisture", "ash", "concentration", "refractive_index",
                  "acidity", "rancidity", "ph", "peroxide", "acid_number",
                  "fat", "total_solids", "total_solids_nonfat"],
        "limit": {"moisture", "ash", "concentration", "refractive_index",
                  "acidity", "rancidity", "ph", "peroxide"},
        "limit_col": {},
        "text": {"sensory_texture": "sensory_texture_text",
                 "sensory_color": "sensory_color_text",
                 "sensory_smell": "sensory_smell_text",
                 "sensory_taste": "sensory_taste_text"},
    },
}

LONG_ANALYTE_COLS = ["analyte_name", "concentration_value", "concentration_nd",
                     "limit_value", "exceeds_limit"]

PESTICIDES_COLS = ["pesticide_name", "concentration_ppm", "concentration_is_nd",
                   "limit_ppm", "exceeds_limit", "specification", "analyzer",
                   "num_pesticides"]

# output column list per section (review_state appended to all)
SECTION_COLUMNS = {}


def _panel_columns(section):
    cfg = PANELS[section]
    cols = list(PREFIX)
    for rk in cfg["order"]:
        cols += [f"{rk}_value", f"{rk}_nd"]
        if rk in cfg["limit"]:
            cols.append(cfg["limit_col"].get(rk, f"{rk}_limit_value"))
    cols += list(cfg["text"].values())
    cols += SUFFIX
    if section in ("heavy_metals", "honey"):
        cols.append("sample_code")
    return cols


for _s in PANELS:
    SECTION_COLUMNS[_s] = _panel_columns(_s)
SECTION_COLUMNS["pesticides"] = (PREFIX + PESTICIDES_COLS + [
    "validity_status", "sample_category_canonical", "category_flag",
    "sample_name_group", "sector", "sector_flag", "sample_code"])
SECTION_COLUMNS["veterinary_drugs"] = (PREFIX + LONG_ANALYTE_COLS + SUFFIX)
SECTION_COLUMNS["rejected"] = list(PREFIX + SUFFIX)
del _s

STRING_COLS = [
    "source_file", "sheet_name", "sheet_year_month", "sample_id_raw",
    "sample_id", "sample_name", "sample_category", "facility_name",
    "district_name", "street_name", "municipality", "license_number",
    "analysis_section", "validity_raw", "invalid_test", "sample_notes",
    "testing_notes", "failed_tests_derived", "validity_status",
    "sample_category_canonical", "category_flag", "sample_name_group",
    "sector", "sector_flag", "sample_code", "pesticide_name", "specification",
    "analyzer", "analyte_name",
    "sensory_text", "sensory_texture_text", "sensory_color_text",
    "sensory_smell_text", "sensory_taste_text",
]


# ---------------------------------------------------------------------------
# Cached reference data
# ---------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def _split_chem() -> pd.DataFrame:
    import importlib
    mod = importlib.import_module("01_split_departments")
    df = mod.load_split()
    return df[df["dept"] == "chem"].copy()


@functools.lru_cache(maxsize=1)
def _samples() -> pd.DataFrame:
    s = P.raw("Samples")
    s = s[s["SampleID"].notna()]
    # duplicate SampleIDs exist; keep the first record deterministically
    s = s.sort_values("SampleID", kind="stable").drop_duplicates("SampleID", keep="first")
    dt = pd.to_datetime(s["DateSampled"], errors="coerce", utc=True)
    s = s.assign(sampling_date=dt.dt.tz_convert("Asia/Riyadh").dt.tz_localize(None))
    return s.set_index("SampleID")


def _parse_ts(v):
    """Recovery timestamp string -> naive Asia/Riyadh Timestamp (or None)."""
    ts = pd.to_datetime(v, errors="coerce", utc=True)
    if pd.isna(ts):
        return None
    return ts.tz_convert("Asia/Riyadh").tz_localize(None)


# ---------------------------------------------------------------------------
# Shared per-sample derivations
# ---------------------------------------------------------------------------

def _sample_meta(sample_id: str, rows: pd.DataFrame) -> dict:
    """Universal prefix fields from the Samples sheet + result dates.

    `rows` is the sample's result block (deterministically sorted); result
    capture dates fill testing_date (latest = sample fully tested).
    """
    s = _samples()
    rec = s.loc[sample_id] if sample_id in s.index else None
    sample_type = rec["SampleType"] if rec is not None else rows["SampleType"].iloc[0]
    review_state = rec["ReviewState"] if rec is not None else rows["review_state"].iloc[0]
    receiving = _common.parse_date(rec["DateReceived"]) if rec is not None else None
    capture = [_parse_ts(v) for v in rows["ResultCaptureDate"]]
    capture = [c for c in capture if c is not None]
    return {
        "source_file": SOURCE_FILE,
        "sampling_date": rec["sampling_date"] if rec is not None else None,
        "receiving_date": receiving,
        "testing_date": max(capture) if capture else None,
        "sample_id_raw": sample_id,
        "sample_id": sample_id,
        "sample_name": sample_type,
        "sample_category": sample_type,   # raw category == SampleType in recovery
        "facility_name": None,
        "district_name": None,
        "street_name": None,
        "municipality": None,
        "license_number": None,
        "sample_notes": None,
        "review_state": review_state,
    }


def _verdict_validity(verdict) -> bool | None:
    return VERDICT_TO_VALIDITY.get(verdict) if isinstance(verdict, str) else None


def _sample_validity(rows: pd.DataFrame, failed_keys: list[str],
                     rejected: bool) -> tuple:
    """(validity_raw, is_valid, n_failed, failed_joined, validity_status)."""
    verdicts = [_norm_verdict(v) for v in rows["Verdict"]]
    vals = [_verdict_validity(v) for v in verdicts]
    if any(v is False for v in vals):
        is_valid = False
    elif any(v is True for v in vals):
        is_valid = True
    else:
        is_valid = None
    seen, validity_raw = set(), []
    for v in verdicts:
        if v is not None and v not in seen:
            seen.add(v)
            validity_raw.append(v)
    n_failed = len(failed_keys)
    if rejected:
        status = "rejected"
    elif is_valid is True:
        status = "valid"
    elif is_valid is False:
        status = "invalid"
    elif any(v in ("in-range", "above-max") for v in verdicts):
        status = "unknown"
    else:
        status = "no_limit"
    return ("|".join(validity_raw), is_valid, n_failed,
            "|".join(failed_keys) if failed_keys else None, status)


def _norm_verdict(v) -> str | None:
    return v.strip() if isinstance(v, str) else None


def _clean_name(v) -> str | None:
    """Analysis title cleaned for display: strip() + drop trailing '*' marks."""
    if not isinstance(v, str):
        return None
    s = v.strip().strip("*").strip()
    return s or None


def _category_fields(section: str, meta: dict) -> dict:
    canonical, flag = categories.classify(
        section, meta["sample_category"], meta["sample_name"], meta["sample_id"])
    sector, sector_flag = sectors.sector_for(meta["municipality"])
    return {
        "sample_category_canonical": canonical,
        "category_flag": flag,
        "sample_name_group": categories.name_group(
            meta["sample_name"], canonical, meta["sample_id"]),
        "sector": sector,
        "sector_flag": sector_flag,
    }


def _sorted_sample_blocks(d: pd.DataFrame):
    """(section, year) result rows -> deterministic per-sample blocks."""
    d = d.sort_values(["SampleID", "Analysis"], kind="stable")
    return d.groupby("SampleID", sort=True)


# ---------------------------------------------------------------------------
# Fixed-panel sections (one row per sample)
# ---------------------------------------------------------------------------

def _build_panel(section: str, d: pd.DataFrame, year: int) -> list[dict]:
    cfg = PANELS[section]
    limit_cols = {rk: cfg["limit_col"].get(rk, f"{rk}_limit_value")
                  for rk in cfg["limit"]}
    rows_out = []
    for sample_id, g in _sorted_sample_blocks(d):
        meta = _sample_meta(sample_id, g)
        cells: dict[str, object] = {}
        extras: list[str] = []
        failed: list[str] = []
        for _, r in g.iterrows():
            keyword, analysis = r["Keyword"], r["Analysis"]
            rk = kw.result_key_for(section, keyword, analysis)
            if rk is None:
                if kw.is_extra(section, keyword):
                    # real analyte with no schema column: record, skip cell
                    name = _clean_name(analysis) or str(keyword).strip()
                    if name not in extras:
                        extras.append(name)
                    continue
                raise ValueError(
                    f"{section}: unmapped chem keyword {keyword!r} "
                    f"(analysis {analysis!r}, sample {sample_id}) — "
                    "neither crosswalked nor a documented extra")
            if r["Verdict"] == "above-max" and rk not in failed:
                failed.append(rk)
            if rk in cfg["text"]:
                col = cfg["text"][rk]
                # sensory Result is a 0/1 code; the readable verdict lives in
                # FormattedResult, e.g. "(acceptable) مقبول"
                raw = _clean_name(r["FormattedResult"]) or _clean_name(r["Result"])
                if cells.get(col) is None and raw is not None:
                    cells[col] = raw
                continue
            value, is_nd = _common.parse_nd_to_float(r["Result"])
            vcol, ncol = f"{rk}_value", f"{rk}_nd"
            if cells.get(vcol) is None and value is not None:
                cells[vcol] = value
                cells[ncol] = is_nd
            elif cells.get(vcol) is not None and cells.get(ncol) is None:
                cells[ncol] = is_nd
            if rk in limit_cols:
                lcol = limit_cols[rk]
                if cells.get(lcol) is None:
                    cells[lcol] = _common.parse_limit_to_float(r["Max"])
        for rk in cfg["order"]:
            if rk not in cfg["text"]:
                cells.setdefault(f"{rk}_nd", False)
        validity_raw, is_valid, n_failed, failed_joined, status = _sample_validity(
            g, failed, rejected=False)
        row = dict(meta)
        row.update({
            "year": year,
            "sheet_name": None,
            "sheet_year_month": None,
            "analysis_section": section,
            "validity_raw": validity_raw,
            "is_valid": is_valid,
            "invalid_test": None,
            "testing_notes": ", ".join(extras) if extras else None,
            "n_failed_tests_derived": n_failed,
            "failed_tests_derived": failed_joined,
            "validity_status": status,
            "sample_code": None,
        })
        row.update(_category_fields(section, meta))
        row.update(cells)
        rows_out.append(row)
    return rows_out


# ---------------------------------------------------------------------------
# Long sections: pesticides + veterinary_drugs (one row per sample × analyte)
# ---------------------------------------------------------------------------

def _exceeds_limit(r: pd.Series, value, limit) -> bool | None:
    verdict = _norm_verdict(r["Verdict"])
    if verdict in ("in-range", "above-max"):
        return verdict == "above-max"
    if value is not None and limit is not None:
        return bool(value > limit)
    return None


def _build_pesticides(d: pd.DataFrame, year: int) -> list[dict]:
    rows_out = []
    for sample_id, g in _sorted_sample_blocks(d):
        meta = _sample_meta(sample_id, g)
        cat = _category_fields("pesticides", meta)
        n_pest = len(g)
        failed = []
        for _, r in g.iterrows():
            if r["Verdict"] == "above-max":
                name = _clean_name(r["Analysis"]) or str(r["Keyword"]).strip()
                if name not in failed:
                    failed.append(name)
        validity_raw, is_valid, n_failed, failed_joined, status = _sample_validity(
            g, failed, rejected=False)
        for _, r in g.iterrows():
            value, is_nd = _common.parse_nd_to_float(r["Result"])
            limit = _common.parse_limit_to_float(r["Max"])
            row = dict(meta)
            row.update({
                "year": year,
                "sheet_name": None,
                "sheet_year_month": None,
                "analysis_section": "pesticides",
                "validity_raw": validity_raw,
                "is_valid": is_valid,
                "invalid_test": None,
                "testing_notes": None,
                "pesticide_name": (_clean_name(r["Analysis"]) or str(r["Keyword"]).strip()),
                "concentration_ppm": value,
                "concentration_is_nd": is_nd,
                "limit_ppm": limit,
                "exceeds_limit": _exceeds_limit(r, value, limit),
                "specification": None,
                "analyzer": None,
                "num_pesticides": float(n_pest),
                "validity_status": status,
                "sample_code": None,
            })
            row.update(cat)
            rows_out.append(row)
    return rows_out


def _build_long_analytes(section: str, d: pd.DataFrame, year: int) -> list[dict]:
    """veterinary_drugs: long shape (plan line 641 fallback) — prefix +
    analyte_name/concentration_value/concentration_nd/limit_value/exceeds_limit
    + suffix. See NOTES: no chem_veterinary_drugs reference file exists and
    all 50 recovery rows fall in 2025, so this shape is validation-only."""
    rows_out = []
    for sample_id, g in _sorted_sample_blocks(d):
        meta = _sample_meta(sample_id, g)
        cat = _category_fields(section, meta)
        failed = []
        for _, r in g.iterrows():
            if r["Verdict"] == "above-max":
                name = _clean_name(r["Analysis"]) or str(r["Keyword"]).strip()
                if name not in failed:
                    failed.append(name)
        validity_raw, is_valid, n_failed, failed_joined, status = _sample_validity(
            g, failed, rejected=False)
        for _, r in g.iterrows():
            value, is_nd = _common.parse_nd_to_float(r["Result"])
            limit = _common.parse_limit_to_float(r["Max"])
            row = dict(meta)
            row.update({
                "year": year,
                "sheet_name": None,
                "sheet_year_month": None,
                "analysis_section": section,
                "validity_raw": validity_raw,
                "is_valid": is_valid,
                "invalid_test": None,
                "testing_notes": None,
                "analyte_name": (_clean_name(r["Analysis"]) or str(r["Keyword"]).strip()),
                "concentration_value": value,
                "concentration_nd": is_nd,
                "limit_value": limit,
                "exceeds_limit": _exceeds_limit(r, value, limit),
                "n_failed_tests_derived": n_failed,
                "failed_tests_derived": failed_joined,
                "validity_status": status,
            })
            row.update(cat)
            rows_out.append(row)
    return rows_out


# ---------------------------------------------------------------------------
# Rejected section (chem rejected, 12 rows)
# ---------------------------------------------------------------------------

def _build_rejected(d: pd.DataFrame, year: int) -> list[dict]:
    rows_out = []
    for sample_id, g in _sorted_sample_blocks(d):
        meta = _sample_meta(sample_id, g)
        validity_raw, is_valid, n_failed, failed_joined, status = _sample_validity(
            g, [], rejected=True)
        row = dict(meta)
        row.update({
            "year": year,
            "sheet_name": None,
            "sheet_year_month": None,
            "analysis_section": "rejected",
            "validity_raw": validity_raw,
            "is_valid": is_valid,
            "invalid_test": None,
            "testing_notes": None,
            "n_failed_tests_derived": n_failed,
            "failed_tests_derived": failed_joined,
            "validity_status": status,
        })
        row.update(_category_fields("rejected", meta))
        rows_out.append(row)
    return rows_out


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

BUILDERS = {
    "pesticides": _build_pesticides,
    "veterinary_drugs": _build_long_analytes,
    "rejected": _build_rejected,
}


def build_section_year(section: str, year: int) -> pd.DataFrame:
    """DataFrame for one (section, year), matching the existing cleaned
    schema columns with review_state appended. Sorted by sample_id."""
    columns = SECTION_COLUMNS[section] + ["review_state"]
    split = _split_chem()
    d = split[(split["section"] == section) & (split["year"] == year)]
    if len(d) == 0:
        return pd.DataFrame(columns=columns)
    builder = BUILDERS.get(section)
    if builder is None:
        rows = _build_panel(section, d, year)
    elif section == "veterinary_drugs":
        rows = builder(section, d, year)
    else:
        rows = builder(d, year)
    df = pd.DataFrame(rows, columns=columns)
    sort_col = "pesticide_name" if section == "pesticides" else (
        "analyte_name" if section == "veterinary_drugs" else None)
    if sort_col and sort_col in df.columns:
        df = df.sort_values(["sample_id", sort_col], kind="stable")
    else:
        df = df.sort_values("sample_id", kind="stable")
    return df.reset_index(drop=True)


def _write(df: pd.DataFrame, path) -> int:
    string_cols = [c for c in STRING_COLS if c in df.columns]
    int_cols = [c for c in ("year", "n_failed_tests_derived") if c in df.columns]
    records = df.to_dict("records")
    return _common.write_parquet(records, path, string_cols, int_cols)


def main() -> int:
    sections = list(PANELS) + ["pesticides", "veterinary_drugs", "rejected"]
    print(f"{'file':<42} {'rows':>6}")
    for year in P.DELIVER_YEARS + P.VALIDATE_YEARS + P.EXTRACT_YEARS:
        if year in P.DELIVER_YEARS:
            outdir = P.CLEANED / "chem"
        elif year in P.EXTRACT_YEARS:
            outdir = P.EXTRACT / "chem"
        else:
            outdir = P.VALID
        for section in sections:
            df = build_section_year(section, year)
            if len(df) == 0:
                continue
            path = outdir / f"chem_{section}_{year}.parquet"
            n = _write(df, path)
            print(f"  {path.relative_to(P.RECOV)}  {n:>6}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
