# LIMS Export — design spec

**Date:** 2026-10-28 · **Branch:** `lims-recovery-clean` · **Status:** approved design, pending spec review

## 1. Purpose

Export our cleaned lab data into the **new LIMS** (fully established) using its
`Import-Samples.xlsx` contract. Produce a ready-to-import workbook with two
sheets — `Samples` and `Sample Tests` — plus an export manifest, resolving all
controlled-vocabulary fields to the new system's **numeric IDs**.

Success = a workbook the LIMS team can import, where every value we *have* is
mapped correctly to an ID, everything we *lack* is left blank, and every value
that *failed to resolve* is reported (not silently dropped).

## 2. Scope

- **In:** the live cleaned data — micro `data{2024,2025,2026}.parquet` and chem
  `chem_<section>_{2024,2025,2026}.parquet`. Test-level micro for 2025/2026 is
  read from the recovery long files (`_validation/micro_long_2025.parquet`,
  `_extract/micro/micro_long_2026.parquet`) — same lineage, not yet copied to
  live; 2024 test-level from live `data2024_long.parquet`.
- **Out (later):** historical 2018–2023; any write-back to the LIMS (we only
  produce the import file, we do not call the LIMS API).

## 3. Inputs / outputs

```
datatobeexport/
  reference/*.csv              # 13 new-LIMS lookups (committed)
  scripts/lookups.py           # load references -> resolver maps
  scripts/chem_panels.py       # per-section column->test unpivot maps
  scripts/build_export.py      # main: parquets -> workbook + manifest
  output/LIMS_Import_<date>.xlsx      # Samples + Sample Tests sheets  [git-ignored]
  output/manifest_<date>.json         # signature + counts + unmatched report  [git-ignored]
```

Run: `microbiology/.venv/bin/python datatobeexport/scripts/build_export.py`
(pandas + openpyxl, already in the micro venv).

## 4. Target contract (from Import-Samples.xlsx)

**`Samples`** (one row per sample): Sample Code, Sample Date, Sample Type,
Establishment, Laboratories, Sections, Sample Sub Type, Notes, Sample Purpose,
Technical Specification, Production Type, Sample Name, Weight, Unit, Manufacturer,
Sample Measurements, Sample Source Description, Country of Origin.

**`Sample Tests`** (one row per test per sample): Sample Code, Test, Min, Max,
Concentration, Result, Laboratory, Section, Method, Specification, Instrument,
Notes. `Sample Code` is the FK to `Samples`.

All reference columns emit **numeric IDs** (user decision). `Result` ∈
{`matching`, `not matching`, blank}.

## 5. Field mapping

### 5.1 Samples sheet
| Target | Source | Resolver / rule |
|---|---|---|
| Sample Code | `sample_id` | verbatim (reuse our IDs; unique across micro/chem) |
| Sample Date | `sampling_date` | written as Excel date |
| Sample Type | micro `gso_code_canonical` / chem `sample_category_canonical` | → `sample_types` (GSO join for micro; name/category best-effort for chem); blank if unresolved |
| Laboratories / Sections | lab + `analysis_section` | §5.3 crosswalk → LaboratoryId / SectionId |
| Sample Name | `sample_name` | verbatim |
| Establishment | `facility_name` | verbatim (free text) |
| Notes | — | export signature (§6) |
| Sub Type, Purpose, Technical Spec, Production Type, Weight, Unit, Manufacturer, Measurements, Source Desc, Country | — | **blank** (absent in our data) |

One row per distinct `Sample Code`; dedupe if a sample appears in multiple chem
sections (first non-null wins; conflicts logged).

