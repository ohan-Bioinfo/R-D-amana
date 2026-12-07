"""Task 5: microbiology transformer for the recovered LIMS database.

Reads the department-split micro results (01_split_departments) + cached
Samples sheet and emits the existing cleaned schemas:

  micro_wide_<year>.parquet  — one row per sample
  micro_long_<year>.parquet  — one row per (sample, test)

Delivered years (2018, 2019, 2020, 2021, 2023) -> cleaned_recovery/micro/
Validation years (2024, 2025)              -> _validation/

Reuse, don't rewrite: test canonicalisation and the GSO reference come from
microbiology/scripts/enrich_gso.py (imported, never edited); pathogen/indicator
lists come from microbiology/schemas/lab_data_2025_v1.yaml. Missing-source
columns are present-but-null for schema parity. Every record is kept;
review_state is appended and nothing is dropped.
"""
from __future__ import annotations

import functools
import os
import re
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_paths as P

P.add_repo_scripts()
import enrich_gso  # noqa: E402  (microbiology/scripts)

SOURCE_FILE = "LIMS_Recovery_Master.xlsx"
NO_FAILURE_SENTINEL = "لا يوجد"

WIDE_COLUMNS = [
    "source_file", "row_excel", "sampling_date", "year_month", "iso_year_week",
    "quarter", "day_of_week", "sample_id", "sample_id_raw", "sample_name",
    "category_canonical", "category_en", "category_raw", "sample_type",
    "facility_name", "facility_chain", "facility_branch", "facility_name_raw",
    "municipality", "municipality_type", "municipality_raw", "is_valid",
    "is_failure", "invalid_tests_raw", "invalid_tests", "n_failed_tests",
    "m_s_no", "s_no_first", "gso_code", "barcode", "final_report_raw",
    "final_report_code", "data_quality_flags", "year", "failed_pathogens",
    "failed_indicators", "severity_tier", "has_pathogen_failure",
    "chain_invalid_count_90d", "is_repeat_offender_90d", "sector",
    "gso_code_canonical", "gso_code_rule_applied", "gso_product_name_en",
    "gso_product_name_ar", "gso_category_letter", "gso_category_name_en",
    "gso_sub_products_ar", "gso_panel_complete", "gso_lab_vs_gso_disagree",
    "gso_tests_missing", "review_state",
]

LONG_COLUMNS = [
    "source_file", "month_folder", "sheet_date", "row_excel", "barcode",
    "m_s_no", "s_no", "gso_code", "sample_name", "restaurant_name", "test",
    "limit_raw", "limit_numeric", "result_raw", "result_numeric", "validity",
    "final_report_raw", "final_report_code", "conc_10_1", "conc_10_2",
    "conc_10_3", "conc_10_4", "confirm_vitek", "confirm_vidas",
    "confirm_rt_pcr", "data_quality_flags", "year", "gso_code_canonical",
    "gso_product_name_en", "gso_category_letter", "gso_category_name_en",
    "test_canonical", "gso_limit_numeric", "gso_limit_raw",
    "gso_zero_tolerance", "validity_vs_gso_limit", "gso_tests_missing",
    "gso_panel_complete", "review_state",
]

WIDE_DTYPES = {
    "source_file": "string", "row_excel": "int32", "sampling_date": "datetime64[ms]",
    "year_month": "string", "iso_year_week": "string", "quarter": "Int8",
    "day_of_week": "Int8", "sample_id": "string", "sample_id_raw": "string",
    "sample_name": "string", "category_canonical": "string",
    "category_en": "string", "category_raw": "string", "sample_type": "string",
    "facility_name": "string", "facility_chain": "string",
    "facility_branch": "string", "facility_name_raw": "string",
    "municipality": "string", "municipality_type": "string",
    "municipality_raw": "string", "is_valid": "boolean", "is_failure": "boolean",
    "invalid_tests_raw": "string", "n_failed_tests": "int32", "m_s_no": "Int64",
    "s_no_first": "Int64", "gso_code": "string", "barcode": "string",
    "final_report_raw": "string", "final_report_code": "string",
    "data_quality_flags": "string", "year": "int64", "severity_tier": "string",
    "has_pathogen_failure": "boolean", "chain_invalid_count_90d": "int32",
    "is_repeat_offender_90d": "boolean", "sector": "string",
    "gso_code_canonical": "string", "gso_code_rule_applied": "string",
    "gso_product_name_en": "string", "gso_product_name_ar": "string",
    "gso_category_letter": "string", "gso_category_name_en": "string",
    "gso_sub_products_ar": "string", "gso_panel_complete": "boolean",
    "gso_lab_vs_gso_disagree": "boolean", "gso_tests_missing": "string",
    "review_state": "string",
}

