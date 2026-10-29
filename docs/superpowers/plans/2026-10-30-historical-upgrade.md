# Historical Data Upgrade (aside) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the historical (2018–2023) data inside the `retrieved-data/` archive to live cleaning standard — stable identity key, lifted GSO coverage, and re-derived chem validity from back-filled limits — with the live data/dashboards untouched and genuinely-missing maps left for the user to fill.

**Architecture:** A new `retrieved-data/scripts/upgrade_historical.py` post-processes the archive copies the A-builder already wrote under `retrieved-data/data/` (never the originals in `Lims-data-retrived/cleaned_recovery/` or live `cleaned/`). It reuses `microbiology/scripts/enrich_gso.py` for GSO, parses the in-repo water spec for limits, and reads user-supplied `retrieved-data/maps/` files for everything it can't derive, emitting `retrieved-data/gaps/` lists for what's still missing.

**Tech Stack:** Python 3.12, pandas, pyarrow — `microbiology/.venv`. No pytest; plain-assert test modules with an `if __name__ == "__main__"` runner printing `  ok <name>`, like `retrieved-data/scripts/tests/`.

**Spec:** `docs/superpowers/specs/2026-10-29-historical-upgrade-design.md`

**For the implementer (kimi):** branch `historical-integration`. Run `retrieved-data/scripts/build_retrieved.py` once first (it produces the archive copies this plan upgrades). Then build task-by-task, TDD. Hand back for an independent audit when green — do not merge to live.

## Global Constraints

- Run interpreter `microbiology/.venv/bin/python`.
- **Write only under `retrieved-data/`.** Never modify `microbiology/cleaned/`, `chemistry/cleaned/`, `Lims-data-retrived/`, or any live dashboard. The upgrade mutates the already-git-ignored copies in `retrieved-data/data/`.
- **Historical years only:** micro 2018/2019/2020/2023; chem 2018–2023 per section. Do not touch the 2024/2025/2026 archive files (copies of live).
- **Never guess** a GSO code or a limit. If it isn't derivable from in-repo logic/tables or a user `maps/` file, it goes to a `gaps/` CSV and the affected `is_valid` stays `null` / `validity_status = "not_evaluated"`.
- Reuse `enrich_gso.py`; do not reimplement GSO logic. Its `assign_2025_codes_by_name(path, long_2024)` and `enrich_wide(path, codes_map, label, derive_categories=True)` mutate the parquet at `path` in place — call them on the `retrieved-data/data/micro/` copies.
- Deterministic and idempotent given the same `maps/`.

## Review Focus

- **Identity collisions** — a reused barcode across two distinct samples in one year (48 known) must become two distinct `row_uid`s, never be merged or dropped. Task 1.
- **Aside-safety** — a path bug that mutates `cleaned_recovery/` or live `cleaned/` would corrupt source/production. Task 4 asserts both are byte-unchanged (git status) across a full run.
- **Un-derivable GSO/limit must not be guessed** — rows the maps don't cover must stay uncoded / `not_evaluated` and appear in a `gaps/` CSV, not receive a fabricated value. Tasks 2 & 3.
- **Idempotence** — running the upgrade twice (maps unchanged) yields identical outputs; the in-place `enrich_gso` calls must not double-apply or drift. Task 4.
- **Environmental swabs** — legitimately have no GSO code; they must be classified (category), not dumped into the uncoded gaps list as if codeable. Task 2.

---

### Task 1: Stable identity key `row_uid`

**Files:** Create `retrieved-data/scripts/upgrade_historical.py`; Test `retrieved-data/scripts/tests/test_upgrade_historical.py`.

**Interfaces — Produces:**
- `norm_barcode(v) -> str` — reuse `build_retrieved.norm_key` semantics (import it).
- `add_row_uid(df: DataFrame, lab: str, section: str|None, year: int) -> DataFrame` — adds a `row_uid` column: micro `f"{year}:{norm_barcode(barcode or sample_id)}:{sampling_date}"`; chem `f"{year}:{section}:{norm_key(sample_id)}:{sampling_date}"`. Returns a copy; drops nothing.

