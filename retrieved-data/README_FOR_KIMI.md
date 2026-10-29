# Retrieved Data — implementer handoff

**Sub-project A (unified dataset + conflicts): DONE** (plan `docs/superpowers/plans/2026-10-28-retrieved-data.md`, spec `...2026-10-28-retrieved-data-design.md`) — audited, merged nothing to live.

**NOW implementing — Historical Upgrade (aside):**
**Plan:** `docs/superpowers/plans/2026-10-30-historical-upgrade.md`
**Design authority (read first):** `docs/superpowers/specs/2026-10-29-historical-upgrade-design.md`
Run `retrieved-data/scripts/build_retrieved.py` once before starting (the upgrade post-processes the archive copies it writes).

## Rules
- Branch: **`historical-integration`**. Work only here.
- Interpreter: **`microbiology/.venv/bin/python`** (pandas/pyarrow). No pytest — tests are plain-assert modules you run directly (`python .../test_build_retrieved.py`), printing `  ok <name>` per test.
- Follow the plan **task by task, TDD**: write the failing test, watch it fail, implement, watch it pass, commit. Do not skip the "watch it fail" step.
- **Never write outside `retrieved-data/`.** Do not touch `microbiology/cleaned/`, `chemistry/cleaned/`, or `Lims-data-retrived/`.
- Generated parquets are git-ignored (`retrieved-data/.gitignore`); commit the builder, tests, and `conflicts/conflicts_summary.json` only.

## What you're building
`retrieved-data/scripts/build_retrieved.py` (+ tests) that unifies recovered
(2018–2023) + live (2024–2026) cleaned parquets into one schema per lab per year
(`source`-tagged) and computes recovered-vs-live `is_valid` conflicts for 2024/25
(join with the `-R01` suffix stripped; recovered-null is `recovered_no_verdict`,
not a conflict).

## Gotchas (from the data)
- Live micro 2024 `sample_id` is a source-file junk id — the real key is `barcode`; live micro 2025 has **no** `barcode` column (use `sample_id`). `micro_key()` handles this: barcode else sample_id.
- For the conflict comparison, the recovered side is the **`Lims-data-retrived/_validation/`** 2024/25 files (not `cleaned_recovery`).
- 2022 is absent everywhere; chem 2021 is honey-only. Only assert years that exist.
- Expected (not bugs): micro `agree` ≫ `value_conflict`; chem `recovered_no_verdict` is large (VR2).

## When done
All plan tests green + the real build runs → **STOP and hand back for an independent audit.** Do not merge to any shared branch.