LONG_DTYPES = {
    "source_file": "string", "month_folder": "string",
    "sheet_date": "datetime64[ms]", "row_excel": "int32", "barcode": "string",
    "m_s_no": "Int64", "s_no": "Int64", "gso_code": "string",
    "sample_name": "string", "restaurant_name": "string", "test": "string",
    "limit_raw": "string", "limit_numeric": "Float64", "result_raw": "string",
    "result_numeric": "Float64", "validity": "boolean",
    "final_report_raw": "string", "final_report_code": "string",
    "conc_10_1": "string", "conc_10_2": "string", "conc_10_3": "string",
    "conc_10_4": "string", "confirm_vitek": "string", "confirm_vidas": "string",
    "confirm_rt_pcr": "string", "data_quality_flags": "string", "year": "int64",
    "gso_code_canonical": "string", "gso_product_name_en": "string",
    "gso_category_letter": "string", "gso_category_name_en": "string",
    "test_canonical": "string", "gso_limit_numeric": "Float64",
    "gso_limit_raw": "string", "gso_zero_tolerance": "boolean",
    "validity_vs_gso_limit": "string", "gso_tests_missing": "string",
    "gso_panel_complete": "boolean", "review_state": "string",
}

# Recovery-specific Analysis spellings -> canonical test names. enrich_gso's
# alias table covers the lab-sheet spellings; the recovered DB uses mixed
# Arabic/English SENAITE analysis titles that need one more hop. Unmapped
# names keep the raw value + a test_not_canonical flag.
RECOVERY_TEST_ALIASES_RAW = {
    "إنتيروباكتريسي": "انتيروباكتريسي",
    "إيشيريشيا كولاي": "ايشيريشيا كولاي",
    "إيشيريشيا كولاي 0157": "ايشيريشيا كولاي O157",
    "استافيلوكوكس اورياس": "استافيلوكوكس اورياس",
    "الأعفان": "الخمائر والاعفان",
    "الأعفان detection": "الخمائر والاعفان",
    "السالمونيلا": "السالمونيلا",
    "العد الكلي للبكتيريا": "العد الكلي للبكتيريا",
    "الكامبيلو باكتر جيجوني": "كامبيلوباكتر",
    "باسيلس سيريس": "باصلص سيرز",
    "باسيلس سيريس detection": "باصلص سيرز",
    "فيبريو باراهيمولتيكس": "فيبريو",
    "كلوستريديم بوتولينيم": "كلوستريديوم بوتولينوم",
    "كلوستريديم بيرفرنجنس": "كلوستريديوم بيرفرنجنز",
    "ليستيريا مونو سايتوجينيس": "الليستيريا",
    "إيروموناس": "Aeromonas",
    "الكوليفورم": "كوليفورم",
    "الكوليفورم detection": "كوليفورم",
    "الخمائر و الفطريات": "الخمائر والاعفان",
    "الخمائر و الأعفان": "الخمائر والاعفان",
    "الخمائر و الأعفان detection": "الخمائر والاعفان",
    "خمائر": "الخمائر والاعفان",
    "E.COLI": "ايشيريشيا كولاي",
    "E.COLI Count": "ايشيريشيا كولاي",
    "E.COLI 0157": "ايشيريشيا كولاي O157",
    "E.coli detection": "ايشيريشيا كولاي",
    "Escherichia Coli": "ايشيريشيا كولاي",
    "Escherichia coli": "ايشيريشيا كولاي",
    "Salmonella": "السالمونيلا",
    "Bacillus Cereus": "باصلص سيرز",
    "Campylobacter Jejuni": "كامبيلوباكتر",
    "Clostridium Botulinum": "كلوستريديوم بوتولينوم",
    "Clostridium Botulinum كلوستريديم بوتولينيم": "كلوستريديوم بوتولينوم",
    "Clostridium Perfringens": "كلوستريديوم بيرفرنجنز",
    "C-كلوستريديم بيرفرنجنس": "كلوستريديوم بيرفرنجنز",
    "Listeria Monocytogenes": "الليستيريا",
    "Vibrio Parahaemolyticus": "فيبريو",
    "Cronobacter Sakazakii": "Cronobacter sakazakii",
    "Staphylococcus aureus": "استافيلوكوكس اورياس",
    "Staphylococcus aureus Count": "استافيلوكوكس اورياس",
    "Staphylococcus Aureus Detection استافيلو كوكس اورياس": "استافيلوكوكس اورياس",
    "استافيلوكوكس اورياس detection": "استافيلوكوكس اورياس",
    "Aerobic bacteria count": "العد الكلي للبكتيريا",
    "Aerobic Plate Count العد الكلي للبكتيريا": "العد الكلي للبكتيريا",
    "Enterobacteraceae Count": "انتيروباكتريسي",
    "Enterobacteraceae detection": "انتيروباكتريسي",
    "Enterobacteraceae Detection انتيرو باكتيريسي": "انتيروباكتريسي",
    "Detection of Coliforms": "كوليفورم",
    "Total Coliforms Count": "كوليفورم",
    "Total Coliforms count": "كوليفورم",
    "Fecal Coliform": "كوليفورم",
    "Fecal Coliforms": "كوليفورم",
    "Thermotolerant coliforms count": "كوليفورم",
    "Pseudomonas": "سيدومومناس",
    "Pseudomonas Aeruginosa": "سيدومومناس",
    "Pseudomonas aeruginosa": "سيدومومناس",
    "Pseudomonas count": "سيدومومناس",
    "Yeast and Moulds": "الخمائر والاعفان",
    "Yeast and Moulds count": "الخمائر والاعفان",
    "Sulphite reducing Clostridia": "Sulphite-reducing anaerobes",
    "-Sulphite reducing Clostridia": "Sulphite-reducing anaerobes",
}

