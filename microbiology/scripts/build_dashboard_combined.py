"""Build a self-contained interactive HTML dashboard from BOTH years stacked.

Reads:  cleaned/data2024.parquet + cleaned/data2025.parquet
Writes: app/dashboard_data.json + reports/microbiology_dashboard.html
        (the single-file report is assembled FROM the app/ sources:
        index.html + inlined styles.css + app.js + the payload)

Adds a Year filter on top of the 2025 dashboard's chip set. 2024-only and
2025-only rows are both fully supported; columns missing in 2024 (sample_type,
facility_chain, municipality, etc.) just render as '—' / 'other' for those rows.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_2025 = ROOT / "schemas" / "lab_data_2025_v1.yaml"
OUT_HTML = ROOT / "reports" / "microbiology_dashboard.html"

# Canonical test names used by the exclude toggles. Both 2024 and 2025 spellings
# are listed so the toggle catches every sample regardless of which year it came
# from. The cleaner already canonicalises spelling variants to these forms.
TBC_NAMES = ["العد الكلي للبكتيريا", "العدد الكلي للبكتيريا"]
YEAST_MOULD_NAMES = ["الخمائر والاعفان"]
EXCLUDE_RAW_MEAT_SAMPLE_TYPES = ["raw_meat", "cooked_meat_poultry"]
EXCLUDE_ANIMAL_FEED_SAMPLE_TYPES = ["animal_feed"]

# Sector centroids — used as the bubble location for sector-only rows that
# have no specific sub-municipality. Keyed by the 5-sector English labels
# that derive_sector produces.
SECTOR_CENTROIDS: dict[str, tuple[float, float]] = {
    "East":    (24.7275, 46.7840),
    "North":   (24.8400, 46.6900),
    "West":    (24.6300, 46.6033),
    "Central": (24.6740, 46.6950),
    "South":   (24.5470, 46.7800),
    "Special": (24.6877, 46.7219),   # private samples (العينات الخاصة) — Riyadh centre
}


# 5-sector canonical mapping (user direction 2026-07-09): mirrors the chemistry
# taxonomy — the five central districts form their own Central sector rather
# than being redistributed into the compass sectors.
#   الملز / المعذر / العليا / الشميسي / البطحاء → Central
SECTOR_5_OF_SUBMUNI: dict[str, str] = {
    # North
    "الشمال":   "North",
    # East
    "الروضة":   "East",
    "الشرق":    "East",
    # West
    "عرقة":     "West",
    "نمار":     "West",
    "العريجاء": "West",
    # Central
    "الملز":    "Central",
    "المعذر":   "Central",
    "العليا":   "Central",
    "الشميسي":  "Central",
    "البطحاء":  "Central",
    # South
    "الشفا":    "South",
    "العزيزية": "South",
    "الحاير":   "South",
    "النسيم":   "South",
    "السلي":    "South",
}
# Arabic sector-only labels (no sub-municipality) → 5-sector English. The
# Central sector ('فرع أمانة في المنطقة الوسطى', 'وسط الرياض') now maps to
# Central (restored to match the chemistry 5-sector taxonomy).
SECTOR_5_OF_RAW_SECTOR: dict[str, str | None] = {
    "فرع أمانة في الشرق":           "East",
    "فرع أمانة في الشمال":          "North",
    "فرع أمانة في الغرب":           "West",
    "فرع أمانة في الجنوب":          "South",
    "فرع أمانة في المنطقة الوسطى":  "Central",
    "قطاع الشمال":                  "North",
    "وسط الرياض":                   "Central",
    "القطاع وسط الرياض":            "Central",
}

# Map sector to English label everywhere downstream. Order = canonical
# taxonomy order used by sector selectors and KPI charts.
SECTORS_5 = ["East", "North", "West", "Central", "South", "Special"]


def derive_sector_5(municipality, raw_sector):
    """Return one of East/West/North/Central/South/Special or None.
    Priority: sub-municipality (precise) over sector-only label; private
    samples (عينة خاصة) form the Special sector."""
    if municipality is not None and not (isinstance(municipality, float) and pd.isna(municipality)):
        s = str(municipality).strip()
        if s == "عينة خاصة":
            return "Special"
        if s in SECTOR_5_OF_SUBMUNI:
            return SECTOR_5_OF_SUBMUNI[s]
    if raw_sector is not None and not (isinstance(raw_sector, float) and pd.isna(raw_sector)):
        s = str(raw_sector).strip()
        if s in SECTOR_5_OF_RAW_SECTOR:
            return SECTOR_5_OF_RAW_SECTOR[s]
    return None


# 2025-source rows have a `sample_type` but no GSO classification (the 2025
# pipeline doesn't carry gso_code). To put 2024 and 2025 on equal footing for
# product-level analysis, derive a pseudo-GSO category for 2025 from
# sample_type — using the same English category names as the 2024 GSO
# vocabulary so both years line up in the same chart/filter.
# (User-confirmed mapping 2026-06-14.)
# Arabic organism / test transliteration variants — merge spellings so the
# chip filter and bar charts treat them as a single organism. Map every
# observed variant to its canonical form (= the cleaner Arabic spelling).
# User direction 2026-06-14: "بايلس سيريس (29)" and "بايلص سيرز (31)" are
# the same Bacillus cereus and should be one chip.
ORGANISM_NORMALIZE: dict[str, str] = {
    # Bacillus cereus
    "باصلص سيرز":         "باسيلس سيريس",
    # Total bacterial count — العدد (correct) vs العد (typo missing د)
    "العد الكلي للبكتيريا": "العدد الكلي للبكتيريا",
    # Yeasts & moulds — multiple spacings + one orphan fragment
    "خمائر و اعفان":      "الخمائر والاعفان",
    "خمائر واعفان":       "الخمائر والاعفان",
    "والاعفان":           "الخمائر والاعفان",
    # Enterobacteriaceae — missing ي variant
    "انتروباكتريسي":      "انتيروباكتريسي",
    # Pseudomonas — typo extra م
    "سيدومومناس":         "سيدوموناس",
    # E. coli — missing space
    "ايشريشياكولاي":      "ايشيريشيا كولاي",
}


def normalize_organism(name):
    """Map a raw organism / test name to its canonical Arabic spelling."""
    if name is None:
        return None
    return ORGANISM_NORMALIZE.get(name, name)


# Reverse bridge: GSO category → sample_type. Many sample_types map to one
# GSO category; for the reverse we pick the most representative single type
# (e.g. Meat & Poultry → cooked_meat_poultry, the more common 2025 form).
# Used to derive a sample_type proxy for 2024 rows so the Severity-by-
# sample-type heatmap spans both years.
GSO_TO_SAMPLE_TYPE: dict[str, str] = {
    "Fruit and Vegetables":                                 "produce",
    "Dairy Products":                                       "dairy",
    "Tomato Concentrates, Sauces, Vinegar, Spices and Herbs": "sauce_condiment",
    "Ready to Eat Foods":                                   "prepared_meal",
    "Meat, Poultry and its Products":                       "cooked_meat_poultry",
    "Chocolate, Sweets and their Ingredients":              "sweets_bakery",
    "Beverages":                                            "beverage",
    "Drinking Water":                                       "water",
    "Cereals; Legumes and their Products":                  "sweets_bakery",
    "Jelly, Jam and Marmalade":                             "sweets_bakery",
    "Fish and Shellfish their Products":                    "cooked_meat_poultry",
    "Egg and Egg Products":                                 "dairy",
    "Fats and Oils":                                        "other",
    "Miscellaneous Foods":                                  "other",
    "Infants, Children and Certain Categories of Dietetic Foods": "other",
    "Animal Feed":                                          "animal_feed",
    "Environmental Swabs":                                  "swab",
}


# Arabic-keyword → GSO 1016 category lookup, used as a 3rd-tier fallback
# when a row has neither native GSO nor a sample_type bridge. ORDER MATTERS —
# the first matching keyword wins (so equipment-swab tokens are checked before
# food tokens that might appear in equipment names).
NAME_KEYWORDS_TO_GSO: list[tuple[list[str], str]] = [
    # equipment / environmental — check first so "طاولة تقطيع اجبان" doesn't
    # match "جبن" before "طاولة"
    (['مسحة','مسح ','طاولة','ثلاجة','فرامة','قطاعة','عصارة','خلاط','مفرمة'], 'Environmental Swabs'),
    (['ماء','مياه','مياة'], 'Drinking Water'),
    (['علف','أعلاف'], 'Animal Feed'),
    (['بيض','بيوض'], 'Egg and Egg Products'),
    (['سمك','تونة','كابوريا','جمبري','ربيان','روبيان','سبيط','حبار','محار','أسماك','اسماك'], 'Fish and Shellfish their Products'),
    (['حليب','لبن','زبادي','جبن','جبنة','أجبان','زبدة','قشطة','لبنة','جبنه','مرتديلا','حلوم','كريمة','كريم','قشدة','تشيز','شيدر'], 'Dairy Products'),
    (['لحم','لحوم','دجاج','كباب','شاورما','هامبرغر','نقانق','سجق','ديك رومي','بسطرمة','كفتة'], 'Meat, Poultry and its Products'),
    (['عصير','مشروب','شاي','قهوة','كوكا','بيبسي','كركدية','نسكافيه'], 'Beverages'),
    (['شوكولا','بسكويت','كعك','كيك','حلوى','حلويات','حلا','معمول','بقلاوة','كنافة','بسبوسة','حلويه','بقلاوه','صنوبر','شيرة','مهلبية','بيتي فور'], 'Chocolate, Sweets and their Ingredients'),
    (['مربى','جلي','مرملاد'], 'Jelly, Jam and Marmalade'),
    (['عسل الأطفال','حلويات الأطفال','حليب اطفال','حليب أطفال'], 'Infants, Children and Certain Categories of Dietetic Foods'),
    (['زيت','زيوت','سمن','دهن'], 'Fats and Oils'),
    (['خبز','عجين','معكرون','مكرون','رز','أرز','ارز','عدس','فاصوليا','فول','بقول','حبوب','شوفان','نشا','قمح','طحين','بليلة','ذرة','فشار','فريكة','شابور','وافل'], 'Cereals; Legumes and their Products'),
    (['طماطم','خيار','خس','بصل','فلفل','جزر','بطاطا','بطاطس','ثوم','بقدونس','نعناع','كزبرة','خضار','خضروات','فواكه','تفاح','موز','برتقال','عنب','مانجو','مانجا','فراولة','ليمون','رمان','بطيخ','شمام','تين','مشمش','كرز','أناناس','افوكادو','بروكلي','قرنبيط','زعتر','جرجير','جيرجير','بنجر','شمر','ملفوف','كرنب','قرع','كوسا','شمندر','باذنجان','هلابينو','فجل','كرفس','خوخ','بامية'], 'Fruit and Vegetables'),
    (['صوص','شطة','مايونيز','كاتشب','خل','بهارات','توابل','مخلل','معجون طماطم','كركم','قرفة','صوصات','تتبيلة','باربكيو'], 'Tomato Concentrates, Sauces, Vinegar, Spices and Herbs'),
    (['ايدام','مصقع','ملوخية','حواوش','ممبار','تبولة','سلطة','حمص','متبل','بابا غنوج','باباغنوج','محمرة','محشي','منسف','مقلوبة','كبة','ورق عنب','فطيرة','معجنات','شوربة','شربة','صيادية','وجبة','وجبه','فلافل','شكشوكة','مكدوس'], 'Ready to Eat Foods'),
]


def classify_sample_name(name) -> str | None:
    """Map an Arabic sample_name to a GSO 1016 category (or None)."""
    if name is None: return None
    try:
        if pd.isna(name): return None
    except Exception: pass
    s = str(name).strip()
    if not s: return None
    for kws, cat in NAME_KEYWORDS_TO_GSO:
        for kw in kws:
            if kw in s: return cat
    return None


SAMPLE_TYPE_TO_GSO: dict[str, str] = {
    "produce":             "Fruit and Vegetables",
    "dairy":               "Dairy Products",
    "sauce_condiment":     "Tomato Concentrates, Sauces, Vinegar, Spices and Herbs",
    "prepared_meal":       "Ready to Eat Foods",
    "raw_meat":            "Meat, Poultry and its Products",
    "cooked_meat_poultry": "Meat, Poultry and its Products",
    "fish":                "Fish and Shellfish their Products",
    "egg":                 "Egg and Egg Products",
    "cereals":             "Cereals; Legumes and their Products",
    "sweets_bakery":       "Chocolate, Sweets and their Ingredients",
    "beverage":            "Beverages",
    "water":               "Drinking Water",
    "swab":                "Environmental Swabs",
    "animal_feed":         "Animal Feed",
    # "other" deliberately unmapped (was → Miscellaneous) so those rows fall
    # through to classify_sample_name() and get a real category by name where
    # possible (Muhannad 2026-07-09).
}


# Per-sample_id GSO-category overrides — Muhannad's micro sheet-8 targets
# (2026-07-09). Authoritative: applied BEFORE the native/sample_type/name
# derivation. Handles categories sample_type cannot express (Fish, Cereals,
# Fats) and his specific per-sample calls. Keyed by lowercased sample_id.
def _load_gso_corrections() -> dict:
    import csv
    p = ROOT / "scripts" / "gso_category_corrections.csv"
    out = {}
    if p.exists():
        with p.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                sid = (row.get("sample_id") or "").strip().lower()
                cat = (row.get("gso_category") or "").strip()
                if sid and cat:
                    out[sid] = cat
    return out

GSO_CORRECTIONS = _load_gso_corrections()


# Per-sample_NAME GSO-category overrides — Muhannad's full-review sheet
# (2026-07-18). He reviewed every distinct sample_name and re-assigned the
# mis-classified ones. Applied AFTER the per-sample_id override but BEFORE the
# native/sample_type/name-keyword derivation, so an explicit name ruling wins
# over the automatic guess for every sample of that name, across both years.
# Keyed by the stripped sample_name string.
def _load_name_corrections() -> dict:
    import csv
    p = ROOT / "scripts" / "name_gso_corrections.csv"
    out = {}
    if p.exists():
        with p.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                nm = (row.get("sample_name") or "").strip()
                cat = (row.get("gso_category") or "").strip()
                if nm and cat:
                    out[nm] = cat
    return out

NAME_CORRECTIONS = _load_name_corrections()


# Keyword-level GSO overrides (Muhannad 2026-07-18). Applied AFTER the exact
# NAME_CORRECTIONS (so his explicit per-name rulings still win) but BEFORE the
# native/sample_type/name-keyword derivation, so a keyword rule beats the
# automatic bucket. Rules are tried in order — first match wins — so the
# beverage rule precedes the nut rule (a nut *drink* like عصير لوز stays a
# beverage). `excl` blocks a rule for surface swabs (مسح) and, for nuts, real
# oils (زيت) which stay in Fats and Oils.
NAME_KEYWORD_OVERRIDES = [
    (["مشروب", "عصير"], "Beverages", ["مسح"]),
    (["مكسرات", "فستق", "بستاشيو", "بستاشو", "لوز", "كاجو", "بندق", "جوز",
      "فول سوداني", "بيكان", "عين جمل", "بسبوسة"],
     "Chocolate, Sweets and their Ingredients", ["مسح", "زيت"]),
]


def classify_name_override(name) -> str | None:
    """Keyword override: مشروب/عصير → Beverages, nuts/بسبوسة → Sweets."""
    if name is None:
        return None
    try:
        if pd.isna(name):
            return None
    except Exception:
        pass
    s = str(name).strip()
    if not s:
        return None
    for kws, cat, excl in NAME_KEYWORD_OVERRIDES:
        if any(x in s for x in excl):
            continue
        if any(k in s for k in kws):
            return cat
    return None


def load_test_classification() -> dict:
    """Read pathogen/indicator sets from the 2025 schema YAML."""
    with SCHEMA_2025.open("r", encoding="utf-8") as f:
        schema = yaml.safe_load(f)
    tc = schema["test_classification"]
    return {"pathogen": list(tc["pathogen"]), "indicator": list(tc["indicator"])}


DATA_COLS = [
    "year",          # 0  2024 / 2025
    "date",          # 1
    "year_month",    # 2
    "quarter",       # 3
    "dow",           # 4
    "chain",         # 5
    "facility",      # 6
    "municipality",  # 7
    "mun_type",      # 8
    "sector",        # 9
    "valid",         # 10
    "failure",       # 11
    "pathogen",      # 12
    "severity",      # 13
    "n_failed",      # 14
    "ro_count",      # 15
    "failed_tests",  # 16
    "gso_category",  # 17  English category name (e.g., 'Dairy Products') — also the sample vocabulary
    "gso_product",   # 18  English product name (e.g., 'Hard and semi–hard cheese')
    "gso_code",      # 19  canonical code (e.g., 'A-13')
    "panel_complete",# 20  True/False/null — was the full GSO panel run? (2024-only)
    "lab_disagree",  # 21  True/False/null — does lab verdict disagree with GSO limit?
    "sample_name",   # 22  Specific sample name (e.g. تبولة, جبنة فيتا) for subtype rankings
    "sample_type",   # 23  Decision-making bucket (produce, dairy, swab, etc.)
    "dq_flags",      # 24  Pipe-separated data_quality_flags from the cleaner
    "panel_gap_kind",# 25  'systematic'/'sporadic'/null — why the GSO panel is incomplete (2024-only)
    "gso_code_rule_applied",# 26  'cooked_to_P'/'sauce_to_G'/null — GSO code set/overridden by the name-rule layer (2026-08-09)
    "sample_id",     # 27  raw sample identifier — powers the Inspect-Records modal search + CSV (appended at the end so existing column indices are unchanged)
]


def _val(x):
    if x is None:
        return None
    try:
        if pd.isna(x):
            return None
    except (TypeError, ValueError):
        pass
    return x


def build_data(df: pd.DataFrame) -> dict:
    # Re-derive severity from the YAML test_classification at dashboard-build
    # time so reclassifications (e.g. Pseudomonas → pathogen per the
    # 2026-06-18 user direction) take effect without re-running the cleaner.
    # The cleaner's stored severity_tier is used as a fallback only when
    # no failed_tests list exists on the row.
    tc = load_test_classification()
    pathogen_set = {normalize_organism(t) for t in tc["pathogen"]}

    # GSO panel-gap split (2024 coded rows): a missing test counts as
    # "systematic" when the lab skips it for >=90% of the samples sharing the
    # same GSO code — a standing practice gap, not a one-off. A sample's gap
    # kind is 'systematic' if any of its missing tests is systematic, else
    # 'sporadic'. Keyed by (code, missing-string) which fully determines it.
    from collections import Counter as _GapCounter
    gap_kind_by_key: dict = {}
    if "gso_tests_missing" in df.columns and "gso_code_canonical" in df.columns:
        # 2024-only: panel/test data exists solely for 2024. 2025 rule-assigned
        # codes carry no test records, so counting them in the per-code totals
        # dilutes the >=90% skip-rate and wrongly flips systematic gaps to
        # sporadic (regression found 2026-08-11: 14/4112 instead of ~1758/2368).
        _coded = df["gso_code_canonical"].notna() & (df["year"] == 2024)
        _code_tot = df.loc[_coded, "gso_code_canonical"].value_counts()
        _pair = _GapCounter()
        for _c, _m in zip(df.loc[_coded, "gso_code_canonical"],
                          df.loc[_coded, "gso_tests_missing"]):
            if isinstance(_m, str):
                for _t in _m.split("|"):
                    _pair[(_c, _t)] += 1
        for _c, _m in zip(df["gso_code_canonical"], df["gso_tests_missing"]):
            if pd.isna(_c) or not isinstance(_m, str):
                continue
            # _code_tot/_pair are built from 2024 only; a code seen only in a
            # later year (e.g. 2026-only 'D-4') has no 2024 basis → sporadic,
            # never a KeyError.
            gap_kind_by_key[(_c, _m)] = (
                "systematic"
                if _code_tot.get(_c, 0) and any(_pair[(_c, _t)] / _code_tot[_c] >= 0.9
                       for _t in _m.split("|"))
                else "sporadic"
            )

    def _derive_severity(failed_list):
        if not failed_list:
            return "none", False
        path_distinct = {t for t in failed_list if t in pathogen_set}
        has_pathogen = bool(path_distinct)
        if len(path_distinct) >= 2:
            return "multi_pathogen", True
        if len(path_distinct) == 1:
            return "pathogen", True
        return "indicator_only", False

    rows: list[list] = []
    for r in df.itertuples(index=False):
        # severity_tier='none' = fully compliant samples. We KEEP these in
        # the payload so the headline KPIs (Total Samples, Compliance Rate,
        # etc.) can count them. The charts auto-filter them out via the
        # `filteredActive` set in applyFilters, so the visual behaviour
        # stays focused on severity events as per the 2026-06-14 directive.
        sev_raw = _val(r.severity_tier) or "none"
        sd = r.sampling_date
        date_str = sd.strftime("%Y-%m-%d") if pd.notna(sd) else None
        valid = None
        if pd.notna(r.is_valid):
            valid = 1 if bool(r.is_valid) else 0
        failure_b = None if pd.isna(r.is_failure) else (1 if bool(r.is_failure) else 0)
        pathogen_b = 0
        if pd.notna(r.has_pathogen_failure):
            pathogen_b = 1 if bool(r.has_pathogen_failure) else 0
        # Normalize Arabic organism variants (typos / spacing) to canonical
        # spellings, then dedupe so a row that listed both 'باصلص سيرز' and
        # 'باسيلس سيريس' counts once, not twice.
        if r.invalid_tests is not None:
            seen, failed = set(), []
            for t in r.invalid_tests:
                tn = normalize_organism(t)
                if tn not in seen:
                    seen.add(tn)
                    failed.append(tn)
        else:
            failed = []
        # Re-derive severity from the current YAML classification (overrides
        # whatever the cleaner stored). When failed_tests is empty, fall
        # back to the cleaner's stored value (handles edge cases where the
        # cleaner had richer info than the dashboard payload).
        if failed:
            sev_raw, pathogen_bool = _derive_severity(failed)
            pathogen_b = 1 if pathogen_bool else 0
        # 3-tier GSO classification (applied to every year for consistency):
        #   1. Native GSO category from the parquet (best — direct from source)
        #   2. Bridge from sample_type (2025 — derived from category mapping)
        #   3. Keyword-classify the Arabic sample_name (catches 2023/2024 gaps)
        # 0. Per-sample_id override (Muhannad's targets) — wins over everything.
        _sid = _val(getattr(r, "sample_id", None))
        gso_cat = GSO_CORRECTIONS.get(str(_sid).strip().lower()) if _sid is not None else None
        if gso_cat is None:
            _nm = _val(getattr(r, "sample_name", None))
            if _nm is not None:
                gso_cat = NAME_CORRECTIONS.get(str(_nm).strip())
        if gso_cat is None:
            gso_cat = classify_name_override(_val(getattr(r, "sample_name", None)))
        if gso_cat is None:
            gso_cat = _val(getattr(r, "gso_category_name_en", None))
        if gso_cat is None:
            st = _val(getattr(r, "sample_type", None))
            if st is not None:
                gso_cat = SAMPLE_TYPE_TO_GSO.get(st)
        if gso_cat is None:
            gso_cat = classify_sample_name(_val(getattr(r, "sample_name", None)))
        # Truly-unclassified rows go to Miscellaneous so they don't disappear
        # from any chart's denominator. The unclassified count is tracked
        # via the data_quality_flags column already.
        if gso_cat is None:
            gso_cat = 'Miscellaneous Foods'
        # The GSO category IS the sample vocabulary now — one column (was
        # duplicated as `sample_type`; consolidated 2026-07-16).
        rows.append([
            int(r.year),
            date_str,
            _val(r.year_month),
            int(r.quarter) if pd.notna(r.quarter) else None,
            int(r.day_of_week) if pd.notna(r.day_of_week) else None,
            _val(r.facility_chain),
            _val(r.facility_name),
            _val(r.municipality),
            _val(r.municipality_type),
            # 5-sector taxonomy (East/North/West/Central/South). Derived from the
            # sub-municipality when present, else from the raw sector label.
            derive_sector_5(_val(r.municipality), _val(r.sector)),
            valid,
            failure_b,
            pathogen_b,
            sev_raw,
            len(failed),  # distinct failed tests — matches the deduped failed_tests
                          # list (col 16); raw n_failed_tests double-counts the 6 rows
                          # that repeat one organism spelling. (audit 2026-08-20)
            int(r.chain_invalid_count_90d) if pd.notna(r.chain_invalid_count_90d) else 0,
            failed,
            gso_cat,
            _val(getattr(r, "gso_product_name_en", None)),
            _val(getattr(r, "gso_code_canonical", None)),
            (None if pd.isna(getattr(r, "gso_panel_complete", None))
             else (1 if bool(getattr(r, "gso_panel_complete")) else 0)),
            (None if pd.isna(getattr(r, "gso_lab_vs_gso_disagree", None))
             else (1 if bool(getattr(r, "gso_lab_vs_gso_disagree")) else 0)),
            _val(getattr(r, "sample_name", None)),  # specific subtype name
            _val(getattr(r, "sample_type", None)),
            _val(getattr(r, "data_quality_flags", None)),
            gap_kind_by_key.get((
                _val(getattr(r, "gso_code_canonical", None)),
                _val(getattr(r, "gso_tests_missing", None)),
            )),
            _val(getattr(r, "gso_code_rule_applied", None)),
            _sid,  # 27  sample_id (already computed above) — for modal search + CSV
        ])
    return {"cols": DATA_COLS, "rows": rows}


def build_facets(df: pd.DataFrame) -> dict:
    months = sorted([m for m in df["year_month"].dropna().unique().tolist()])
    # sample_types is now the same vocabulary as the GSO 1016 categories
    # (see build_data — sample_type slot carries the GSO category name so
    # all years share one taxonomy). Built later, sorted by combined
    # volume, so a single list serves both the heatmap and any sample-type
    # filter that gets re-added later.
    sample_types = []  # populated below once gso_cats is computed
    # Severity = "none" dropped per user direction 2026-06-14 — fully
    # compliant samples are excluded from the dashboard entirely, so the
    # filter offers only the 3 actual severity tiers.
    severity = ["indicator_only", "pathogen", "multi_pathogen"]
    years = sorted([int(y) for y in df["year"].dropna().unique().tolist()])
    # 5-sector canonical order (East → North → West → Central → South).
    # Discard 'Special' from sector filters per user direction.
    sectors = [s for s in SECTORS_5 if s != "Special"]
    # GSO categories — combine the 15 real 2024 categories with the 12
    # 2025-derived categories (from sample_type) for one cross-year list.
    cat_counts: dict[str, int] = {}
    if "gso_category_name_en" in df.columns:
        for c, n in df["gso_category_name_en"].dropna().value_counts().items():
            cat_counts[c] = cat_counts.get(c, 0) + int(n)
    if "sample_type" in df.columns:
        for st, n in df["sample_type"].dropna().value_counts().items():
            mapped = SAMPLE_TYPE_TO_GSO.get(st)
            if mapped:
                cat_counts[mapped] = cat_counts.get(mapped, 0) + int(n)
    gso_cats = [c for c, _ in sorted(cat_counts.items(), key=lambda x: -x[1])]
    # GSO products list, sorted alphabetically, with code in label for clarity.
    gso_products = []
    if "gso_product_name_en" in df.columns and "gso_code_canonical" in df.columns:
        pair = df[["gso_product_name_en", "gso_code_canonical"]].dropna().drop_duplicates()
        pair = pair.sort_values("gso_code_canonical")
        gso_products = [
            {"name": p, "code": c, "label": f"{c} · {p}"}
            for p, c in zip(pair["gso_product_name_en"], pair["gso_code_canonical"])
        ]
    audit_counts = {
        "panel_incomplete": (
            int((df.get("gso_panel_complete", pd.Series([])) == False).sum())
            if "gso_panel_complete" in df.columns else 0
        ),
        "lab_disagree": (
            int((df.get("gso_lab_vs_gso_disagree", pd.Series([])) == True).sum())
            if "gso_lab_vs_gso_disagree" in df.columns else 0
        ),
    }
    # Default date range clamps to the year boundaries of years actually present
    # so a stray 2022 typo from the source doesn't widen the picker by 14 months.
    sensible_min = pd.Timestamp(f"{min(years)}-01-01")
    sensible_max = pd.Timestamp(f"{max(years)}-12-31")
    actual_min = df["sampling_date"].min()
    actual_max = df["sampling_date"].max()
    default_min = max(actual_min, sensible_min) if pd.notna(actual_min) else sensible_min
    default_max = min(actual_max, sensible_max) if pd.notna(actual_max) else sensible_max
    # Pathogen chips, sorted by failure-count in actual data (most common first).
    # Zero-failure pathogens still appear at the tail so the taxonomy is complete.
    # Variants from the YAML schema get collapsed via ORGANISM_NORMALIZE so each
    # organism is offered as a single chip (no more Bacillus-cereus duplicates).
    test_classes = load_test_classification()
    canonical_pathogens: list[str] = []
    canonical_indicators: list[str] = []
    seen_p, seen_i = set(), set()
    for t in test_classes["pathogen"]:
        c = normalize_organism(t)
        if c not in seen_p:
            seen_p.add(c); canonical_pathogens.append(c)
    for t in test_classes["indicator"]:
        c = normalize_organism(t)
        if c not in seen_i:
            seen_i.add(c); canonical_indicators.append(c)
    test_classes = {"pathogen": canonical_pathogens, "indicator": canonical_indicators}
    pathogen_set = set(canonical_pathogens)
    indicator_set = set(canonical_indicators)

    # Count failures per organism (pathogen + indicator). DEDUPE per-row
    # using a set, so a row that listed two spelling variants of the same
    # organism (e.g. 'خمائر و اعفان' + 'خمائر واعفان') counts once — matching
    # the row-deduped behaviour of build_data so the chip count = the click
    # result exactly.
    failure_counts: dict[str, int] = {}
    for failed_list in df.get("invalid_tests", pd.Series([], dtype=object)):
        if failed_list is None:
            continue
        seen = set()
        for t in failed_list:
            tn = normalize_organism(t)
            if tn in seen: continue
            seen.add(tn)
            if tn in pathogen_set or tn in indicator_set:
                failure_counts[tn] = failure_counts.get(tn, 0) + 1
    pathogens_ordered = sorted(canonical_pathogens,
                                key=lambda t: (-failure_counts.get(t, 0), t))
    indicators_ordered = sorted(canonical_indicators,
                                 key=lambda t: (-failure_counts.get(t, 0), t))
    pathogen_chips = [
        {"name": t, "count": failure_counts.get(t, 0), "class": "pathogen"}
        for t in pathogens_ordered
    ]
    indicator_chips = [
        {"name": t, "count": failure_counts.get(t, 0), "class": "indicator"}
        for t in indicators_ordered
    ]
    return {
        "years": years,
        "months": months,
        "severity": severity,
        "sectors": sectors,
        "test_classes": test_classes,
        "pathogen_chips": pathogen_chips,
        "indicator_chips": indicator_chips,
        "gso_categories": gso_cats,
        "gso_products": gso_products,
        "audit_counts": audit_counts,
        "map_centroids": {
            "sectors":        {name: list(coords) for name, coords in SECTOR_CENTROIDS.items()},
            "default_center": [24.7000, 46.7000],
            "default_zoom":   9.5,
        },
        "exclude_constants": {
            "tbc_names": TBC_NAMES,
            "yeast_mould_names": YEAST_MOULD_NAMES,
            "raw_meat_sample_types": EXCLUDE_RAW_MEAT_SAMPLE_TYPES,
            "animal_feed_sample_types": EXCLUDE_ANIMAL_FEED_SAMPLE_TYPES,
        },
        "date_min": default_min.strftime("%Y-%m-%d"),
        "date_max": default_max.strftime("%Y-%m-%d"),
        "row_count": len(df),
    }


def main() -> None:
    # Load every per-year wide parquet present on disk (data<YEAR>.parquet).
    # 2025 is the "no gso_code at source" outlier so we treat it the same as
    # the rest — load + tag year + stack.
    import re as _re
    cleaned_dir = ROOT / "cleaned"
    year_files = []
    for p in sorted(cleaned_dir.glob("data*.parquet")):
        m = _re.match(r"^data(\d{4})\.parquet$", p.name)
        if m:
            year_files.append((int(m.group(1)), p))

    frames = []
    for year, path in year_files:
        df = pd.read_parquet(path)
        if "year" not in df.columns:
            df = df.assign(year=year)
        frames.append(df)
        print(f"  loaded {path.name}: {len(df)} rows (year={year})")

    if not frames:
        raise SystemExit("no data<YEAR>.parquet files found in cleaned/")

    # Union the columns (2026-07-16): the old intersection dropped 2024-only
    # columns — notably the native GSO family (gso_category_name_en etc.) — which
    # forced 2024 into keyword classification. build_data/build_facets read
    # columns via getattr(..., None), so 2025's absent GSO columns become NaN and
    # fall through to the sample_type derivation, while 2024 keeps native GSO.
    combined = pd.concat(frames, ignore_index=True)
    combined = combined.sort_values(["sampling_date", "year"], kind="mergesort", na_position="last")

    # Guard: DATA_COLS may reference columns not yet present on older
    # parquets (e.g. gso_code_rule_applied, added 2026-08-09). Fill with
    # null rather than letting build_data's getattr(..., None) silently
    # mask a real absence.
    for _c in DATA_COLS:
        if _c not in combined.columns:
            combined[_c] = None

    data = build_data(combined)
    facets = build_facets(combined)
    # Order the GSO-category facet by each row's single RESOLVED category
    # (build_data assigns exactly one per sample), NOT build_facets' native +
    # sample_type tally which double-counts the ~14k rows carrying both — so the
    # category filter chips and heatmap axis read in true per-sample volume
    # order. Purely a display-ordering fix; no cell count changes. (audit 2026-08-20)
    _gci = data["cols"].index("gso_category")
    _res_counts: dict[str, int] = {}
    for _row in data["rows"]:
        _c = _row[_gci]
        if _c:
            _res_counts[_c] = _res_counts.get(_c, 0) + 1
    facets["gso_categories"] = sorted(
        facets["gso_categories"], key=lambda c: (-_res_counts.get(c, 0), c))
    # Per-test 2024 statistics from OUR test-level long data (2026-08-27).
    # User directive: our computed numbers are authoritative — where the annual
    # report disagrees, the annual figure is adjusted down to ours. 2025 has no
    # per-test source, so its official Annual-Report numbers stay reference-only
    # (OFFICIAL_TESTS_2025 in app.js). `total` counts only records with a known
    # verdict (compliant + non-compliant); records without a clean verdict
    # (comparison-prefix / outside-GSO-method flags) are tallied separately.
    test_stats: dict[str, dict] = {}
    long_2024 = cleaned_dir / "data2024_long.parquet"
    if long_2024.exists():
        dfl = pd.read_parquet(long_2024, columns=["test_canonical", "validity"])
        dfl["test_norm"] = dfl["test_canonical"].map(normalize_organism)
        dfl = dfl[dfl["test_norm"].notna()]
        per_test: dict[str, dict] = {}
        n_no_verdict = 0
        for tname, grp in dfl.groupby("test_norm"):
            known = grp[grp["validity"].notna()]
            per_test[str(tname)] = {
                "total": int(len(known)),
                "nc": int((known["validity"] == False).sum()),  # noqa: E712 — pd.NA-safe comparison
            }
            n_no_verdict += int(grp["validity"].isna().sum())
        test_stats["2024"] = {
            "src": "our test-level records (data2024_long.parquet)",
            "tests": per_test,
            "no_verdict_records": n_no_verdict,
        }
        print(f"  2024 test stats: {sum(t['total'] for t in per_test.values())} "
              f"verdict-known records across {len(per_test)} tests "
              f"({n_no_verdict} records without a clean verdict)")

    payload = {
        "data": data,
        "facets": facets,
        "test_stats": test_stats,
    }
    payload["generated_at"] = datetime.now().strftime("%d %b %Y · %H:%M")
    payload_json = json.dumps(payload, ensure_ascii=False, default=str)

    # The app (app/) is the source of truth. The single-file report is
    # assembled FROM it: index.html with styles.css + app.js inlined and the
    # payload embedded as window.__EMBEDDED_PAYLOAD__ (picked up by the
    # bootstrap at the end of app.js).
    import base64
    app_dir = ROOT / "app"
    data_json = app_dir / "dashboard_data.json"
    data_json.write_text(payload_json, encoding="utf-8")
    print(f"  wrote {data_json}  ({data_json.stat().st_size / 1024:.0f} KB)")

    index_html = (app_dir / "index.html").read_text(encoding="utf-8")
    css = (app_dir / "styles.css").read_text(encoding="utf-8")
    app_js = (app_dir / "app.js").read_text(encoding="utf-8")
    echarts_js = (ROOT / "vendor" / "echarts-6.1.0.min.js").read_text(encoding="utf-8")

    # Embed the Riyadh Municipality (Amana) logo as a base64 data URI.
    # In-tree asset first; fall back to the legacy absolute path if present.
    logo_p = ROOT / "assets" / "riyadh_emblem.jpg"
    if not logo_p.exists():
        logo_p = Path("/home/bioinfo/Documents/Data-Analysis-Muhannad/amana.jpg")
    logo_uri = ("data:image/jpeg;base64," + base64.b64encode(logo_p.read_bytes()).decode("ascii")
                if logo_p.exists() else "")
    css = css.replace('url("assets/riyadh_emblem.jpg")', f'url("{logo_uri}")')

    link_tag = '<link rel="stylesheet" href="styles.css">'
    script_tag = '<script src="app.js" charset="utf-8"></script>'
    echarts_tag = '<script src="../vendor/echarts-6.1.0.min.js" charset="utf-8"></script>'
    assert index_html.count(link_tag) == 1, \
        "app/index.html: expected exactly one styles.css <link> tag"
    assert index_html.count(script_tag) == 1, \
        "app/index.html: expected exactly one app.js <script> tag"
    assert index_html.count(echarts_tag) == 1, \
        "app/index.html: expected exactly one echarts vendor <script> tag"
    html = index_html.replace(link_tag, "<style>\n" + css + "\n</style>")
    html = html.replace(echarts_tag, "<script>\n" + echarts_js + "\n</script>")
    html = html.replace(script_tag,
                        "<script>window.__EMBEDDED_PAYLOAD__ = " + payload_json + ";</script>\n"
                        "<script>\n" + app_js + "\n</script>")
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(html, encoding="utf-8")
    size_kb = OUT_HTML.stat().st_size / 1024
    counts_by_year = combined.groupby("year").size()
    counts_str = " ".join(f"{int(y)}={int(c)}" for y, c in counts_by_year.items())
    print(f"\nwrote {OUT_HTML}  ({size_kb:.0f} KB, {len(combined)} rows, {counts_str})")


if __name__ == "__main__":
    main()
