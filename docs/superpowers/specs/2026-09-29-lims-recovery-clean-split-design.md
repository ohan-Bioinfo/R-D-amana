# LIMS Recovery — Clean & Split Design

**Date:** 2026-09-29
**Author:** Muhannad + Claude
**Status:** Draft for review
**Scope of this spec:** Phase 1 only — explore, clean, split, and reconcile the
recovered SENAITE LIMS database *inside* `Lims-data-retrived/`. The merge into the
live cleaned datasets (Phase 2) is described at a high level but is **out of scope for
implementation here** and requires its own approval.

---

## 1. Background

`Lims-data-retrived/LIMS_Recovery_Master.xlsx` (29 MB) is a full dump of the live
SENAITE LIMS database (`Data.fs`, SENAITE 2.7.0) — the authoritative source, not
another monthly export. It contains 37 sheets: transactional data (`Samples`,
`Results`, `Specifications`, `Sample_Specs`, QC) plus SENAITE setup/reference tables
(`analysiscategories`, `departments`, `analysisservices`, `methods`, `instruments`,
etc.).

**Totals (from the workbook Overview):**

| Metric | Count |
|---|---|
| Samples | 49,264 |
| Analysis results | 227,599 |
| Results evaluated vs spec | 156,593 |
| Results out of range | 15,330 |
| Specification limit rows | 4,234 |
| Report PDFs indexed | 43,882 |
| Coverage (DateSampled) | **2018-01-16 → 2026-03-04** |

The current cleaned data (`microbiology/cleaned/`, `chemistry/cleaned/`) covers only
**2024 + 2025**, derived from monthly Excel exports. The recovery therefore extends
coverage by five years (2018, 2019, 2020, 2023, 2026) and provides an authoritative
re-derivation of 2024/2025.

### 1.1 Decisions already made (user, 2026-09-28 / refined 2026-09-29)

1. **Year scope — deliverables:** produce cleaned output **only for the years not already
   cleaned: 2018, 2019, 2020, 2021, 2023** (2021 has 1 sample). 2024, 2025, 2026 are
   considered already done and are **not delivered**.
2. **Validation reference:** 2024 & 2025 ARE still run through the new transformer, but
   **only as a hidden reconciliation reference** (they are the only overlap with known-good
   clean data); their outputs are not shipped.
3. **Merge intent:** **gap-fill / append only** — keep current clean data, add records
   not already present. (Phase 2.)
4. **Target schema:** **match the existing cleaned schema** so dashboards work
   unchanged.
5. **Record filter:** **keep all records**, add a status column (`review_state`);
   nothing dropped for being cancelled/invalid/in-progress.

---

## 2. Key findings from exploration

### 2.1 Exact join key exists (de-risks Phase 2)
The recovery `Samples.SampleID` (e.g. `UBOT-0582-R01`) is the **same value** stored as
`barcode` in micro cleaned and `sample_id_raw` in chem cleaned. Verified: **9,242 /
9,258** existing 2024 micro barcodes match a recovery SampleID exactly. Phase 2 gap-fill
can therefore use an **exact key match** (no fuzzy matching): a recovered sample is
"already present" iff its `SampleID` is in the target dataset's barcode/sample_id_raw set.

### 2.2 Department split is result-level and authoritative
Each `Results` row has a `Category`; `analysiscategories.department` maps each category
to `Microbiology` / `Chemistry` / `Sampling`. Result counts: **micro 120,937 / chem
106,662**. Sample counts: **27,830 pure-micro, 18,301 pure-chem, 3,128 both** (typically
water samples that receive both micro and chem panels). Split must be at the *result*
level; a "both" sample appears in each output carrying only its own analyses.

Department mapping (by category keyword):
- **Micro:** Food Microbiology, Water Microbiology, SWABS (المسحات), micro-rejected
  (عينة مايكروبايولوجي مرفوضة), "micro tril".
- **Chem:** Food Chemistry, Water Chemistry, Heavy Metals, Aflatoxins, Honey Analysis,
  Pesticides (GSO / UK / EU), Veterinary Drugs, chem-rejected (عينه كيمياء مرفوضة).
- **Sampling / Special Test / "not received":** treated as non-analytical; retained only
  via status flag, not emitted as analytical rows (see §6.3).

### 2.3 Micro pass/fail is present in the recovery
Contrary to first impression, micro results carry verdicts: **in-range 103,127 /
above-max 12,330 / not-evaluated 5,480**. `Verdict == "above-max"` (equivalently
`OutOfRange == "yes"`) marks a failed micro test. `FormattedResult` carries the human
form (e.g. `سلبي (NEGATIVE)` for pathogens). Failure derivation is feasible from these.