# lookup keys are alef-unified before matching (see _analysis_keys)
RECOVERY_TEST_ALIASES = {
    re.sub(r"[أإآ]", "ا", k): v for k, v in RECOVERY_TEST_ALIASES_RAW.items()
}

VERDICT_TO_VALIDITY = {"in-range": True, "above-max": False, "not-evaluated": None}
COMPARISON_PREFIXES = (">", "<", "≥", "≤")


def _analysis_keys(raw: str) -> list[str]:
    """Candidate lookup keys for a SENAITE analysis title: parenthesised
    qualifiers dropped (alef unified, whitespace collapsed), then a digit-free
    variant. Falls back to the parenthesised text when nothing remains."""
    if not isinstance(raw, str):
        return []
    s = re.sub(r"\([^)]*\)", " ", raw)
    s = re.sub(r"[أإآ]", "ا", s)
    s = re.sub(r"\s+", " ", s).strip()
    keys = []
    for cand in (s, re.sub(r"[\d٠-٩]+", " ", s)):
        cand = re.sub(r"\s+", " ", cand).strip()
        if cand and cand not in keys:
            keys.append(cand)
    if not keys:
        inner = " ".join(re.findall(r"\(([^)]*)\)", raw))
        inner = re.sub(r"\s+", " ", inner).strip()
        if inner:
            keys.append(inner)
    return keys


# ---------------------------------------------------------------------------
# Cached reference data
# ---------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def _split_micro() -> pd.DataFrame:
    import importlib
    mod = importlib.import_module("01_split_departments")
    df = mod.load_split()
    return df[df["dept"] == "micro"].copy()


