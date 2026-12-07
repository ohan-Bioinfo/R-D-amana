# LIMS Recovery — Implementation Notes

Pipeline: clean the recovered SENAITE LIMS dump (`LIMS_Recovery_Master.xlsx`, full DB
2018–2026), split it into microbiology / chemistry at the result level, and emit
schema-matched parquets for the years not already cleaned. See `README_FOR_KIMI.md`,
the spec (`docs/superpowers/specs/2026-09-29-lims-recovery-clean-split-design.md`)
and the plan (`docs/superpowers/plans/2026-10-14-lims-recovery-clean-split.md`).

## Year scoping

- **Delivered** → `cleaned_recovery/`: 2018, 2019, 2020, 2021, 2023.
  - 2021 has only **1** chemistry sample (honey) and ~0 micro results, so only
    `chem_honey_2021.parquet` (1 row) exists; no 2021 micro files were written.
- **Validation only** → `_validation/` (git-ignored): 2024, 2025 — used by
  `90_reconcile.py`, not shipped.
- **2026 excluded** entirely (out of deliverable scope per spec §1.1).
- 7 samples have unparsable `DateSampled` (NaT) → year bucket `unknown`; excluded
  from year files (nothing silently dropped — they remain in the split parquet).

## Regenerate everything

```bash
cd /home/lab/storage/Data-Analysis-Muhannad
PY=./microbiology/.venv/bin/python
$PY Lims-data-retrived/scripts/00_cache_sheets.py   # xlsx → _raw_parquet/ (idempotent)
$PY Lims-data-retrived/scripts/01_split_departments.py
$PY Lims-data-retrived/scripts/10_clean_micro.py
$PY Lims-data-retrived/scripts/20_clean_chem.py
$PY Lims-data-retrived/scripts/90_reconcile.py
```

Tests (all plain-assert scripts, same interpreter):
`scripts/tests/test_{cache,section_map,split_departments,keyword_crosswalk,micro_schema,chem_schema}.py`

## Source workbook not versioned

`LIMS_Recovery_Master.xlsx` (29 MB) is git-ignored
(`Lims-data-retrived/.gitignore`) — a derived snapshot of the lab DB, not source
code. `_raw_parquet/` (the per-sheet cache) and `_validation/` are also ignored.

## Curated category map (why)

The DB's own `analysiscategories.department` column is **wrong** (it files
Aflatoxins and Special Test under "Sampling"), so `section_map.py` maps all 18
categories explicitly. Verified split: micro 120,937 / chem 106,487 /
non-analytical 175 result rows (total 227,599 — no rows dropped). Non-analytical
(175 rows: Special Test, generic rejected, not-received) are counted here, not
emitted as analytical rows (spec §6.3). Chem sections: food_chemistry 42,247;
water_analysis 28,847; aflatoxins 13,226; pesticides 11,010; heavy_metals 8,027;
honey 3,068; veterinary_drugs 50; chem-rejected 12.

`classify_category` raises `KeyError` on unknown categories by design — a new
category fails loudly instead of being silently dropped.

## Delivered output files (rows)

Micro (`cleaned_recovery/micro/`, wide = samples / long = results):

| year | wide | long |
|---|---|---|
| 2018 | 581 | 2,355 |
| 2019 | 908 | 3,500 |
| 2020 | 463 | 1,944 |
| 2023 | 5,424 | 18,103 |

Chem (`cleaned_recovery/chem/`, rows = samples; pesticides = analyte rows):

| section | 2018 | 2019 | 2020 | 2021 | 2023 |
|---|---|---|---|---|---|
| aflatoxins | — | 29 | — | — | 391 |
| food_chemistry | 11 | 124 | 22 | — | 1,762 |
| heavy_metals | 1 | 653 | — | — | — |
| honey | 60 | 52 | 23 | 1 | 41 |
| pesticides | 662 | 3,605 | 119 | — | 758 |
| water_analysis | 73 | 402 | 113 | — | 124 |