### 2.4 Chemistry limits/verdicts are present
Chem results carry `Min`, `Max`, `MinOperator`, `MaxOperator`, `OutOfRange`, `Verdict`
per analyte — a superset of what the monthly exports had. `exceeds_limit`/`is_valid`
can be derived directly.

### 2.5 Per-year × department distribution
```
year    both   chem  micro
2018     294    230    287
2019     648   3103    260
2020     108    165    355
2023     360   2199   5064
2024     641   5531   9122
2025    1015   6582  11020
2026      61    488   1720
```

---

## 3. Existing schemas to match (targets)

### 3.1 Microbiology
- **Per-sample wide** (`data2024.parquet` 9,317 rows / `data2025.parquet` 11,564 rows):
  identifiers (`sample_id`, `barcode`, `gso_code`), time dims (`sampling_date`,
  `year_month`, `iso_year_week`, `quarter`, `day_of_week`), validity
  (`is_valid`, `is_failure`, `invalid_tests`, `n_failed_tests`), pathogen classification
  (`failed_pathogens`, `failed_indicators`, `severity_tier`, `has_pathogen_failure`),
  GSO enrichment (`gso_code_canonical`, `gso_product_name_en/ar`, `gso_category_letter`,
  `gso_category_name_en`, `gso_panel_complete`, `gso_tests_missing`), plus
  `facility_*`/`municipality*`/`category_*`/`sample_type`/`sector` (largely null in 2024).
- **Per-test long** (`data2024_long.parquet` 36,461 rows): one row per (sample, test)
  with `test`, `test_canonical`, `result_numeric`, `limit_numeric`, `validity`,
  GSO limit cross-check (`gso_limit_numeric`, `gso_zero_tolerance`,
  `validity_vs_gso_limit`), `gso_tests_missing`, `gso_panel_complete`.

### 3.2 Chemistry (per section × year)
Sections: `aflatoxins`, `food_chemistry`, `heavy_metals`, `honey`,
`hormones_antibiotics`, `jam`, `pesticides`, `water_analysis`.
- **Universal columns:** metadata (`sample_id`, `sample_name`, `sample_category`,
  `sample_category_canonical`, `facility_name`, `district_name`, `street_name`,
  `municipality`, `license_number`, `sector`, `sector_flag`, dates), validity
  (`is_valid`, `validity_status`, `validity_raw`, `invalid_test`, `failed_tests_derived`,
  `n_failed_tests_derived`).
- **Per test:** `<test>_value`, `<test>_nd`, `<test>_limit_value`.
- **Pesticides:** LONG format — one row per (sample, pesticide) with `pesticide_name`,
  `concentration_ppm`, `concentration_is_nd`, `limit_ppm`, `exceeds_limit`.

Reusable reference assets (do **not** rewrite): `microbiology/schemas/gso_1016_reference.yaml`,
the 2024-derived name→GSO Tier-1 map (from `data2024_long.parquet`), test-alias tables
in `enrich_gso.py`, `chemistry/scripts/categories.py`, `chemistry/scripts/sectors.py`,
`chemistry/schemas/chem_*.yaml`.

---

## 4. Architecture

New, self-contained code under `Lims-data-retrived/` reading the DB cache and emitting
the existing schemas. The old cleaner scripts stay untouched (they are welded to their
raw formats); we reuse their **reference data and helper modules**, not their I/O.

```
Lims-data-retrived/
  LIMS_Recovery_Master.xlsx        # source (read-only)
  _raw_parquet/                    # cache: one parquet per sheet (raw strings) [built]
  scripts/
    00_cache_sheets.py             # xlsx → _raw_parquet (idempotent)
    01_split_departments.py        # tag each result micro/chem; build sample→dept
    lib_common.py                  # date parse, N.D parsing, Arabic-normalise helpers
    lib_gso.py                     # thin import wrapper over micro enrich_gso reference
    10_clean_micro.py              # → cleaned_recovery/micro/*.parquet
    20_clean_chem.py               # → cleaned_recovery/chem/*.parquet
    90_reconcile.py                # compare vs existing clean on shared SampleIDs
  cleaned_recovery/                # DELIVERED years only: 2018,2019,2020,2021,2023
    micro/  micro_wide_<year>.parquet, micro_long_<year>.parquet
    chem/   chem_<section>_<year>.parquet
  _validation/                     # 2024/2025 transformer output — reference only, not shipped
  RECONCILIATION.md                # generated confidence report
  NOTES.md                         # decisions, gotchas, coverage counts
```

Each unit has one job and a defined interface:
- **00_cache_sheets** — xlsx → parquet strings. Input: workbook. Output: `_raw_parquet/`.
  (Already run; script formalises it for reproducibility.)
- **01_split_departments** — Input: `_raw_parquet/{Results,Samples,analysiscategories}`.
  Output: `Results` with a `dept` column + a `sample_dept` map. Pure, testable.