@functools.lru_cache(maxsize=1)
def _samples() -> pd.DataFrame:
    s = P.raw("Samples")
    s = s[s["SampleID"].notna()]
    # duplicate SampleIDs exist; keep the first record deterministically
    s = s.sort_values("SampleID", kind="stable").drop_duplicates("SampleID", keep="first")
    dt = pd.to_datetime(s["DateSampled"], errors="coerce", utc=True)
    s = s.assign(sampling_date=dt.dt.tz_convert("Asia/Riyadh").dt.tz_localize(None))
    return s.set_index("SampleID")


@functools.lru_cache(maxsize=1)
def _test_classification() -> tuple[frozenset, frozenset]:
    import yaml
    path = P.REPO / "departments" / "microbiology" / "schemas" / "lab_data_2025_v1.yaml"
    with open(path, encoding="utf-8") as f:
        tc = yaml.safe_load(f)["test_classification"]
    return frozenset(tc["pathogen"]), frozenset(tc["indicator"])


@functools.lru_cache(maxsize=1)
def _gso_reference():
    return enrich_gso.load_reference()


@functools.lru_cache(maxsize=1)
def _learned_name_codes() -> dict:
    """Tier-1 normalised sample-name -> GSO code, learned from the 2024 long
    parquet (names mapping to exactly one canonical code)."""
    d24 = pd.read_parquet(
        P.REPO / "departments" / "microbiology" / "cleaned" / "data2024_long.parquet",
        columns=["sample_name", "gso_code_canonical"])
    d24 = d24[d24["gso_code_canonical"].notna()]
    d24["n"] = d24["sample_name"].map(enrich_gso._norm_name_2025)
    d24 = d24.dropna(subset=["n"])
    per_name = d24.groupby("n")["gso_code_canonical"].agg(lambda s: set(s))
    return {n: next(iter(codes)) for n, codes in per_name.items() if len(codes) == 1}


# ---------------------------------------------------------------------------
# Long format
# ---------------------------------------------------------------------------

def _canonical_test(raw) -> tuple[str | None, bool]:
    """(canonical test name, is_canonical). enrich_gso alias table first, then
    the recovery alias layer; unmapped names keep the raw value + flag."""
    if not isinstance(raw, str):
        return None, True
    stripped = raw.strip().lstrip("*").rstrip("*").strip()
    c = enrich_gso.canonical_test(raw)
    known = set(enrich_gso.TEST_ALIAS_TO_CANONICAL) | set(
        enrich_gso.TEST_ALIAS_TO_CANONICAL.values())
    if c != stripped or stripped in known:
        return c, True
    for key in _analysis_keys(raw):
        if key in RECOVERY_TEST_ALIASES:
            return RECOVERY_TEST_ALIASES[key], True
    return stripped or None, False