- [ ] **Step 1: Write the failing test** — `test_row_uid_disambiguates_barcode_collision`: build a 2-row micro frame with the same `barcode` but different `sampling_date`; assert the two `row_uid` values differ and `len(df)` is unchanged. Add `test_row_uid_stable`: same inputs → same `row_uid` string.
- [ ] **Step 2: Run** `microbiology/.venv/bin/python retrieved-data/scripts/tests/test_upgrade_historical.py` → FAIL (`No module named 'upgrade_historical'`).
- [ ] **Step 3: Implement** `norm_barcode` (delegate to `build_retrieved.norm_key`) and `add_row_uid` with the two format strings above. `sampling_date` is stringified via `str(pd.Timestamp(...).date())` when present, else `""`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(upgrade): row_uid identity key (disambiguates reused barcodes)`.

---

### Task 2: GSO lift for historical micro + uncoded gaps + overrides

**Files:** Modify `upgrade_historical.py`; Test same test module.

**Interfaces — Consumes:** `enrich_gso.load_reference() -> (codes_map, code_test_limits)`, `enrich_gso.assign_2025_codes_by_name(path, long_2024)`, `enrich_gso.enrich_wide(path, codes_map, label, derive_categories=True)`.
**Produces:**
- `lift_gso_micro(years: list[int]) -> dict[int, tuple[float,float]]` — for each year, on `retrieved-data/data/micro/micro_<year>.parquet` (the archive copy): apply the user override map (if present) first, then `assign_2025_codes_by_name(copy, microbiology/cleaned/data2024_long.parquet)`, then `enrich_wide(copy, codes_map, str(year), derive_categories=True)`. Returns `{year: (coverage_before, coverage_after)}`.
- `apply_gso_overrides(path, overrides_csv) -> int` — set `gso_code_canonical` from `maps/gso_name_overrides.csv` (`sample_name,gso_code`) by normalized name match; returns rows set. No-op if the file is absent.
- `write_gso_gaps(years) -> int` — write `retrieved-data/gaps/gso_uncoded.csv` (`sample_name,row_count`, descending), excluding rows classified as environmental swabs (category indicates swab). Returns distinct uncoded names.

- [ ] **Step 1: Write the failing test** — `test_lift_gso_raises_coverage`: run `lift_gso_micro([2023])`; assert `after > before` and `after >= 0.45` for 2023 (investigation: 20.7% → ~55%). `test_gso_override_applied`: write a temp `maps/gso_name_overrides.csv` mapping a known uncoded `sample_name` to `K-1`; assert that row's `gso_code_canonical == "K-1"` after `apply_gso_overrides`. `test_gso_gaps_excludes_swabs`: assert `gaps/gso_uncoded.csv` exists and contains no row whose name classifies as a swab.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the three functions. For coverage, read the parquet and compute `gso_code_canonical` non-null fraction before/after. Swab detection via `enrich_gso.classify_sample_type_from_en` on the derived category (or the sample-type column `enrich_wide` populates).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(upgrade): lift historical micro GSO via learned map + overrides + gaps`.

---

### Task 3: Chem validity via back-filled limits (water auto, rest via maps) + limit gaps

**Files:** Modify `upgrade_historical.py`; Test same module.

**Interfaces — Produces:**
- `parse_water_spec() -> dict[str, tuple[float|None,float|None]]` — parse `chemistry/archive/misc/Water-analysis-specifications-copy.xlsx` (Sheet1; `Test | Specifications` pairs like `6.5-8.5`, `100-1000 ppm`, `0-5 NTU`, `none`) into `{test_name: (min, max)}`; `none`/blank → `(None, None)`.
- `apply_limits_and_revalidate(section: str, years: list[int]) -> dict` — for each `retrieved-data/data/chem/chem_<section>_<year>.parquet`: source limits from (a) `parse_water_spec()` for `water_analysis`, (b) `maps/limits_<section>.csv` (`test,limit,operator`) when present; join to the section's test columns; set `is_valid = True` if every evaluable test is within limit, `False` on any exceedance, map residual `validity_raw` tokens `below-min`/`above-max` directly; rows with no values and no limits → `is_valid = null`, `validity_status = "not_evaluated"`. Returns `{year: {"revalidated": n, "still_null": n}}`.
- `write_limit_gaps(sections, years) -> int` — write `retrieved-data/gaps/limits_missing.csv` (`section,test,row_count,example_products`, descending) for every (section,test) that still has null-validity rows and no available limit. Returns rows needing a limit.