- **10_clean_micro** — Input: split micro results + samples. Output: per-year wide+long
  matching §3.1. Reuses GSO reference + failure logic (§5.1).
- **20_clean_chem** — Input: split chem results + samples. Output: per-section-per-year
  matching §3.2. Reuses `categories.py`/`sectors.py` + limit logic (§5.2).
- **90_reconcile** — Input: recovery outputs + existing cleaned. Output: `RECONCILIATION.md`.

---

## 5. Cleaning logic

### 5.1 Microbiology transformer
1. **Rows:** join micro `Results` to `Samples` on `SampleID`. Keep one long row per
   (SampleID, Keyword).
2. **Test canonicalisation:** map `Analysis`/`Keyword` → canonical test name via
   `enrich_gso.TEST_ALIAS_TO_CANONICAL`; unmapped → keep raw + flag.
3. **Per-test validity:** `validity = pass` if `Verdict == "in-range"`; `fail` if
   `Verdict == "above-max"` (`OutOfRange == "yes"`); `None` if `not-evaluated`.
   `result_numeric` from `Result`; `limit_numeric` from `Max` (fallback `Min` for
   min-direction tests).
4. **Per-sample aggregate (wide):** `is_failure = any test fail`; `is_valid = not
   is_failure` (None only if all tests not-evaluated). `invalid_tests` = failing test
   names; `n_failed_tests` = count.
5. **Pathogen classification:** reuse `lab_data_2025_v1.yaml` `test_classification`
   (pathogen/indicator lists) → `failed_pathogens`, `failed_indicators`,
   `severity_tier`, `has_pathogen_failure`.
6. **GSO enrichment:** recovery has no `gso_code`. Assign via product name
   (`SampleType`/`sample_name`) using the 2024-learned Tier-1 map + curated rules
   (cooked→P, sauce→G, wash-water→N-3). Unresolved → null code + flag. Then look up
   `gso_1016_reference.yaml` for product/category names, required tests, per-test limits;
   compute `gso_panel_complete`, `gso_tests_missing`, `validity_vs_gso_limit` (long).
   **Enhancement:** where recovery `Max` exists, cross-check against the GSO reference
   limit and record disagreements (new `gso_limit_source` diagnostic).
7. **Time dims + status:** derive `sampling_date` (parse `DateSampled`, tz-aware→date),
   `year_month`, `iso_year_week`, `quarter`, `day_of_week`; add `review_state`.
8. **Output:** `micro_wide_<year>.parquet`, `micro_long_<year>.parquet`. Delivered years:
   2018, 2019, 2020, 2021, 2023 → `cleaned_recovery/micro/`. Years 2024, 2025 → written to
   `_validation/` for reconciliation only. Columns match §3.1 (missing-source columns
   present but null).

### 5.2 Chemistry transformer
1. **Section assignment:** map each result's `Category` → section
   (aflatoxins, heavy_metals, honey, pesticides, water_analysis, food_chemistry,
   hormones_antibiotics≈"Veterinary Drugs", jam). A sample's section = the section of its
   chem results (a sample with results in >1 chem section is emitted per section).
2. **Category & sector:** reuse `categories.classify()` (keyed on `SampleType`/name/id)
   and `sectors.sector_for(municipality)`. Note: recovery `Client` is mostly
   "Riyadh Municipality" → sector/municipality will be coarse or null (§7).
3. **Per-test values:** map `Keyword`→schema test key via `chem_<section>.yaml`
   `columns`. `<test>_value` from `Result` (N.D→0.0, set `<test>_nd`);
   `<test>_limit_value` from `Max` (or `Min` for min-direction tests like honey
   Glucose+Fructose).
4. **Pass/fail:** primary from `Verdict` (`in-range`/`above-max`) →
   `validity_raw`→`is_valid` via `map_validity`; where verdict missing, derive from
   numeric `Result` vs limit exactly as `clean_chemistry.py` does. `failed_tests_derived`
   = analytes with fail verdict / exceed. `validity_status` enum per existing logic.
   Rejected review states / rejected categories → `validity_status="rejected"`.
5. **Pesticides long:** one row per (sample, pesticide) with `concentration_ppm`,
   `limit_ppm`, `exceeds_limit` from `Result`/`Max`/`Verdict`.
6. **Status:** add `review_state`; keep all rows (no `أخرى`/beverage drops in Phase 1 —
   dropping is a Phase-2 policy choice so reconciliation sees the full picture).
7. **Output:** `chem_<section>_<year>.parquet` per section×year. Delivered years:
   2018, 2019, 2020, 2021, 2023 → `cleaned_recovery/chem/`. Years 2024, 2025 →
   `_validation/` for reconciliation only. Location columns absent from source are null (§7).