Note: micro wide 2023 = 5,424 unique micro samples, not the ~5,064 in spec §2.5
(that figure was an exploration estimate; the recovery keeps every review_state,
including cancelled/invalid/received — the split itself reconciles to the
verified reference counts exactly).

## Crosswalk extras (analytes with no schema column)

The recovery contains analytes that have **no column** in the existing cleaned
schema. They are recognized in `keyword_crosswalk.EXTRAS`, reported in
`testing_notes` on the sample row, and their cells are skipped — never guessed:

- heavy_metals: gallium (15), titanium (14), antimony (6), thallium (6), boron (6)
- honey: total solids (178), pH (59), F/G ratio (48), conductivity (22),
  insolubles (16), melezitose (9), diastase (2)
- water_analysis: sodium/potassium/calcium/magnesium/carbonate/phosphate/
  ammonium/bromide + metals — 11,025 rows in total (full list in the module)
- food_chemistry: total defects (688), tartrazine (200), fatty acids, TVBN,
  preservatives, vet-drug sulfas — 1,159 rows in total

Full per-section coverage report: `./microbiology/.venv/bin/python
Lims-data-retrived/scripts/crosswalk_report.py` → all fixed-panel sections map
100% of rows (schema key or documented extra); zero unmapped.

## Veterinary drugs schema decision

All 50 vet-drug rows fall in 2025 (validation-only — nothing delivered). Emitted
as its own long-format file (`_validation/chem_veterinary_drugs_2025.parquet`):
universal prefix + `analyte_name, concentration_value, concentration_nd,
limit_value, exceeds_limit` + suffix, per plan Task 6's permitted fallback. The
analyte set is small (5 drugs) with irregular spellings and no existing reference
file to match wide against.

## Transformer decisions & deviations from the plan (all deliberate)

- **Micro test canonicalisation:** ~82 SENAITE analysis titles are Arabic/English
  composites that `enrich_gso.canonical_test` never maps. `10_clean_micro.py`
  applies an explicit `RECOVERY_TEST_ALIASES` dict (after `canonical_test`
  misses); unmapped names keep raw + `test_not_canonical` flag. Without this,
  pathogen classification and GSO limit lookups would break on ~36% of rows.
- **Chem `below-min` verdicts** are surfaced in `validity_raw` but **not** counted
  as failures: the monthly sheets treated below-min inconsistently (same analyte,
  same violation, opposite outcomes), and counting it *reduced* agreement
  (water 2024: 95.0%→87.1%). See `RECONCILIATION.md` KD3 and the comment at
  `VERDICT_TO_VALIDITY` in `20_clean_chem.py`.
- **Sensory text** columns take `FormattedResult` (e.g. `(acceptable) مقبول`)
  rather than the raw `0`/`1` code.
- **Duplicate analytes within a sample:** first non-null value wins (deterministic
  after stable sort).
- **`review_state`:** micro wide = sample-level `Samples.ReviewState`; long /
  chem = result-level `ReviewState`.

## Accepted limitations (from spec §7, confirmed by reconciliation)

1. **Chem location fields** (`facility_name`, `district_name`, `street_name`,
   `license_number`) don't exist in the recovery → null; `municipality`/`sector`
   coarse/null.
2. **Partial GSO coverage:** only ~20% of micro samples get a `gso_code_canonical`
   (Tier-1 learned map + name rules only, by design). See `RECONCILIATION.md` KD5.
3. **Verdict-based failure derivation** differs from the sheets' human-entered
   status; quantified in `RECONCILIATION.md` (micro ≥98.1% agreement; chem gaps
   are DB-missing-verdict/limits and sheet-vs-DB contradictions, not transformer
   errors — KD1/KD2/KD4).
4. **Pre-2024 sparsity** and older naming conventions are preserved as-is.

## Reconciliation gate