### 5.2 Sample Tests sheet
| Source | Test | Min/Max | Concentration | Result | Method/Spec/Instrument |
|---|---|---|---|---|---|
| **Micro long** | `test_canonical`/`test` → `tests` catalog Id | GSO limit / catalog | `result_numeric` | `validity` → matching/not-matching | blank (not in micro long) |
| **Chem pesticides** | `pesticide_name` → `pesticides` / `tests` | 0 / `limit_ppm` (fallback MRL) | `concentration_ppm` | `exceeds_limit` → not-matching/matching | Spec←`specification`, Instrument←`analyzer` |
| **Chem fixed panels** | per-section `*_value` column → test name → `tests` catalog | catalog limits | `*_value` | per-test validity if derivable, else blank | blank unless present |

`is_valid`/validity → Result: True→`matching`, False→`not matching`, null→blank.

### 5.3 Lab / section crosswalk (our section → new-LIMS IDs)
Micro lab = 4, Microbiology Section = 14. Chem lab = 3:
`food_chemistry`→Food Chemistry (10) · `honey`→Food Chemistry (10, confirm) ·
`water_analysis`→Water Chemistry (9) · `pesticides`→Pesticide (11) ·
`aflatoxins`→Mycotoxin (12) · `heavy_metals`→Heavy Metal (15) ·
`veterinary_drugs`→Antibiotics & Hormones (16) · `rejected`→no test rows
(sample-only, section blank).

### 5.4 Chem panel unpivot
Fixed-panel sections store tests as columns. `chem_panels.py` holds a curated
`{column: test_name}` map per section (built by inspecting each section parquet),
e.g. water: `ph_value`→pH, `fluoride_value`→Fluoride, `nitrate_value`→Nitrate, …
Each non-null value column emits one `Sample Tests` row; `_nd` flags mark
not-detected. Each test name resolves to the `tests` catalog within the sample's
Sample Type / section.

## 6. Signature & manifest
- **Notes stamp:** every emitted row's Notes = `<existing note> | R&D export · <date>`
  (signature alone where no source note).
- **Manifest** `output/manifest_<date>.json`: export date, source years/labs,
  per-sheet row counts, and the **unmatched report** — counts + examples of
  values that failed to resolve (tests not in catalog, GSO codes with no sample
  type, sections not crosswalked). This is the data-quality record.

## 7. ID resolution policy
Emit numeric IDs. Unresolved value → **blank cell + manifest log entry**. Never
drop a row for an unresolved lookup; a sample/test still exports with the
resolvable fields filled. Name matching against `tests` is normalized
(trim/case/Arabic alef-normalization) and scoped by Sample Type + section to
reduce ambiguity; residual misses are logged for manual mapping.

## 8. Open questions for the LIMS team (do not block the build)
1. Reference columns — IDs accepted (assumed yes; confirm).
2. Mandatory columns — assumed all optional; we fill what we have.
3. Date encoding — assumed Excel date serial; confirm.
4. Whether `Sample Tests` limits should come from our data or be left for the
   LIMS to fill from its own `tests` catalog.

## 9. Testing
- `lookups.py` resolver unit checks: `L-8`→Honey SampleTypeId; chem section
  crosswalk; a handful of known micro/chem test names resolve to catalog Ids.
- Row-count reconciliation: Samples rows == distinct Sample Codes; Sample Tests
  rows == micro long rows + chem pesticide rows + chem panel non-null cells.
- Unmatched report present and sane (report %, spot-check examples).
- Output workbook opens, has exactly the two target sheets with headers matching
  the template, and reference cells are numeric IDs.
- End-to-end spot check: 2–3 samples (one micro, one chem pesticide, one chem
  panel) traced parquet → workbook row by hand.

## 10. Risks / limitations (surfaced in the manifest, not hidden)
- Micro GSO coverage ~26% (2026) → most micro Sample Types blank.
- Chem Sample-Type resolution is best-effort (no GSO letter-code in chem data).
- Fuzzy test-name → 1,281-row catalog matching; residual misses logged.
- Honey→section and rejected handling pending LIMS confirmation.
- Date encoding assumption pending LIMS confirmation.

## 11. Out of scope
Historical 2018–2023 export; LIMS API write-back; new controlled-vocab creation
in the LIMS (we map only to existing IDs).