---

## 6. Record handling

### 6.1 Keep-all + status
Every `ReviewState` retained: `published` (41,684), `verified` (3,306),
`cancelled` (3,140), `invalid` (739), plus in-progress states. A `review_state` column
is added to every output row; no row dropped for its state.

### 6.2 "Both" samples
The 3,128 dual-department samples are emitted in **both** micro and chem outputs, each
carrying only that department's results. The shared `SampleID` links them.

### 6.3 Non-analytical categories
`Special Test`, `not received` (لم يتم استقبال العينة), and pure `Sampling` rows are not
emitted as analytical rows but are counted in `NOTES.md`. Rejected samples
(micro/chem rejected categories) ARE emitted with `validity_status="rejected"`.

### 6.4 Veterinary Drugs
50 results under "Veterinary Drugs" → mapped to a `hormones_antibiotics`-style section
(closest existing schema). If schema fit is poor, emit as its own
`chem_veterinary_drugs_<year>.parquet`. Decided at implementation after inspecting the
analytes; documented in `NOTES.md`.

---

## 7. Known limitations (accepted)

1. **Chem location fields** (`facility_name`, `district_name`, `street_name`,
   `license_number`) do not exist in the recovery `Samples` sheet (only `Client`, mostly
   "Riyadh Municipality"). These are **null** for recovered records. `municipality`/
   `sector` will be coarse. Micro 2024 already had these null, so micro stays consistent.
2. **GSO enrichment coverage** is partial for products not seen in the 2024 learned map.
   Mitigation: the recovery's own `Min`/`Max` limits let us cross-check and extend
   coverage; unresolved codes are flagged, not guessed.
3. **Verdict-based failure derivation** differs from the monthly exports' `final_report`/
   red-cell logic. §8 reconciliation quantifies any drift on shared 2024/2025 samples.
4. **Pre-2024 sparsity:** 2018–2020 have few samples and may use older naming; flagged in
   `NOTES.md`, not force-fitted.

---

## 8. Reconciliation (confidence gate)

`90_reconcile.py` compares the `_validation/` transformer output (2024 & 2025) against the
existing cleaned data, **restricted to SampleIDs present in both**. This is the sole
correctness check for the transformer, since the delivered years (2018–2023) have no
existing clean data to compare against — hence 2024/2025 must be processed even though
they are not shipped:

- **Coverage:** how many existing SampleIDs are found in the recovery (expect ~99.8%
  micro 2024); list the missing.
- **Validity agreement:** per-sample `is_valid`/`is_failure` agreement rate; enumerate
  disagreements with both sources' evidence.
- **GSO agreement:** `gso_code_canonical` / `gso_category_letter` agreement on shared
  samples.
- **Counts:** per-year, per-section row counts recovery vs existing.

Output: `RECONCILIATION.md` with tables + a short verdict. **Agreement above an agreed
threshold (target ≥95% validity, ≥90% GSO) is the gate** to trusting the transformer on
the five new years and to proceeding to Phase 2.

---

## 9. Phase 2 (out of scope here — separate approval)

Gap-fill/append into `microbiology/cleaned` and `chemistry/cleaned`: for each target
dataset, append recovery rows whose `SampleID` is **not** already present (by
barcode/sample_id_raw). New years become new parquet partitions; dashboards/build
scripts extended to read them. Corrections to existing 2024/2025 rows are a separate
decision informed by §8. **Not implemented in Phase 1.**

---

## 10. Deliverables (Phase 1)

- `Lims-data-retrived/scripts/*.py` — the pipeline above, reproducible & idempotent.
- `Lims-data-retrived/cleaned_recovery/micro/*.parquet`,
  `.../chem/*.parquet` — cleaned, split, schema-matched, **delivered years only
  (2018, 2019, 2020, 2021, 2023)**.
- `Lims-data-retrived/_validation/*.parquet` — 2024/2025 transformer output, reference only.
- `Lims-data-retrived/RECONCILIATION.md` — confidence report (from `_validation` vs existing).
- `Lims-data-retrived/NOTES.md` — decisions, coverage counts, gotchas, open questions.

## 11. Success criteria

1. Across all processed years, every recovery analytical result lands in exactly one
   department (micro/chem); totals reconcile to 120,937 micro / 106,662 chem
   (± documented non-analytical). Delivered parquets contain only 2018–2023 rows.
2. Output parquets load with the **same columns/dtypes** as the existing cleaned schema.
3. Reconciliation (2024/2025 `_validation` vs existing) meets the agreed agreement
   thresholds — the gate to trusting the delivered 2018–2023 outputs.
4. All ReviewStates retained with `review_state`; nothing silently dropped.
5. Build is reproducible (re-running scripts yields identical outputs).