`RECONCILIATION.md` ends with `GATE: FAIL (explained)`: micro validity passes
(≥98.1% both years) but chem pesticides/food_chemistry validity, micro GSO
both-coded agreement (2024), and aflatoxins-2024 coverage are under threshold.
Every residual is explained with sample-level evidence in KD1–KD7 — the dominant
causes are the DB carrying `not-evaluated` verdicts with no limits where sheets
had human-entered status, and DB-vs-sheet verdict contradictions (e.g.
`fish-0026-r01` arsenic 185 vs Max 5). No numbers were fudged.

## Data-quality gotchas encountered

- `Samples.SampleID` is not unique: 4 rows have a null ID (excluded from the year
  lookup only; no result rows dropped).
- Category/analyte strings carry trailing spaces, RTL marks, and ` *` suffixes —
  always `.strip()` before matching; crosswalk keyword keys are exact
  (case-sensitive) strings, because in water_analysis `Ca`=calcium vs `ca`=cadmium
  and `Co`=copper vs `CO`=cobalt.
- Existing 2025 micro IDs were lowercased by the production cleaner; existing
  chem IDs carry whitespace and typos (`O-U-to-0345-Ro1`). Reconciliation joins
  strip+lowercase-normalized.

## Determinism

Re-running `10_clean_micro.py` and `20_clean_chem.py` produces byte-identical
parquets (verified by md5 before/after, Task 8 reproducibility check). All
outputs are sorted by SampleID; no wall-clock or random values are used.

## Post-implementation validation review (2026-10-14, Muhannad + Claude)

Independent validation confirmed the **deliverables (2018–2023) are trustworthy**:
all 6 tests pass, schema parity is exact (every delivered file = existing columns +
`review_state`), micro regenerates byte-identical, the curated split totals
reconcile (227,599 rows, none dropped), and micro `is_valid` agreement is a genuine
~98%. Three findings were reviewed with the user; decisions recorded here:

### VR1 — Reconciliation coverage check has a join-key bug (DOCUMENTED, not fixed)
`90_reconcile.py` normalizes sample IDs by strip+lowercase but **does not strip the
`-R01` result suffix**. Existing chem data stores IDs like `al-0065`; the DB stores
`al-0065-r01`. So the coverage check reports many such samples as "missing" when they
are present. Verified: `al-0065-r01 … al-0072-r01` ARE in the DB `Samples` table.
Suffix-stripped, aflatoxins-2024 coverage rises **70.4% → 86.1%**.
**Consequence:** the `RECONCILIATION.md` coverage numbers are **understated**, and the
**KD6 claim that "all 212 missing aflatoxins-2024 IDs are absent from `Samples`" is
incorrect** — most are present under the `-r01` form. The delivered parquets are
unaffected (reconcile does not produce them). User decision: leave the reconcile
script as-is for now; this note is the correction of record. If reconcile is ever
re-run, add `-r0?1$` stripping to the ID normalizer first.

### VR2 — `is_valid = null` on no-verdict chem rows (DEFERRED to Phase 2)
Pesticides/food-chemistry samples where the DB carries `Verdict = not-evaluated` and
no Min/Max (≈55% of pesticide results) get `is_valid = null`. This is honest (the DB
has no verdict to derive from) and in one spot-check (`OO-or-0097-R01`) recovery is
*more* correct than the old monthly sheet. User decision: **keep null for now**;
revisit whether a "screened, no limit exceeded → compliant" rule should apply when
wiring dashboards in Phase 2. This is why chem validity "agreement" reads low in the
gate — it is genuine source divergence, not a transformer defect.

### VR3 — GSO codes on delivered years (ACCEPTED as spec limitation)
Delivered-year GSO codes use the Tier-1 learned map + name rules only (~20% coverage);
where both sources code a sample they agree 48% (2024), the differences being
name-rules (`cooked_to_P`, `sauce_to_G`) firing where production's Tier-2 map assigned
different codes (`C-9→P-4`, `G-3→Q-2`, …). User decision: **accept as-is** — this is
the documented "partial GSO coverage" limitation (spec §7); GSO enrichment is revisited
in Phase 2.