def _to_float(v) -> float | None:
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return None
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def _build_long(micro: pd.DataFrame, year: int) -> pd.DataFrame:
    """Long frame for one year. Carries two internal helper columns
    (sampling_date, _gso_rule) used by the wide aggregation; build_year drops
    them before the frame leaves this module."""
    samples = _samples()
    codes_map, code_test_limits = _gso_reference()
    learned = _learned_name_codes()

    # the split already carries SampleType + result-level review_state; join
    # only the sample-level fields we still need
    meta = micro.join(
        samples[["sampling_date"]].assign(_sample_review_state=samples["ReviewState"]),
        on="SampleID")
    # deterministic order: barcode, then analysis, then original row position
    meta = meta.sort_values(["SampleID", "Analysis"], kind="stable")
    meta = meta.reset_index(drop=True)

    canon_tests, canon_ok = [], []
    for a in meta["Analysis"]:
        c, ok = _canonical_test(a)
        canon_tests.append(c)
        canon_ok.append(ok)

    results = [_to_float(v) for v in meta["Result"]]
    limits = [_to_float(v) for v in meta["Max"]]
    validity = [VERDICT_TO_VALIDITY.get(v) if isinstance(v, str) else None
                for v in meta["Verdict"]]

    # GSO code assignment by product name (Tier-1 learned map + name rules)
    sample_names = meta["SampleType"].tolist()
    norms = [enrich_gso._norm_name_2025(n) for n in sample_names]
    canon_codes = [learned.get(n) if n else None for n in norms]
    canon_codes, rule_tags = enrich_gso.apply_gso_name_rules(sample_names, canon_codes)

    lim_num, lim_raw, zero_tol = [], [], []
    for code, t in zip(canon_codes, canon_tests):
        entry = code_test_limits.get((code, t)) if code and t else None
        if entry:
            lim_num.append(entry["limit_numeric"])
            lim_raw.append(entry["limit_raw"])
            zero_tol.append(bool(entry["zero_tolerance"]))
        else:
            lim_num.append(None)
            lim_raw.append(None)
            zero_tol.append(False)

    # Validity-vs-GSO-limit cross-check (same conventions as enrich_gso.enrich_long)
    vs_gso = []
    for r_num, lim, zt, vb, r_raw in zip(results, lim_num, zero_tol,
                                         validity, meta["Result"]):
        if lim is None or pd.isna(lim):
            vs_gso.append(None)
            continue
        if r_num is None or pd.isna(r_num):
            vs_gso.append("no_result")
            continue
        r_eff = 0.0 if (isinstance(r_raw, str)
                        and r_raw.strip().startswith(COMPARISON_PREFIXES)) else r_num
        gso_pass = (r_eff <= 0) if zt else (r_eff <= lim)
        if vb is None:
            vs_gso.append("no_lab_verdict")
            continue
        lab_pass = bool(vb)
        if gso_pass == lab_pass:
            vs_gso.append("agree")
        elif lab_pass:
            vs_gso.append("lab_says_pass_should_fail")
        else:
            vs_gso.append("lab_says_fail_should_pass")

    # per-sample panel completeness (grouped by barcode)
    tests_run: dict[str, set] = {}
    for bc, t in zip(meta["SampleID"], canon_tests):
        if t:
            tests_run.setdefault(bc, set()).add(t)
    missing_per_sample: dict[str, str | None] = {}
    complete_per_sample: dict[str, bool | None] = {}
    for bc, code in zip(meta["SampleID"], canon_codes):
        if bc in complete_per_sample:
            continue
        if not code or code not in codes_map:
            missing_per_sample[bc] = None
            complete_per_sample[bc] = None
            continue
        required = set(codes_map[code]["required_tests"])
        missing = sorted(required - tests_run.get(bc, set()))
        missing_per_sample[bc] = "|".join(missing) if missing else None
        complete_per_sample[bc] = not missing

    n = len(meta)
    strs = lambda vals: pd.array(vals, dtype="string")  # noqa: E731
    df = pd.DataFrame({
        "source_file": strs([SOURCE_FILE] * n),
        "month_folder": pd.array([None] * n, dtype="string"),
        "sheet_date": pd.array([pd.NaT] * n, dtype="datetime64[ms]"),
        "row_excel": meta.index.to_numpy(dtype="int32"),
        "barcode": strs(meta["SampleID"].tolist()),
        "m_s_no": pd.array([None] * n, dtype="Int64"),
        "s_no": pd.array([None] * n, dtype="Int64"),
        "gso_code": pd.array([None] * n, dtype="string"),
        "sample_name": strs(meta["SampleType"].tolist()),
        "restaurant_name": pd.array([None] * n, dtype="string"),
        "test": strs(meta["Analysis"].tolist()),
        "limit_raw": strs(meta["Max"].tolist()),
        "limit_numeric": pd.array(limits, dtype="Float64"),
        "result_raw": strs(meta["Result"].tolist()),
        "result_numeric": pd.array(results, dtype="Float64"),
        "validity": pd.array(validity, dtype="boolean"),
        "final_report_raw": pd.array([None] * n, dtype="string"),
        "final_report_code": pd.array([None] * n, dtype="string"),
        "conc_10_1": pd.array([None] * n, dtype="string"),
        "conc_10_2": pd.array([None] * n, dtype="string"),
        "conc_10_3": pd.array([None] * n, dtype="string"),
        "conc_10_4": pd.array([None] * n, dtype="string"),
        "confirm_vitek": pd.array([None] * n, dtype="string"),
        "confirm_vidas": pd.array([None] * n, dtype="string"),
        "confirm_rt_pcr": pd.array([None] * n, dtype="string"),
        "data_quality_flags": pd.array(
            [None if ok else "test_not_canonical" for ok in canon_ok],
            dtype="string"),
        "year": [year] * n,
        "gso_code_canonical": pd.array(canon_codes, dtype="string"),
        "gso_product_name_en": pd.array(
            [codes_map.get(c, {}).get("name_en") for c in canon_codes],
            dtype="string"),
        "gso_category_letter": pd.array(
            [codes_map.get(c, {}).get("category_letter") for c in canon_codes],
            dtype="string"),
        "gso_category_name_en": pd.array(
            [codes_map.get(c, {}).get("category_name_en") for c in canon_codes],
            dtype="string"),
        "test_canonical": pd.array(canon_tests, dtype="string"),
        "gso_limit_numeric": pd.array(lim_num, dtype="Float64"),
        "gso_limit_raw": pd.array(lim_raw, dtype="string"),
        "gso_zero_tolerance": pd.array(zero_tol, dtype="boolean"),
        "validity_vs_gso_limit": pd.array(vs_gso, dtype="string"),
        "gso_tests_missing": pd.array(
            [missing_per_sample[bc] for bc in meta["SampleID"]], dtype="string"),
        "gso_panel_complete": pd.array(
            [complete_per_sample[bc] for bc in meta["SampleID"]], dtype="boolean"),
        "review_state": strs(meta["review_state"].tolist()),
        # internal helpers (dropped before the frame leaves build_year)
        "sampling_date": meta["sampling_date"].tolist(),
        "_gso_rule": pd.array([t or None for t in rule_tags], dtype="string"),
    })
    return df


