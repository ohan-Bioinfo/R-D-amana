# Historical Data Upgrade (aside) — design

**Date:** 2026-10-29 · **Branch:** `historical-integration` · **Status:** design, pending review

## Intent / why

The recovered historical data (2018–2023) was cleaned with a **thinner pipeline than live**: the GSO learned-map + category derivation never ran on it, its identity key over-merges distinct samples, and its chem `is_valid` is null wherever per-test limits were never joined. Bring it up to **live cleaning standard** so it is trustworthy — but do the whole thing **aside**, in the `retrieved-data/` archive, with the **live data and live dashboards untouched**. Merging the upgraded archive into live is a **later, separate** decision; this project does not do it.

Where a gap can be closed by logic the live pipeline already has, close it automatically. Where it needs knowledge not in the data (a GSO code for an unseen product, a section's limit table), **do not guess — surface it and ask the user to fill a map file.**

## Goals

- Upgrade the **historical years only** (micro 2018/2019/2020/2023; chem 2018–2023 per section) inside `retrieved-data/`, to the live schema/quality.
- **Workstream 1 — identity:** give every row a stable unique key that does not collide distinct samples.
- **Workstream 2 — GSO lift:** raise micro `gso_code_canonical` coverage from ~17% toward ~55% using the existing learned map + category/swab derivation; emit a **gaps list** of still-uncoded sample-names for the user to map.
- **Workstream 3 — validity:** back-fill per-test limits from the same reference tables the live cleaner uses, re-derive `is_valid`; emit a **gaps list** of sections/tests with no limit table for the user to supply; leave genuinely unevaluable rows explicitly `null` + `not_evaluated`.
- Produce a **gaps report** the user fills via committed map files; re-running applies whatever is filled.

## Non-goals / anti-goals

- **Do NOT modify** `microbiology/cleaned/`, `chemistry/cleaned/`, the live dashboards, or `Lims-data-retrived/cleaned_recovery/` (the Phase-1 deliverable). All writes land under `retrieved-data/`.
- **Do NOT merge** the upgraded historical into live (deferred, separate project).
- **Do NOT guess** GSO codes or limits where the data/logic can't derive them — ask. A wrong code or limit silently flips a sample's compliance; a `not_evaluated` flag is honest.
- Do not re-clean 2024–2026 (archive copies of live) — leave as-is.

## Constraints

- Python 3.12 + pandas/pyarrow in `microbiology/.venv`.
- Reuse live logic, don't reimplement: `microbiology/scripts/enrich_gso.py` (learned map, category/swab derivation, GSO 1016 reference `microbiology/schemas/gso_1016_reference.yaml`) and the chem limit tables the live chem cleaner applies.
- Deterministic, re-runnable; idempotent given the same map files.

## The parts, as decided

### Workstream 1 — identity key (the "dedupe" that isn't)
Investigation showed the 48 within-year "duplicates" are **distinct samples sharing a reused barcode counter** (different products/dates), not true duplicates. So:
- Add a column **`row_uid`** = `f"{year}:{norm_barcode}:{sampling_date}"` for micro (and `f"{year}:{section}:{norm_sample_id}:{sampling_date}"` for chem) — a stable unique identity that disambiguates the collisions. Nothing is dropped.
- Keep `has_conflict` / the conflict report keyed as in A.
- Only if a residual pair is byte-identical across all fields → drop the extra (expected count: ~0).

### Workstream 2 — GSO lift (micro)
- Extend the enrichment to run on historical the two tiers that currently only run on 2024/2025: the **Tier-1/1b learned name→code map** (3,505/3,425 names mined from `data2024_long`) and the **category/swab derivation**. Auto-lift ≈ 17% → 55% (+~2,802 rows), zero manual work.
- Emit `retrieved-data/gaps/gso_uncoded.csv`: the still-uncoded sample-names grouped with row counts, most frequent first.
- **User fills** `retrieved-data/maps/gso_name_overrides.csv` (`sample_name,gso_code`) — a Tier-2 curation file. The builder applies it when present. Re-run lifts coverage further.
- Environmental swabs legitimately have no GSO code → mark them (category) rather than treat as a gap.

### Workstream 3 — validity via limit back-fill (chem)
**Reality check (verified):** the live chem cleaner does **not** join a reusable limit table — it reads `limit_ppm` / `*_limit_value` straight from each **raw source row** (`clean_chemistry.py:348`). Live has limits because the source sheets carried them per test; the recovered historical source did not. So **there is no in-repo table to auto-back-fill from for most sections** — the limits are genuinely missing data, and the bulk of this workstream is **user-supplied**. That is the "ask me the maps" loop, by design.
- Auto-fill only where a standard already exists in-repo: micro/GSO limits in `gso_1016_reference.yaml`, and the `chemistry/archive/misc/Water-analysis-specifications-copy.xlsx` spec for water. Apply those first.
- For every other section/test with no limit, emit `retrieved-data/gaps/limits_missing.csv` (section, test, distinct count, example products) ranked by row count, and **ask the user** to fill `retrieved-data/maps/limits_<section>.csv` (`test,limit,operator`). The builder applies whatever is present and re-derives.
- Re-derive `is_valid` by the existing rule: every evaluable test ≤ its limit → `True`; any exceedance → `False`; residual `validity_raw` verdict tokens (`below-min`/`above-max`) map directly.
- Rows with neither values nor limits after all fills → leave `is_valid = null`, `validity_status = not_evaluated` (honest, flagged). **Expect this to be a large share until the user fills the limit maps** — that is correct, not a failure.

## Data flow / outputs

Extend `retrieved-data/scripts/` with an upgrade stage (new module `upgrade_historical.py`, orchestrated from `build_retrieved.py` or run after it). Reads: recovered historical parquets, `enrich_gso.py` helpers, reference limit tables, and any user `maps/`. Writes (all under `retrieved-data/`):
- `data/{micro,chem}/*_<year>.parquet` — upgraded historical years (+ `row_uid`, lifted GSO, re-derived `is_valid`), overwriting the archive copies (git-ignored).
- `gaps/gso_uncoded.csv`, `gaps/limits_missing.csv` — what still needs the user.
- `maps/` — user-filled map files (committed once filled).
- `upgrade_summary.json` — before/after coverage + validity counts (committed).

## What's left to the builder

- Exact column plumbing and which `enrich_gso.py` functions to call for the historical pass.
- The precise limit-table source per chem section (locate what the live chem cleaner reads; if none exists in-repo, that section goes straight to the `limits_missing` gap list for the user).
- The `maps/` file formats above are the builder's to finalize if a better shape emerges, documented in the gaps CSVs' header.

## Open items for the user (the fill loop)
After the auto pass, the build produces the two gaps CSVs. The user supplies:
1. `maps/gso_name_overrides.csv` — codes for high-frequency uncoded product names.
2. `maps/limits_<section>.csv` — per-test limits for sections with no in-repo limit table.
The build is re-run; coverage/validity rise; whatever remains stays explicitly `not_evaluated`. This loop repeats until the user is satisfied — then (separate project) merge to live.
