# Retrieved Data — unified dataset + conflict flags (Sub-project A)

**Date:** 2026-10-28 · **Branch:** `historical-integration` · **Status:** approved design, pending spec review

## 0. Context — this is sub-project A of a larger effort

The full ask: a new directory holding historical (2018–2023) + live (2024–2026)
data cleaned into one schema, with recovered-vs-live conflicts highlighted, plus
a "Retrieved data" button in the dashboard opening (a) a retrieved-data
dashboard, (b) clean Excel files, (c) the new-LIMS-format Excel. That decomposes
into ordered sub-projects, each its own spec/plan/build:

- **A (this spec): unified dataset + conflict flags** — the data foundation.
- **B: exports** — clean Excel + new-LIMS Excel (reuse `datatobeexport/`) for full 2018–2026.
- **C: retrieved-data dashboard + "Retrieved data" button** — a new separate dashboard over A, with conflict highlighting, and the hub button linking to A/B's deliverables.

B and C depend on A. This spec covers **A only**.

## 1. Purpose

Assemble one coherent **2018–2026** dataset (micro + chem) from the recovered
historical cleaned parquets and the live dashboard parquets, arranged in a single
per-lab schema per year, and compute **recovered-vs-live conflicts** for the
overlap years (2024/2025) so downstream work can highlight them. The live data is
**not modified**; everything lands in a new `retrieved-data/` directory.

Success = re-runnable builder producing year files 2018–2026 in a uniform schema
per lab, each row tagged with its `source`, plus a conflict report that correctly
joins recovered↔live (fixing the documented `-R01` join bug) and honestly
separates genuine value conflicts from "recovered has no verdict" and
coverage-only differences.

## 2. Scope

- **In:** build `retrieved-data/` unified parquets (2018–2026, micro + chem) + conflict report.
- **Out (later sub-projects):** Excel exports (B); the retrieved-data dashboard and the "Retrieved data" button (C); any change to the live dashboards or their `cleaned/` inputs.

## 3. Inputs

| Years | Source | `source` tag |
|---|---|---|
| 2018–2023 | `Lims-data-retrived/cleaned_recovery/{micro,chem}/` | `recovered` |
| 2024, 2025 | **live** `microbiology/cleaned/`, `chemistry/cleaned/` | `live` |
| 2026 | live (already recovery-derived; single source) | `live` |
| 2024, 2025 (recovered) | `Lims-data-retrived/_validation/` | used for **conflict comparison only**, not emitted as data rows |

Micro per-year availability (recovered): 2018, 2019, 2020, 2023 (no 2021/2022).
Chem per-section/year as delivered. 2022 is absent everywhere; 2021 is ~empty.

## 4. Output layout

```
retrieved-data/
  data/
    micro/ micro_<year>.parquet          # 2018..2026 (years that exist)
    chem/  chem_<section>_<year>.parquet  # per section, per year
  conflicts/
    conflicts_micro.parquet               # row-level recovered-vs-live diffs (2024/25)
    conflicts_chem.parquet
    conflicts_summary.json                # counts by lab/section/year/category
  scripts/build_retrieved.py
```

`retrieved-data/data/` and `conflicts/` are **generated**; git-ignore the
parquets, commit the builder + `conflicts_summary.json` (small, the headline
record). (Decision: parquets are regenerable and large → ignored; summary JSON is
the committed evidence.)

## 5. Unified schema (per lab)

The source files differ in columns (e.g. live `data2025.parquet` has no
`barcode`; recovered files add `review_state`; 2024/2026 micro carry `barcode`).
Canonicalize per lab as the **union of columns across all contributing sources**;
any column absent from a given year is filled null. Then append two columns:

- `source` — `"recovered"` (2018–2023) or `"live"` (2024–2026).
- `has_conflict` — boolean; true only on 2024/25 rows with a genuine recovered-vs-live value conflict (§6). false elsewhere.

Chem keeps its per-section files (sections differ in columns); micro is one wide
file per year. Row counts per year must equal the contributing source's counts
(nothing dropped, nothing synthesised).

## 6. Conflict detection (recovered vs live, 2024/2025)

Join the recovered `_validation/` rows to the live rows **per lab**, by a
normalized sample key:

- **Key normalization:** trim, lowercase, and **strip a trailing `-r01`/`-R01`
  result suffix** (the documented VR1 fix — existing data stores `al-0065`, the
  DB stores `al-0065-r01`; without stripping, the join misses most rows).
- **Micro id:** `barcode` if present else `sample_id` (same rule the export uses,
  since live 2024 `sample_id` is a source-file junk id); **chem id:** `sample_id`.

For each joined sample compare `is_valid` and categorize:

| recovered | live | category | `has_conflict` |
|---|---|---|---|
| non-null, ≠ live | non-null | `value_conflict` | **true** |
| non-null, = live | non-null | `agree` | false |
| null | non-null | `recovered_no_verdict` (VR2) | false |
| present | absent | `recovered_only` | false |
| absent | present | `live_only` | false |

`conflicts_<lab>.parquet` rows: `sample_key, year, section (chem), field,
recovered_value, live_value, category`. Only `value_conflict` and
`recovered_no_verdict` rows are written (the interesting ones);
`conflicts_summary.json` carries counts for **every** category per lab/section/year
so coverage is visible, not just conflicts.

Expectation (sanity, from the validated reconciliation): micro `is_valid`
agreement ~98% → few micro `value_conflict`; chem has many
`recovered_no_verdict` (VR2 null-validity) and more `value_conflict`.

## 7. Builder

`retrieved-data/scripts/build_retrieved.py` — pandas + pyarrow (micro venv).
Functions: `unify_micro()`, `unify_chem()` (concatenate+align+tag per year),
`conflicts(lab)` (join+categorize), `main()` (write all outputs + summary).
Deterministic, idempotent, re-runnable. Run:
`microbiology/.venv/bin/python retrieved-data/scripts/build_retrieved.py`.

## 8. Testing (plain-assert, mirroring the recovery/export tests)

- **Key normalization:** `norm("AL-0065-R01") == norm("al-0065") == "al-0065"`.
- **Schema uniformity:** every `micro_<year>.parquet` has the identical column set; same per chem section across years; `source` ∈ {recovered, live} and matches the year.
- **Row-count reconciliation:** unified micro/chem row counts per year == the contributing source file's counts.
- **Conflict join works:** the `-R01` strip produces a non-empty join for a section known to overlap (recovered vs live 2024), and categories partition the joined set (agree + value_conflict + recovered_no_verdict + *_only == total).
- **Conflict categories honest:** a hand-picked sample known to diverge (recovered `is_valid` null where live has a verdict) lands in `recovered_no_verdict`, not `value_conflict`.
- **Live untouched:** builder writes only under `retrieved-data/`; `git status` shows no change to `microbiology/cleaned` or `chemistry/cleaned`.

## 9. Risks / limitations

- **2022 absent, 2021 ~empty** — year files simply won't exist; downstream (C) must tolerate gaps (no false zeros).
- **Chem `recovered_no_verdict` is large** (VR2) — surfaced as its own category, not inflated into `value_conflict`.
- **Chem Sample-Type / GSO** limitations from the recovery carry over (not this sub-project's concern).
- The conflict compare is on `is_valid` (the headline verdict both labs carry); extending to per-analyte value diffs is a future refinement, not in A.

## 10. Out of scope

Excel exports (B); the retrieved-data dashboard + "Retrieved data" button (C);
modifying live data or dashboards; per-analyte value-level conflict diffing.
