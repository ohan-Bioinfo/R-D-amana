# LIMS Recovery — Clean & Split Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clean the recovered SENAITE LIMS database, split it into microbiology and chemistry, and emit schema-matched parquet files for the years not yet cleaned (2018, 2019, 2020, 2021, 2023), validated against the existing 2024/2025 cleaned data.

**Architecture:** All work happens inside `Lims-data-retrived/`. The 29 MB source workbook is cached to per-sheet parquets. A department-split step tags each analysis result micro/chem using a *curated* category map (the DB's own `department` column is wrong for Aflatoxins). Two transformers read the split results + sample metadata and emit the existing cleaned schemas, reusing the repo's GSO reference, category classifier, and sector map. A reconciliation step runs 2024/2025 through the transformers and compares to the existing cleaned parquets to prove correctness before trusting the delivered years. The existing cleaner scripts are NOT modified — only their reference data/helper modules are imported.

**Tech Stack:** Python 3.12, pandas 3.0.2, pyarrow 24, PyYAML. No pytest — tests are plain `assert`-based scripts run with the project venv (repo convention). All commands use the interpreter `/home/lab/storage/Data-Analysis-Muhannad/microbiology/.venv/bin/python`.

**Spec:** `docs/superpowers/specs/2026-09-29-lims-recovery-clean-split-design.md` (read it alongside this plan).

## Global Constraints

- **Interpreter (verbatim):** `/home/lab/storage/Data-Analysis-Muhannad/microbiology/.venv/bin/python`. There is NO `python`/`pytest` on PATH. Never `pip install`.
- **Working root:** all new files live under `/home/lab/storage/Data-Analysis-Muhannad/Lims-data-retrived/`. Never write to `microbiology/cleaned/` or `chemistry/cleaned/` — those are read-only references in this phase.
- **Source workbook (read-only):** `Lims-data-retrived/LIMS_Recovery_Master.xlsx`.
- **Delivered years:** 2018, 2019, 2020, 2021, 2023 only → `cleaned_recovery/`. Years 2024, 2025 → `_validation/` (reconciliation only, NOT delivered). 2026 is excluded entirely.
- **Keep all records:** every `ReviewState` retained; add a `review_state` column to every output row. Never drop rows for being cancelled/invalid/in-progress.
- **Reuse, don't rewrite:** import reference assets from `microbiology/scripts/enrich_gso.py`, `microbiology/schemas/gso_1016_reference.yaml`, `chemistry/scripts/categories.py`, `chemistry/scripts/sectors.py`, `chemistry/scripts/_common.py`, `chemistry/schemas/chem_*.yaml`. Do not edit those files.
- **Git:** `git` IS available in this session (confirmed). Branch off `main` before the first commit; commit after each task. End every commit message with:
  `Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>`
- **Determinism:** re-running any script must produce byte-identical parquets. Sort deterministically before writing; never use wall-clock or random values in outputs.
- **Arabic strings:** category/analyte strings contain trailing spaces and RTL marks. Always `.strip()` before matching; match against the verbatim strings given in Task 2.

---

## Reference facts (verified — trust these)

**Source sheets** (`LIMS_Recovery_Master.xlsx`), the ones this plan uses:
- `Samples` (49,264 rows): `SampleID, ParentSampleID, ClientID, Client, ClientSampleID, ClientReference, ClientOrderNumber, SampleType, DateSampled, DateReceived, DatePublished, ReviewState, Contact, Priority, Remarks`
- `Results` (227,599 rows): `SampleID, ParentSampleID, ClientID, Client, SampleType, Category, Keyword, Analysis, Result, FormattedResult, Unit, Min, Max, WarnMin, WarnMax, MinOperator, MaxOperator, OutOfRange, Verdict, LowerDetectionLimit, UpperDetectionLimit, DetectionLimitOperand, RangeComment, Method, Instrument, Analyst, ResultCaptureDate, ReviewState, Uncertainty`
- `analysiscategories` (18 rows): `title, department, ...` — **do not trust `department`** (files Aflatoxins/Special Test under "Sampling").

**Join key (verified):** `Samples.SampleID` (e.g. `UBOT-0582-R01`) equals the existing micro `barcode` and chem `sample_id_raw`. 9,242/9,258 of 2024 micro barcodes match. Strip nothing — it is a direct match.

**Result verdicts:** chem & micro both carry `Verdict ∈ {in-range, above-max, not-evaluated}` and `OutOfRange ∈ {no, yes, NaN}`. `above-max`/`yes` = fail; `not-evaluated`/NaN = no verdict. Micro: 103,127 in-range / 12,330 above-max / 5,480 not-evaluated.

**Result value conventions:** `Result` is a string; `N.D` means not-detected; pathogen micro results use `FormattedResult` like `سلبي (NEGATIVE)` / `0`. `Min`/`Max` are the acceptance limits (strings, may be NaN).

**Dates:** `DateSampled` looks like `2020/01/12 18:30:00 GMT+3`. Parse with `pd.to_datetime(..., errors="coerce", utc=True)`, then convert to naive date via `.dt.tz_convert("Asia/Riyadh").dt.tz_localize(None)` for the `sampling_date` column (matches existing `datetime64[ms]`). Year = that date's `.year`. 7 samples have NaT dates → year bucket `unknown`, excluded from delivered year files but counted in NOTES.

**Curated section counts (verified, this map is authoritative):** results — micro 120,937 / chem 106,487 / non-analytical 175. Chem by section: food_chemistry 42,247; water_analysis 28,847; aflatoxins 13,226; pesticides 11,010; heavy_metals 8,027; honey 3,068; veterinary_drugs 50; rejected 12.

**Delivered-year chem results (section × year):**
```
section          2018  2019  2020  2021  2023
aflatoxins          0   131     0     0  1944
food_chemistry     28   251    30     0  5237
heavy_metals       20  1172     0     0     0
honey             728   576   184     1   223
pesticides        662  3605   119     0   758
water_analysis   1497  8382  2393     0  2545
```
(veterinary_drugs & rejected are tiny; emit if present, else skip the empty file.)

**Delivered-year micro results (year → result count):** 2018→2355, 2019→3500, 2020→1944, 2023→18103. (2021 micro ≈ 0.)

**Existing output schemas to match** — full column lists are embedded in Tasks 5–7. Reuse `chemistry/scripts/_common.py::write_parquet(records, path, string_cols, int_cols)` to write chem parquets with the right dtypes.

**Importable reference symbols (verified):**
- `enrich_gso.py`: `TEST_ALIAS_TO_CANONICAL` (dict), `normalise_gso_code(raw)`, `canonical_test(t)`, `load_reference() -> (codes_map, code_test_limits)`, `_norm_name_2025(s)`, `_norm_name_strict(s)`, `classify_prepared_to_P(name)`, `classify_sauce_to_G(name)`, `apply_gso_name_rules(names, canon)`.
- `categories.py`: `classify(section, raw_category, sample_name, sample_id=None) -> (canonical_ar, flag)`, `name_group(name, canonical, sample_id)`.
- `sectors.py`: `sector_for(municipality) -> (sector_name|None, flag)`.
- `_common.py`: `parse_nd_to_float(v) -> (float|None, bool)`, `parse_limit_to_float(v) -> float|None`, `parse_date(v) -> date|None`, `write_parquet(...)`.

---

## File Structure

```
Lims-data-retrived/
  LIMS_Recovery_Master.xlsx         # source (read-only)
  _raw_parquet/                     # Task 1 output: one parquet per sheet (raw strings)
  scripts/
    lib_paths.py                    # Task 1: shared path constants + venv-relative repo imports
    00_cache_sheets.py              # Task 1: xlsx → _raw_parquet (idempotent)
    01_split_departments.py         # Task 2: tag results micro/chem/nonanalytical + section
    section_map.py                  # Task 2: curated Category→(dept,section) dict + helper
    keyword_crosswalk.py            # Task 4: recovery Keyword/Analysis → chem schema result_key
    10_clean_micro.py               # Task 5: → cleaned_recovery/micro + _validation
    20_clean_chem.py                # Task 6: → cleaned_recovery/chem + _validation
    90_reconcile.py                 # Task 7: compare _validation vs existing cleaned
    tests/
      test_section_map.py           # Task 2
      test_split_departments.py     # Task 3
      test_keyword_crosswalk.py     # Task 4
      test_micro_schema.py          # Task 5
      test_chem_schema.py           # Task 6
  cleaned_recovery/
    micro/  micro_wide_<year>.parquet, micro_long_<year>.parquet   # years 2018-2023
    chem/   chem_<section>_<year>.parquet                          # years 2018-2023
  _validation/                      # micro_wide_2024.parquet etc. — reference only
  RECONCILIATION.md                 # Task 7 output
  NOTES.md                          # Task 8 output
```

---

### Task 1: Cache sheets + shared paths

**Files:**
- Create: `Lims-data-retrived/scripts/lib_paths.py`
- Create: `Lims-data-retrived/scripts/00_cache_sheets.py`
- Create: `Lims-data-retrived/scripts/tests/test_cache.py`

**Interfaces:**
- Produces: `lib_paths.REPO` (Path to repo root), `lib_paths.RECOV` (Path to `Lims-data-retrived`), `lib_paths.RAW` (Path to `_raw_parquet`), `lib_paths.CLEANED` (`cleaned_recovery`), `lib_paths.VALID` (`_validation`), `lib_paths.add_repo_scripts()` (inserts `microbiology/scripts` and `chemistry/scripts` onto `sys.path` so `import enrich_gso`, `import categories`, `import sectors`, `import _common` work). `lib_paths.raw(sheet) -> pd.DataFrame` (reads a cached sheet).
- Produces: running `00_cache_sheets.py` writes `_raw_parquet/<Sheet>.parquet` for every sheet, all columns as strings.

- [ ] **Step 1: Write `lib_paths.py`**

```python
from pathlib import Path
import sys
import pandas as pd

REPO = Path(__file__).resolve().parents[2]            # .../Data-Analysis-Muhannad
RECOV = REPO / "Lims-data-retrived"
RAW = RECOV / "_raw_parquet"
CLEANED = RECOV / "cleaned_recovery"
VALID = RECOV / "_validation"
WORKBOOK = RECOV / "LIMS_Recovery_Master.xlsx"

DELIVER_YEARS = [2018, 2019, 2020, 2021, 2023]
VALIDATE_YEARS = [2024, 2025]

def add_repo_scripts():
    for p in (REPO / "microbiology" / "scripts", REPO / "chemistry" / "scripts"):
        s = str(p)
        if s not in sys.path:
            sys.path.insert(0, s)

def raw(sheet: str) -> pd.DataFrame:
    return pd.read_parquet(RAW / f"{sheet}.parquet")
```

- [ ] **Step 2: Write the failing test `tests/test_cache.py`**

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lib_paths as P

def main():
    assert P.RAW.exists(), "run 00_cache_sheets.py first"
    s = P.raw("Samples")
    assert len(s) == 49264, f"Samples rows = {len(s)}"
    assert "SampleID" in s.columns
    r = P.raw("Results")
    assert len(r) == 227599, f"Results rows = {len(r)}"
    assert {"Category", "Keyword", "Verdict", "Min", "Max"} <= set(r.columns)
    print("test_cache OK")

if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Run it to verify it fails**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_cache.py`
Expected: FAIL (`AssertionError: run 00_cache_sheets.py first`, because `_raw_parquet` may already exist from exploration but treat as fail if counts differ).

- [ ] **Step 4: Write `00_cache_sheets.py`**

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_paths as P
import pandas as pd

def main():
    P.RAW.mkdir(parents=True, exist_ok=True)
    xl = pd.ExcelFile(P.WORKBOOK)
    for sheet in xl.sheet_names:
        df = xl.parse(sheet)
        df.columns = [str(c) for c in df.columns]
        df = df.astype("string")   # raw strings; no type coercion yet
        df.to_parquet(P.RAW / f"{sheet}.parquet")
        print(f"{sheet}: {df.shape}")
    print("DONE")

if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Run cache, then the test**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/00_cache_sheets.py && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_cache.py`
Expected: cache prints `DONE`; test prints `test_cache OK`.

- [ ] **Step 6: Add `.gitignore` entry and commit**

Append `_raw_parquet/` to `Lims-data-retrived/.gitignore` (create the file) — the cache is a derived 30 MB artifact, not source. Do the same for the large source workbook if not already ignored repo-wide (check `git status`; if the xlsx shows as untracked and is large, add `Lims-data-retrived/LIMS_Recovery_Master.xlsx` to the ignore too, but confirm with a note in NOTES.md).

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
git checkout -b lims-recovery-clean
printf '_raw_parquet/\n_validation/\n' > Lims-data-retrived/.gitignore
git add Lims-data-retrived/scripts/lib_paths.py Lims-data-retrived/scripts/00_cache_sheets.py Lims-data-retrived/scripts/tests/test_cache.py Lims-data-retrived/.gitignore
git commit -m "LIMS recovery: sheet cache + shared paths

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: Curated section map

**Files:**
- Create: `Lims-data-retrived/scripts/section_map.py`
- Create: `Lims-data-retrived/scripts/tests/test_section_map.py`

**Interfaces:**
- Produces: `section_map.SECTION_MAP` (dict: stripped Category string → `(dept, section)`), `section_map.classify_category(raw_category) -> (dept, section)` where `dept ∈ {"micro","chem","nonanalytical"}` and `section` is a string. Unknown category → raises `KeyError` (so new categories fail loudly, never silently drop).

- [ ] **Step 1: Write the failing test `tests/test_section_map.py`**

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import section_map as S

def main():
    assert S.classify_category("السموم الفطرية (Aflatoxins)") == ("chem", "aflatoxins")
    assert S.classify_category("ميكروبيولوجي الأغذية (Food Microbiology)  ") == ("micro", "food_micro")
    assert S.classify_category(" الأدوية البيطرية ( Veterinary Drugs )") == ("chem", "veterinary_drugs")
    assert S.classify_category("الفحوصات الخاصة (Special Test)") == ("nonanalytical", "special_test")
    # all three pesticide locales collapse to one section
    for c in ["المبيدات (Pesticides /GSO) ", "المبيدات (Pesticides /UK) ", "المبيدات (Pesticides /EU) "]:
        assert S.classify_category(c) == ("chem", "pesticides"), c
    try:
        S.classify_category("totally unknown category")
        raise SystemExit("expected KeyError")
    except KeyError:
        pass
    print("test_section_map OK")

if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_section_map.py`
Expected: FAIL (`ModuleNotFoundError: No module named 'section_map'`).

- [ ] **Step 3: Write `section_map.py`** (strings copied verbatim — do not retype Arabic by hand; these are the exact DB values)

```python
# Curated Category -> (department, section). The DB's analysiscategories.department
# column is WRONG (files Aflatoxins and Special Test under "Sampling"), so we map
# explicitly. Keys are the Category string .strip()'d.
SECTION_MAP = {
    "ميكروبيولوجي الأغذية (Food Microbiology)": ("micro", "food_micro"),
    "ميكروبيولوجي المياه (Water Microbiology)": ("micro", "water_micro"),
    "SWABS (المسحات)": ("micro", "swabs"),
    "عينة مايكروبايولوجي مرفوضة": ("micro", "rejected"),
    "micro tril": ("micro", "food_micro"),
    "كيمياء الأغذية (Food Chemistry)": ("chem", "food_chemistry"),
    "كيمياء المياه (Water Chemistry / GSO,WHO)": ("chem", "water_analysis"),
    "تحليل العسل (Honey Analysis / GSO)": ("chem", "honey"),
    "المبيدات (Pesticides /GSO)": ("chem", "pesticides"),
    "المبيدات (Pesticides /UK)": ("chem", "pesticides"),
    "المبيدات (Pesticides /EU)": ("chem", "pesticides"),
    "المعادن الثقيلة (Heavy Metals)": ("chem", "heavy_metals"),
    "السموم الفطرية (Aflatoxins)": ("chem", "aflatoxins"),
    "الأدوية البيطرية ( Veterinary Drugs )": ("chem", "veterinary_drugs"),
    "عينه كيمياء مرفوضة": ("chem", "rejected"),
    "الفحوصات الخاصة (Special Test)": ("nonanalytical", "special_test"),
    "عينة مرفوضة": ("nonanalytical", "rejected_generic"),
    "لم يتم استقبال العينة": ("nonanalytical", "not_received"),
}

def classify_category(raw_category):
    key = ("" if raw_category is None else str(raw_category)).strip()
    return SECTION_MAP[key]  # KeyError on unknown — intentional
```

If a `KeyError` ever fires in later tasks, STOP and report the unmapped category — do not add a silent fallback.

- [ ] **Step 4: Run to verify it passes**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_section_map.py`
Expected: `test_section_map OK`.

- [ ] **Step 5: Commit**

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
git add Lims-data-retrived/scripts/section_map.py Lims-data-retrived/scripts/tests/test_section_map.py
git commit -m "LIMS recovery: curated category->section map

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: Department split

**Files:**
- Create: `Lims-data-retrived/scripts/01_split_departments.py`
- Create: `Lims-data-retrived/scripts/tests/test_split_departments.py`

**Interfaces:**
- Consumes: `lib_paths`, `section_map`, cached `Results`/`Samples`.
- Produces: `split_departments.load_split() -> pd.DataFrame` — the `Results` sheet with added columns `dept` (str), `section` (str), and a joined `year` (Int64, from `Samples.DateSampled`) and `review_state` (from `Results.ReviewState`). Also writes `_raw_parquet/_results_split.parquet` when run as `__main__`. Row count equals 227,599; no row dropped.

- [ ] **Step 1: Write the failing test `tests/test_split_departments.py`**

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import importlib
split = importlib.import_module("01_split_departments")

def main():
    df = split.load_split()
    assert len(df) == 227599, len(df)
    vc = df["dept"].value_counts().to_dict()
    assert vc.get("micro") == 120937, vc
    assert vc.get("chem") == 106487, vc
    assert vc.get("nonanalytical") == 175, vc
    sec = df[df.dept == "chem"]["section"].value_counts().to_dict()
    assert sec.get("aflatoxins") == 13226, sec
    assert sec.get("food_chemistry") == 42247, sec
    assert sec.get("pesticides") == 11010, sec
    # year present and typed
    assert str(df["year"].dtype) == "Int64"
    print("test_split_departments OK")

if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_split_departments.py`
Expected: FAIL (module not found).

- [ ] **Step 3: Write `01_split_departments.py`**

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_paths as P
import section_map as SM
import pandas as pd

def _sample_year() -> pd.Series:
    s = P.raw("Samples")[["SampleID", "DateSampled"]].copy()
    dt = pd.to_datetime(s["DateSampled"], errors="coerce", utc=True)
    s["year"] = dt.dt.tz_convert("Asia/Riyadh").dt.year.astype("Int64")
    return s.set_index("SampleID")["year"]

def load_split() -> pd.DataFrame:
    r = P.raw("Results").copy()
    ds = r["Category"].map(SM.classify_category)      # Series of (dept, section) tuples
    r["dept"] = ds.map(lambda t: t[0])
    r["section"] = ds.map(lambda t: t[1])
    r["review_state"] = r["ReviewState"]
    yr = _sample_year()
    r["year"] = r["SampleID"].map(yr).astype("Int64")
    return r

def main():
    df = load_split()
    df.to_parquet(P.RAW / "_results_split.parquet")
    print("dept counts:\n", df["dept"].value_counts())
    print("rows:", len(df))

if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run the split, then the test**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/01_split_departments.py && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_split_departments.py`
Expected: counts print; test prints `test_split_departments OK`.

- [ ] **Step 5: Commit**

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
git add Lims-data-retrived/scripts/01_split_departments.py Lims-data-retrived/scripts/tests/test_split_departments.py
git commit -m "LIMS recovery: result-level department split

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 4: Chemistry keyword crosswalk

The recovery `Results` is LONG (one row per analyte, identified by `Keyword` e.g. `AS`, `Pb`, and bilingual `Analysis`). The existing chem schemas (`chemistry/schemas/chem_<section>.yaml`) define `tests:` with `result_key`s like `arsenic`, `lead`. This task builds the mapping `(section, Keyword/Analysis) → result_key` so the chem transformer (Task 6) can pivot long→wide.

**Files:**
- Create: `Lims-data-retrived/scripts/keyword_crosswalk.py`
- Create: `Lims-data-retrived/scripts/tests/test_keyword_crosswalk.py`
- Create: `Lims-data-retrived/scripts/crosswalk_report.py` (a helper to list unmapped analytes)

**Interfaces:**
- Consumes: `lib_paths`, split results, `chemistry/schemas/chem_<section>.yaml`.
- Produces: `keyword_crosswalk.CROSSWALK` (dict: `section -> {normalized_analyte_token: result_key}`), `keyword_crosswalk.result_key_for(section, keyword, analysis) -> str|None` (None = unmapped, record a flag, keep raw value), `keyword_crosswalk.coverage(section) -> (mapped_rows, total_rows, unmapped_tokens:list)`.

- [ ] **Step 1: Inspect the real analytes per section (exploration, not committed)**

Run this to see what you must map (prints distinct Keyword/Analysis per chem section):

```bash
cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python - <<'PY'
import sys; sys.path.insert(0, "Lims-data-retrived/scripts")
import lib_paths as P
import pandas as pd
df = pd.read_parquet(P.RAW / "_results_split.parquet")   # produced by Task 3
for sec in ["heavy_metals","aflatoxins","honey","water_analysis","pesticides","food_chemistry","veterinary_drugs"]:
    d = df[(df.dept=="chem") & (df.section==sec)]
    print(f"\n### {sec}: {len(d)} rows, {d['Keyword'].nunique()} keywords")
    print(d.groupby(["Keyword","Analysis"]).size().sort_values(ascending=False).head(40).to_string())
PY
```

Use the output to author the crosswalk dicts. For each section, open the matching `chemistry/schemas/chem_<section>.yaml` and read its `tests:` list — map each recovery `Keyword` (or `Analysis` when `Keyword` is ambiguous/blank) to the schema's `result:` key. `pesticides` is special: it has no fixed analyte columns — every analyte row becomes a `pesticide_name` long row, so its crosswalk only needs to recognise the section, not per-analyte keys.

- [ ] **Step 2: Write the failing test `tests/test_keyword_crosswalk.py`**

The exact assertions below encode the analyte identities you must verify against the YAML `tests:` keys. (Arsenic=`AS`→`arsenic`, Lead=`Pb`→`lead`, Copper=`Cu`→`copper` are confirmed from the data sample; fill the rest from Step 1.)

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import keyword_crosswalk as X

def main():
    assert X.result_key_for("heavy_metals", "AS", "الزرنيخ (Arsenic)") == "arsenic"
    assert X.result_key_for("heavy_metals", "Pb", "الرصاص (Lead)") == "lead"
    assert X.result_key_for("heavy_metals", "Cu", "النحاس (Copper)") == "copper"
    assert X.result_key_for("heavy_metals", "Zn", "الزنك (Zinc)") == "zinc"
    assert X.result_key_for("heavy_metals", "Fe", "الحديد (Iron)") == "iron"
    # aflatoxins total has a limit
    assert X.result_key_for("aflatoxins", "total", "الإجمالي") in ("total_ppb", "total")
    # coverage: every heavy_metals row must map (fail loudly if the YAML missed an analyte)
    mapped, total, unmapped = X.coverage("heavy_metals")
    assert not unmapped, f"unmapped heavy_metals analytes: {unmapped}"
    print("test_keyword_crosswalk OK")

if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Run to verify it fails**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_keyword_crosswalk.py`
Expected: FAIL (module not found).

- [ ] **Step 4: Write `keyword_crosswalk.py`**

Structure (fill the per-section dicts from Step 1; the `heavy_metals` entries below are the confirmed ones — complete all 21+ metals by reading `chem_heavy_metals.yaml::tests`):

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_paths as P
import pandas as pd

def _norm(tok):
    return ("" if tok is None else str(tok)).strip().lower()

# section -> { normalized Keyword : result_key }. Keyword is the stable code.
CROSSWALK = {
    "heavy_metals": {
        "as": "arsenic", "pb": "lead", "cu": "copper", "zn": "zinc", "fe": "iron",
        "ba": "barium", "cd": "cadmium", "hg": "mercury", "ni": "nickel",
        # ... COMPLETE from chem_heavy_metals.yaml tests: (silver, aluminum,
        # beryllium, cobalt, chromium, cesium, manganese, rubidium, selenium,
        # strontium, uranium, vanadium, calcium, potassium, magnesium, sodium)
    },
    "aflatoxins": {
        # map b1/b2/g1/g2/total keywords -> b1_ppb, b2_ppb, g1_ppb, g2_ppb, total_ppb
    },
    "honey": {
        # glucose, fructose, glucose_plus_fructose, sucrose, maltose, hmf,
        # concentration, moisture, acidity
    },
    "water_analysis": {
        # temperature, ph, ec, tds, do, turbidity, free_chlorine, total_chlorine,
        # total_hardness, total_alkalinity, fluoride, chloride, nitrate, nitrite, sulphate
    },
    "food_chemistry": {
        # moisture, ash, concentration, refractive_index, acidity, rancidity, ph,
        # peroxide, acid_number, fat, total_solids, total_solids_nonfat, + sensory_* (string)
    },
    # pesticides & veterinary_drugs handled as long-format; no per-analyte map needed
}

def result_key_for(section, keyword, analysis=None):
    d = CROSSWALK.get(section, {})
    k = _norm(keyword)
    if k in d:
        return d[k]
    # fallback: try matching the English inside Analysis parens, normalized
    return None

def coverage(section):
    df = pd.read_parquet(P.RAW / "_results_split.parquet")
    d = df[(df.dept == "chem") & (df.section == section)]
    keys = d["Keyword"].fillna("").map(_norm)
    mapped_mask = keys.isin(set(CROSSWALK.get(section, {})))
    unmapped = sorted(set(zip(d.loc[~mapped_mask, "Keyword"],
                              d.loc[~mapped_mask, "Analysis"])))
    return int(mapped_mask.sum()), len(d), unmapped
```

`crosswalk_report.py` is a tiny script that prints `coverage(section)` for each section so you can iterate until `unmapped` is empty for the fixed-panel sections (heavy_metals, aflatoxins, honey, water_analysis, food_chemistry). Sensory/string analytes in food_chemistry map to `sensory_*_text` keys.

- [ ] **Step 5: Iterate until the test passes**

Run `crosswalk_report.py`, add any missing analytes to `CROSSWALK`, re-run until:
Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_keyword_crosswalk.py`
Expected: `test_keyword_crosswalk OK`.

- [ ] **Step 6: Commit**

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
git add Lims-data-retrived/scripts/keyword_crosswalk.py Lims-data-retrived/scripts/crosswalk_report.py Lims-data-retrived/scripts/tests/test_keyword_crosswalk.py
git commit -m "LIMS recovery: chem keyword->schema crosswalk

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 5: Microbiology transformer

**Files:**
- Create: `Lims-data-retrived/scripts/10_clean_micro.py`
- Create: `Lims-data-retrived/scripts/tests/test_micro_schema.py`

**Interfaces:**
- Consumes: `lib_paths`, split results (`dept=="micro"`), cached `Samples`, `enrich_gso` symbols.
- Produces: `clean_micro.build_year(year) -> (wide_df, long_df)` and, when run as `__main__`, writes `micro_long_<year>.parquet` + `micro_wide_<year>.parquet` to `cleaned_recovery/micro/` for `DELIVER_YEARS` and to `_validation/` for `VALIDATE_YEARS`.

**Target WIDE columns** (exact order & dtype — match `microbiology/cleaned/data2024.parquet`):
`source_file(string), row_excel(int32), sampling_date(datetime64[ms]), year_month(string), iso_year_week(string), quarter(Int8), day_of_week(Int8), sample_id(string), sample_id_raw(string), sample_name(string), category_canonical(string), category_en(string), category_raw(string), sample_type(string), facility_name(string), facility_chain(string), facility_branch(string), facility_name_raw(string), municipality(string), municipality_type(string), municipality_raw(string), is_valid(boolean), is_failure(boolean), invalid_tests_raw(string), invalid_tests(object/list), n_failed_tests(int32), m_s_no(Int64), s_no_first(Int64), gso_code(string), barcode(string), final_report_raw(string), final_report_code(string), data_quality_flags(string), year(int64), failed_pathogens(object/list), failed_indicators(object/list), severity_tier(string), has_pathogen_failure(boolean), chain_invalid_count_90d(int32), is_repeat_offender_90d(boolean), sector(string), gso_code_canonical(string), gso_code_rule_applied(string), gso_product_name_en(string), gso_product_name_ar(string), gso_category_letter(string), gso_category_name_en(string), gso_sub_products_ar(string), gso_panel_complete(boolean), gso_lab_vs_gso_disagree(boolean), gso_tests_missing(string)` + one appended column `review_state(string)`.

**Target LONG columns** (match `data2024_long.parquet`): `source_file, month_folder, sheet_date, row_excel, barcode, m_s_no, s_no, gso_code, sample_name, restaurant_name, test, limit_raw, limit_numeric, result_raw, result_numeric, validity, final_report_raw, final_report_code, conc_10_1..4, confirm_vitek, confirm_vidas, confirm_rt_pcr, data_quality_flags, year, gso_code_canonical, gso_product_name_en, gso_category_letter, gso_category_name_en, test_canonical, gso_limit_numeric, gso_limit_raw, gso_zero_tolerance, validity_vs_gso_limit, gso_tests_missing, gso_panel_complete` + `review_state`.

**Derivation rules (apply exactly):**
- **Source mapping:** `barcode = SampleID`; `sample_name = Samples.SampleType` (product) — NOTE recovery has no restaurant/facility, so `restaurant_name`, `facility_*`, `municipality*`, `category_*`, `sample_type`, `sector`, `m_s_no`, `s_no`, `final_report_*`, `conc_10_*`, `confirm_*` are all **null** (present for schema parity). `source_file = "LIMS_Recovery_Master.xlsx"`; `row_excel` = the row's position; `sample_id = SampleID` (no monthly-file scoping exists here); `sample_id_raw = SampleID`.
- **Long rows:** one per micro result row. `test = Analysis`; `test_canonical = enrich_gso.canonical_test(Analysis)` (fallback: raw + flag `test_not_canonical`). `result_raw = Result`; `result_numeric = parse to float, N.D/negative→0.0, non-numeric→NaN`. `limit_raw = Max`; `limit_numeric = float(Max)` when numeric. `validity = {in-range:True, above-max:False, not-evaluated:None}` from `Verdict`.
- **Wide aggregation (groupby SampleID):** `is_failure = any(validity is False)`; `is_valid = (not is_failure)` unless ALL tests are None → `is_valid=None, is_failure=None`. `invalid_tests = [test_canonical for failing rows]`; `invalid_tests_raw = "|".join(...)` or `"لا يوجد"` sentinel when none. `n_failed_tests = len(invalid_tests)`.
- **Pathogen classification:** load pathogen/indicator lists from `microbiology/schemas/lab_data_2025_v1.yaml` key `test_classification`. `failed_pathogens`/`failed_indicators` = failing canonical tests in each set; `has_pathogen_failure = bool(failed_pathogens)`; `severity_tier ∈ {none, indicator_only, pathogen, multi_pathogen}` (none=no fail; indicator_only=only indicators; pathogen=1 pathogen; multi_pathogen=≥2).
- **GSO:** `gso_code` is null in source. Assign `gso_code_canonical` by product name: `codes_map, code_test_limits = enrich_gso.load_reference()`; build the Tier-1 name→code map by reading `microbiology/cleaned/data2024_long.parquet` (`sample_name`→`gso_code_canonical`, keep only names with a single unambiguous code) and look up `_norm_name_2025(SampleType)`; then apply `apply_gso_name_rules`. Unresolved → null + flag `gso_code_unassigned`. Look up product/category names from `codes_map`. `gso_panel_complete`/`gso_tests_missing` via required-tests vs tests-run per sample. `validity_vs_gso_limit` (long) per existing enrich_long logic using `code_test_limits`. `chain_invalid_count_90d=0`, `is_repeat_offender_90d=False` (no facility data → not computable; set defaults + note).
- **Time dims:** from `sampling_date` (see Global Constraints date rule): `year_month=YYYY-MM`, `iso_year_week=YYYY-Www`, `quarter=1..4 (Int8)`, `day_of_week=0..6 Monday=0 (Int8)`.

- [ ] **Step 1: Write the failing test `tests/test_micro_schema.py`**

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import importlib, pandas as pd
clean = importlib.import_module("10_clean_micro")
EXIST = pd.read_parquet(os.path.join(os.path.dirname(__file__),
        "../../../microbiology/cleaned/data2024.parquet"))

def main():
    wide, long = clean.build_year(2023)   # a delivered year with plenty of micro rows
    # schema parity: every existing wide column present with same dtype (ignore appended review_state)
    for c in EXIST.columns:
        assert c in wide.columns, f"missing wide column {c}"
        assert str(wide[c].dtype) == str(EXIST[c].dtype), f"{c}: {wide[c].dtype} vs {EXIST[c].dtype}"
    assert "review_state" in wide.columns
    # one wide row per micro sample in 2023
    assert wide["barcode"].is_unique, "wide must be one row per sample"
    # failure logic sanity: above-max rows produce is_failure True somewhere
    assert wide["is_failure"].fillna(False).any()
    # long result_numeric numeric dtype
    assert str(long["result_numeric"].dtype) == "Float64"
    print("test_micro_schema OK rows:", len(wide), len(long))

if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_micro_schema.py`
Expected: FAIL (module not found).

- [ ] **Step 3: Implement `10_clean_micro.py`**

Build `build_year(year)` per the derivation rules above. Use `lib_paths.add_repo_scripts()` then `import enrich_gso`. Read split results filtered to `dept=="micro"` and `year==year`. Produce long first, aggregate to wide. Enforce exact column order & dtypes by constructing the DataFrame with an explicit column list and `.astype({...})`; for list columns (`invalid_tests`, `failed_pathogens`, `failed_indicators`) keep Python lists (object dtype). `main()` loops `DELIVER_YEARS` → `cleaned_recovery/micro/`, `VALIDATE_YEARS` → `_validation/`.

Keep the file focused: a `_build_long`, a `_aggregate_wide`, a `_enrich_gso`, a `_write`. If it grows past ~400 lines, split GSO assignment into `micro_gso.py`.

- [ ] **Step 4: Run the test**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_micro_schema.py`
Expected: `test_micro_schema OK rows: ...`.

- [ ] **Step 5: Generate all micro outputs**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/10_clean_micro.py`
Expected: writes `micro_wide_{2018,2019,2020,2021,2023}.parquet` + long to `cleaned_recovery/micro/`, and 2024/2025 to `_validation/`. (2021 micro may be empty → skip writing an empty-year file but log it.)

- [ ] **Step 6: Commit**

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
git add Lims-data-retrived/scripts/10_clean_micro.py Lims-data-retrived/scripts/tests/test_micro_schema.py
git commit -m "LIMS recovery: microbiology transformer

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 6: Chemistry transformer

**Files:**
- Create: `Lims-data-retrived/scripts/20_clean_chem.py`
- Create: `Lims-data-retrived/scripts/tests/test_chem_schema.py`

**Interfaces:**
- Consumes: `lib_paths`, split results (`dept=="chem"`), cached `Samples`, `keyword_crosswalk`, `categories`, `sectors`, `_common`.
- Produces: `clean_chem.build_section_year(section, year) -> pd.DataFrame` and, when run as `__main__`, writes `chem_<section>_<year>.parquet` to `cleaned_recovery/chem/` (DELIVER_YEARS) and `_validation/` (VALIDATE_YEARS), for every (section, year) with ≥1 row.

**Target columns per section:** match the existing `chemistry/cleaned/chem_<section>_2024.parquet` exactly (full lists embedded below), + appended `review_state(string)`. Use `_common.write_parquet` for dtype handling.

<details><summary>Per-section column lists (match verbatim)</summary>

- **Universal prefix (all sections):** `source_file, year, sheet_name, sheet_year_month, sampling_date, receiving_date, testing_date, sample_id_raw, sample_id, sample_name, sample_category, facility_name, district_name, street_name, municipality, license_number, analysis_section, validity_raw, is_valid, invalid_test, sample_notes, testing_notes`
- **Universal suffix (non-pesticide):** `n_failed_tests_derived, failed_tests_derived, validity_status, sample_category_canonical, category_flag, sample_name_group, sector, sector_flag` (+ `sample_code` where the existing file has it: heavy_metals, honey, jam, pesticides)
- **heavy_metals:** prefix + for each of {silver, aluminum, arsenic, barium, beryllium, cadmium, cobalt, chromium, cesium, copper, iron, manganese, nickel, lead, rubidium, selenium, strontium, uranium, mercury, vanadium, zinc, calcium, potassium, magnesium, sodium}: `<m>_value, <m>_nd, <m>_limit_value` + suffix + `sample_code`
- **aflatoxins:** prefix + `total_ppb_value, total_ppb_nd, limit_ppb_value, g2_ppb_value, g2_ppb_nd, g1_ppb_value, g1_ppb_nd, b2_ppb_value, b2_ppb_nd, b1_ppb_value, b1_ppb_nd` + suffix
- **honey:** prefix + `glucose_value, glucose_nd, fructose_value, fructose_nd, glucose_plus_fructose_value, glucose_plus_fructose_nd, glucose_plus_fructose_limit_value, sucrose_value, sucrose_nd, sucrose_limit_value, maltose_value, maltose_nd, hmf_value, hmf_nd, hmf_limit_value, concentration_value, concentration_nd, concentration_limit_value, moisture_value, moisture_nd, moisture_limit_value, acidity_value, acidity_nd, acidity_limit_value, sensory_text` + suffix + `sample_code`
- **water_analysis:** prefix + for each of {temperature, ph, ec, tds, do, turbidity, free_chlorine, total_chlorine, total_hardness, total_alkalinity, fluoride, chloride, nitrate, nitrite, sulphate}: `<t>_value, <t>_nd` (water has NO inline `_limit_value`) + suffix
- **food_chemistry:** prefix + for each of {moisture, ash, concentration, refractive_index, acidity, rancidity, ph, peroxide}: `<t>_value, <t>_nd, <t>_limit_value`; plus `acid_number_value, acid_number_nd, fat_value, fat_nd, total_solids_value, total_solids_nd, total_solids_nonfat_value, total_solids_nonfat_nd, sensory_texture_text, sensory_color_text, sensory_smell_text, sensory_taste_text` + suffix
- **pesticides (LONG):** prefix + `pesticide_name, concentration_ppm, concentration_is_nd, limit_ppm, exceeds_limit, specification, analyzer, num_pesticides` + `validity_status, sample_category_canonical, category_flag, sample_name_group, sector, sector_flag, sample_code`
- **veterinary_drugs:** new section — reuse the hormones_antibiotics schema shape (prefix + one `<drug>_value/_nd/_limit_value` triple per analyte found + suffix). If analyte count is small/irregular, emit prefix + a long `analyte_name, concentration_value, concentration_nd, limit_value, exceeds_limit` + suffix and document the choice in NOTES.md.

</details>

**Derivation rules:**
- **Rows:** group chem split results by SampleID within (section, year). Join sample metadata from `Samples`: `sample_id = sample_id_raw = SampleID`, `sample_name = SampleType`, `sample_category = SampleType` (raw), dates from `DateSampled`/`DateReceived`/`ResultCaptureDate`. `facility_name, district_name, street_name, municipality, license_number` = **null** (absent in recovery). `source_file = "LIMS_Recovery_Master.xlsx"`, `analysis_section = section`.
- **Per-analyte pivot (fixed-panel sections):** for each result row, `rk = keyword_crosswalk.result_key_for(section, Keyword, Analysis)`; `<rk>_value, <rk>_nd = _common.parse_nd_to_float(Result)`; `<rk>_limit_value = _common.parse_limit_to_float(Max)` (sections that have `_limit_value` columns). Unmapped analyte → record in `data_quality_flags`-style note, skip the cell (do not crash).
- **Validity:** `is_valid` primary from `Verdict`: any `above-max` in the sample → `is_valid=False`; all `in-range` (≥1 evaluated) → `True`; all `not-evaluated` → `None`. `validity_raw` = a joined summary of `Verdict`s. `failed_tests_derived` = `|`-joined `result_key`s whose `Verdict=="above-max"`; `n_failed_tests_derived = count`. `validity_status` enum: True→"valid", False→"invalid", None→"no_limit" if no evaluated tests else "unknown"; rejected review_state/categories → "rejected".
- **Pesticides long:** one row per (SampleID, analyte). `pesticide_name = Analysis`; `concentration_ppm, concentration_is_nd = parse_nd_to_float(Result)`; `limit_ppm = parse_limit_to_float(Max)`; `exceeds_limit = (Verdict=="above-max")` (fallback numeric compare when Verdict null). `num_pesticides` = analyte count per sample.
- **Category/sector:** `sample_category_canonical, category_flag = categories.classify(section, sample_category, sample_name, sample_id)`; `sample_name_group = categories.name_group(sample_name, sample_category_canonical, sample_id)`; `sector, sector_flag = sectors.sector_for(municipality)` → will be None/unmapped since municipality is null; that's expected.
- **Keep all records** (no `أخرى`/beverage drops in this phase, unlike the production cleaner — reconciliation needs the full set). Add `review_state`.

- [ ] **Step 1: Write the failing test `tests/test_chem_schema.py`**

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import importlib, pandas as pd
clean = importlib.import_module("20_clean_chem")
BASE = os.path.join(os.path.dirname(__file__), "../../../chemistry/cleaned")

def cols(section):
    return list(pd.read_parquet(f"{BASE}/chem_{section}_2024.parquet").columns)

def main():
    # heavy_metals 2019 has 1172 rows — a solid delivered-year section
    df = clean.build_section_year("heavy_metals", 2019)
    want = cols("heavy_metals")
    for c in want:
        assert c in df.columns, f"missing column {c}"
    assert "review_state" in df.columns
    # value/nd/limit triple populated for arsenic somewhere
    assert df["arsenic_value"].notna().any()
    # pesticides long: one row per (sample, pesticide)
    pes = clean.build_section_year("pesticides", 2019)
    assert "pesticide_name" in pes.columns and "exceeds_limit" in pes.columns
    assert len(pes) >= pes["sample_id"].nunique()
    print("test_chem_schema OK")

if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_chem_schema.py`
Expected: FAIL (module not found).

- [ ] **Step 3: Implement `20_clean_chem.py`**

Implement `build_section_year(section, year)` per rules. Factor helpers: `_pivot_panel(df_sample, section)`, `_pesticides_long(df_sample)`, `_derive_validity(df_sample)`. Use `_common.write_parquet(records, path, string_cols, int_cols)` to get dtypes right. `main()` iterates sections × (DELIVER_YEARS→cleaned_recovery/chem, VALIDATE_YEARS→_validation), skipping empty (section, year) pairs. If the file exceeds ~450 lines, split the panel-pivot into `chem_panels.py`.

- [ ] **Step 4: Run the test**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_chem_schema.py`
Expected: `test_chem_schema OK`.

- [ ] **Step 5: Generate all chem outputs**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/20_clean_chem.py`
Expected: writes `chem_<section>_<year>.parquet` for present (section,year) in delivered years + 2024/2025 to `_validation/`. Print a per-file row count table.

- [ ] **Step 6: Commit**

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
git add Lims-data-retrived/scripts/20_clean_chem.py Lims-data-retrived/scripts/tests/test_chem_schema.py
git commit -m "LIMS recovery: chemistry transformer

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 7: Reconciliation (confidence gate)

**Files:**
- Create: `Lims-data-retrived/scripts/90_reconcile.py`
- Create: `Lims-data-retrived/RECONCILIATION.md` (generated)

**Interfaces:**
- Consumes: `_validation/` outputs (2024/2025) + existing `microbiology/cleaned/` and `chemistry/cleaned/`.
- Produces: `RECONCILIATION.md` with the tables below; exits non-zero (prints `GATE: FAIL`) if agreement is under threshold so the executor notices.

**Checks (on shared SampleIDs only; recovery `barcode`/`sample_id_raw` = existing `barcode`/`sample_id_raw`):**
1. **Coverage:** % of existing 2024/2025 micro `barcode`s and chem `sample_id_raw`s found in the recovery; list up to 50 missing.
2. **Micro validity agreement:** on shared samples, agreement rate of `is_valid` and of `is_failure` between `_validation/micro_wide_<year>` and existing `data<year>`. Target ≥95%. Table of disagreement counts.
3. **Micro GSO agreement:** `gso_code_canonical` and `gso_category_letter` agreement on shared samples. Target ≥90%.
4. **Chem validity agreement:** per section, `is_valid` agreement on shared `sample_id` for 2024. Target ≥95%.
5. **Counts:** per-year/section row counts recovery(`_validation`) vs existing.

- [ ] **Step 1: Write `90_reconcile.py`** producing the markdown report and a final `GATE: PASS/FAIL` line based on the thresholds. (No separate unit test — the report IS the artifact; it must run clean and the gate line must reflect the thresholds.)

- [ ] **Step 2: Run it**

Run: `cd /home/lab/storage/Data-Analysis-Muhannad && ./microbiology/.venv/bin/python Lims-data-retrived/scripts/90_reconcile.py`
Expected: writes `Lims-data-retrived/RECONCILIATION.md`; prints the gate line.

- [ ] **Step 3: Triage**

If `GATE: FAIL`, do NOT patch numbers to pass. Investigate the top disagreements (dump a few example SampleIDs with both sources' values), determine whether it's a transformer bug (fix the relevant task) or a genuine source difference (document in RECONCILIATION.md under "Known differences"). Re-run. Only proceed when either the gate passes or every residual disagreement is explained in writing.

- [ ] **Step 4: Commit**

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
git add Lims-data-retrived/scripts/90_reconcile.py Lims-data-retrived/RECONCILIATION.md
git commit -m "LIMS recovery: reconciliation report + gate

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 8: NOTES + reproducibility check

**Files:**
- Create: `Lims-data-retrived/NOTES.md`

- [ ] **Step 1: Write `NOTES.md`** documenting: delivered vs validation years; the curated-map rationale (DB `department` wrong for Aflatoxins); counts per output file; the three accepted limitations (null chem location/sector; partial GSO coverage; verdict-based failure derivation); any unmapped analytes or categories encountered; the veterinary_drugs schema decision; 7 NaT-date samples and the 175 non-analytical rows excluded; and the exact commands to regenerate everything (`00`→`01`→`10`→`20`→`90`).

- [ ] **Step 2: Reproducibility check**

Re-run `10_clean_micro.py` and `20_clean_chem.py` a second time and confirm the parquet files are byte-identical to the first run:

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
md5sum Lims-data-retrived/cleaned_recovery/micro/*.parquet Lims-data-retrived/cleaned_recovery/chem/*.parquet > /tmp/recov_sums_1.txt
./microbiology/.venv/bin/python Lims-data-retrived/scripts/10_clean_micro.py
./microbiology/.venv/bin/python Lims-data-retrived/scripts/20_clean_chem.py
md5sum Lims-data-retrived/cleaned_recovery/micro/*.parquet Lims-data-retrived/cleaned_recovery/chem/*.parquet > /tmp/recov_sums_2.txt
diff /tmp/recov_sums_1.txt /tmp/recov_sums_2.txt && echo "REPRODUCIBLE" || echo "NON-DETERMINISTIC — fix sort order"
```
Expected: `REPRODUCIBLE`. If not, find the nondeterministic ordering (sort by SampleID before writing) and fix.

- [ ] **Step 3: Commit**

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
git add Lims-data-retrived/NOTES.md
git commit -m "LIMS recovery: notes + reproducibility verified

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

## Final deliverables checklist

- [ ] `cleaned_recovery/micro/micro_{wide,long}_<year>.parquet` for 2018, 2019, 2020, 2023 (2021 if non-empty)
- [ ] `cleaned_recovery/chem/chem_<section>_<year>.parquet` for present (section, year) in 2018–2023
- [ ] `_validation/` 2024+2025 outputs (not delivered, used by reconciliation)
- [ ] `RECONCILIATION.md` with gate PASS or every disagreement explained
- [ ] `NOTES.md`
- [ ] All `tests/*.py` pass
- [ ] Outputs reproducible (byte-identical on re-run)
- [ ] Existing `microbiology/cleaned/` and `chemistry/cleaned/` untouched

## Out of scope (Phase 2 — do NOT do here)

Appending recovery rows into the live `microbiology/cleaned/` and `chemistry/cleaned/`, and wiring dashboards to the new years. That is a separate plan requiring its own approval (spec §9).