# ---------------------------------------------------------------------------
# Wide format
# ---------------------------------------------------------------------------

def _aggregate_wide(long: pd.DataFrame, year: int) -> pd.DataFrame:
    samples = _samples()
    codes_map, _ = _gso_reference()
    pathogens, indicators = _test_classification()

    barcodes = sorted(long["barcode"].unique())
    review_state = samples["ReviewState"]

    rows = []
    long_by_bc = dict(tuple(long.groupby("barcode", sort=False)))
    for i, bc in enumerate(barcodes):
        g = long_by_bc[bc]
        vals = g["validity"]
        fail_mask = [v is True for v in (vals == False).tolist()]  # noqa: E712
        n_eval = sum(1 for v in (vals == True).tolist() if v is True)  # noqa: E712
        any_fail = any(fail_mask)
        if any_fail:
            is_failure, is_valid = True, False
        elif n_eval == 0:
            is_failure, is_valid = None, None
        else:
            is_failure, is_valid = False, True

        invalid_tests = list(dict.fromkeys(
            t for t, f in zip(g["test_canonical"].tolist(), fail_mask) if f and t))
        failed_pathogens = [t for t in invalid_tests if t in pathogens]
        failed_indicators = [t for t in invalid_tests if t in indicators]
        if not invalid_tests:
            severity = "none"
        elif not failed_pathogens:
            severity = "indicator_only"
        elif len(set(failed_pathogens)) == 1:
            severity = "pathogen"
        else:
            severity = "multi_pathogen"

        sd = g["sampling_date"].iloc[0]
        code = g["gso_code_canonical"].iloc[0]
        code_known = code is not None and not pd.isna(code)
        entry = codes_map.get(code, {}) if code_known else {}
        rule = g["_gso_rule"].iloc[0]
        disagree = bool(g["validity_vs_gso_limit"].isin(
            ["lab_says_pass_should_fail", "lab_says_fail_should_pass"]).any())

        rows.append({
            "source_file": SOURCE_FILE,
            "row_excel": i,
            "sampling_date": sd,
            "year_month": sd.strftime("%Y-%m") if pd.notna(sd) else None,
            "iso_year_week": sd.strftime("%G-W%V") if pd.notna(sd) else None,
            "quarter": sd.quarter if pd.notna(sd) else None,
            "day_of_week": sd.dayofweek if pd.notna(sd) else None,
            "sample_id": bc,
            "sample_id_raw": bc,
            "sample_name": g["sample_name"].iloc[0],
            "category_canonical": None,
            "category_en": None,
            "category_raw": None,
            "sample_type": None,
            "facility_name": None,
            "facility_chain": None,
            "facility_branch": None,
            "facility_name_raw": None,
            "municipality": None,
            "municipality_type": None,
            "municipality_raw": None,
            "is_valid": is_valid,
            "is_failure": is_failure,
            "invalid_tests_raw": "|".join(invalid_tests) if invalid_tests else NO_FAILURE_SENTINEL,
            "invalid_tests": invalid_tests,
            "n_failed_tests": len(invalid_tests),
            "m_s_no": None,
            "s_no_first": None,
            "gso_code": None,
            "barcode": bc,
            "final_report_raw": None,
            "final_report_code": None,
            "data_quality_flags": None if code_known else "gso_code_unassigned",
            "year": year,
            "failed_pathogens": failed_pathogens,
            "failed_indicators": failed_indicators,
            "severity_tier": severity,
            "has_pathogen_failure": bool(failed_pathogens),
            "chain_invalid_count_90d": 0,       # no facility data -> not computable
            "is_repeat_offender_90d": False,
            "sector": None,
            "gso_code_canonical": code if code_known else None,
            "gso_code_rule_applied": rule if isinstance(rule, str) else None,
            "gso_product_name_en": entry.get("name_en"),
            "gso_product_name_ar": entry.get("name_ar"),
            "gso_category_letter": entry.get("category_letter"),
            "gso_category_name_en": entry.get("category_name_en"),
            "gso_sub_products_ar": entry.get("sub_products_ar"),
            "gso_panel_complete": (g["gso_panel_complete"].iloc[0]
                                   if code_known else None),
            "gso_lab_vs_gso_disagree": disagree,
            "gso_tests_missing": (g["gso_tests_missing"].iloc[0]
                                  if code_known else None),
            "review_state": review_state.get(bc),
        })

    df = pd.DataFrame(rows, columns=WIDE_COLUMNS)
    for col, dt in WIDE_DTYPES.items():
        df[col] = df[col].astype(dt)
    for col in ("invalid_tests", "failed_pathogens", "failed_indicators"):
        df[col] = df[col].astype(object)
    return df


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def build_year(year: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (wide_df, long_df) for one year, matching the existing cleaned
    schemas with review_state appended."""
    split = _split_micro()
    micro = split[split["year"] == year]
    if len(micro) == 0:
        empty_w = pd.DataFrame(columns=WIDE_COLUMNS).astype(WIDE_DTYPES)
        empty_l = pd.DataFrame(columns=LONG_COLUMNS).astype(LONG_DTYPES)
        for col in ("invalid_tests", "failed_pathogens", "failed_indicators"):
            empty_w[col] = empty_w[col].astype(object)
        return empty_w, empty_l

    long_full = _build_long(micro, year)
    wide = _aggregate_wide(long_full, year)
    long = long_full.drop(columns=["sampling_date", "_gso_rule"])
    return wide, long


def _write(df: pd.DataFrame, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, compression="zstd", index=False)


def _micro_outdir(year: int):
    if year in P.DELIVER_YEARS:
        return P.CLEANED / "micro"
    if year in P.EXTRACT_YEARS:
        return P.EXTRACT / "micro"
    return P.VALID


def main() -> int:
    for year in P.DELIVER_YEARS + P.VALIDATE_YEARS + P.EXTRACT_YEARS:
        outdir = _micro_outdir(year)
        wide, long = build_year(year)
        if len(long) == 0:
            print(f"  {year}: no micro rows — skipping empty-year output")
            continue
        _write(wide, outdir / f"micro_wide_{year}.parquet")
        _write(long, outdir / f"micro_long_{year}.parquet")
        print(f"  {year}: wide={len(wide)} samples, long={len(long)} results"
              f" -> {outdir.relative_to(P.RECOV)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