- [ ] **Step 1: Write the failing test** — `test_parse_water_spec`: assert `parse_water_spec()["pH."] == (6.5, 8.5)` and a `none` test → `(None, None)`. `test_water_revalidated`: run `apply_limits_and_revalidate("water_analysis", [2023])`; assert `still_null` drops vs the pre-run null count and at least one row flips to a non-null `is_valid`. `test_limit_gaps_lists_pesticides`: assert `gaps/limits_missing.csv` exists and names `pesticides` rows (no in-repo limit source → must be user-filled).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Range parse: split on `-`, strip unit words, `float()`. Limit-compare uses the section's `*_value` columns (fixed panels) / `concentration_ppm` (pesticides) against the joined limit; reuse `build_retrieved.norm_key` for any id matching. Leave untouched any row already carrying a non-null `is_valid`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(upgrade): chem validity re-derivation from water spec + limit maps + gaps`.

---

### Task 4: Orchestrate `main()`, summary, idempotence, aside-safety

**Files:** Modify `upgrade_historical.py`; Test same module.

**Interfaces — Produces:** `main() -> int` — runs Task 1 `add_row_uid` over all historical micro+chem archive files, Task 2 `lift_gso_micro` + `write_gso_gaps`, Task 3 `apply_limits_and_revalidate` over every chem section + `write_limit_gaps`; writes `retrieved-data/upgrade_summary.json` (`{micro: {year: {gso_before, gso_after}}, chem: {section: {year: {revalidated, still_null}}}, dup_groups_resolved: int}`). Re-reads from the A-builder's archive copies each run.

- [ ] **Step 1: Write the failing test** — `test_aside_safety_live_and_source_untouched`: capture `git status --porcelain microbiology/cleaned chemistry/cleaned Lims-data-retrived/cleaned_recovery` before and after `main()`; assert equal. `test_idempotent`: run `main()` twice; assert `upgrade_summary.json` identical both runs. `test_summary_shape`: assert the summary has `micro`, `chem`, `dup_groups_resolved` keys and micro 2023 `gso_after > gso_before`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `main()` and `_write_summary`. Order: build must have run; `main()` operates on existing `retrieved-data/data/` copies. Guard: if an archive file is missing, skip with a logged note (don't create it — that's the A-builder's job).
- [ ] **Step 4: Run** → PASS; then run for real: `microbiology/.venv/bin/python retrieved-data/scripts/upgrade_historical.py` and eyeball `retrieved-data/upgrade_summary.json`, `gaps/gso_uncoded.csv`, `gaps/limits_missing.csv`.
- [ ] **Step 5: Commit** `feat(upgrade): orchestrate historical upgrade + summary (aside, idempotent)` and `git add retrieved-data/scripts/* retrieved-data/upgrade_summary.json` (gaps CSVs are git-ignored like the data; summary is committed).

---

## Self-Review

**1. Spec coverage:** WS1 identity → Task 1; WS2 GSO lift + gaps + overrides → Task 2; WS3 validity via limits + gaps → Task 3; fill-loop outputs (gaps CSVs, maps, summary) + aside/idempotent → Tasks 2–4. Anti-goal "never guess" → Review Focus + Tasks 2/3 gap behavior. Covered.

**2. Step scan:** steps carry signatures + test assertions, not transcribed bodies (GSO reuses `enrich_gso`; the only algorithm spelled out is the water-range parse, which the signature doesn't determine). No "handle edge cases" lines.

**3. Type consistency:** `norm_barcode`/`norm_key` (from `build_retrieved`), `add_row_uid`, `lift_gso_micro`, `apply_gso_overrides`, `parse_water_spec`, `apply_limits_and_revalidate`, `write_*_gaps`, `main` — names/returns consistent across tasks; `enrich_gso` calls match the real signatures (`assign_2025_codes_by_name(path, long_2024)`, `enrich_wide(path, codes_map, label, derive_categories=True)`, `load_reference()`).

**4. Review Focus:** collisions→T1; aside-safety + idempotence→T4; un-derivable-not-guessed→T2/T3 gaps; swabs→T2. All pinned.

**5. Proportion:** plan is signatures + assertions, shorter than the code it will produce; bodies omitted except the water parse.

## Notes for kimi
- Run `build_retrieved.py` first — this plan upgrades the files it writes.
- The `enrich_gso` functions mutate the parquet at the path you pass; pass the `retrieved-data/data/micro/` copy, never `cleaned/` or `cleaned_recovery/`.
- Expect `gaps/limits_missing.csv` to be large (pesticides, heavy_metals, etc.) — that is correct; those limits are missing data the user will supply, not a bug. Expect micro 2023 GSO ~20%→~55%.
- When green, STOP and hand back for audit; do not merge to live.
