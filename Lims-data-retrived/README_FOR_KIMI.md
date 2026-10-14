# LIMS Recovery — Handoff for Kimi

You are implementing a data-cleaning pipeline. **Everything you need is written down.** Read
the two documents below in full before touching code, then execute the plan task-by-task.

## Read these first (in order)

1. **Spec (the "why" and decisions):**
   `docs/superpowers/specs/2026-09-29-lims-recovery-clean-split-design.md`
2. **Implementation plan (the "how" — step-by-step, TDD):**
   `docs/superpowers/plans/2026-10-14-lims-recovery-clean-split.md`

The plan is self-contained: exact file paths, column lists, dtypes, derivation rules, and a
test for every task. Follow it in order (Task 1 → Task 8). Each task ends with its own test
and a commit.

## What this project does (one paragraph)

`LIMS_Recovery_Master.xlsx` in this folder is a full dump of the live SENAITE LIMS database
(2018–2026). The existing dashboards only have 2024 + 2025 cleaned data. Your job: clean the
recovery, split it into **microbiology** and **chemistry** at the result level, and emit
parquet files **matching the existing cleaned schema** for the years not yet cleaned —
**2018, 2019, 2020, 2021, 2023**. You also run 2024/2025 through the same transformer into
`_validation/` and reconcile against the existing cleaned data to prove correctness. You do
**not** merge anything into the live data — that is a separate later phase.

## Hard rules (repeated from the plan's Global Constraints — do not violate)

- **Interpreter (there is NO `python`/`pytest` on PATH):**
  `/home/lab/storage/Data-Analysis-Muhannad/microbiology/.venv/bin/python`
- **Never `pip install`.** Deps present: pandas 3.0.2, pyarrow 24, PyYAML.
- **Never write to** `microbiology/cleaned/` or `chemistry/cleaned/` — read-only references.
- **All new files** go under `Lims-data-retrived/`.
- **Reuse, don't rewrite** the reference assets (GSO reference, `categories.py`, `sectors.py`,
  `_common.py`, `chem_*.yaml`). Import them; do not edit them.
- **Keep every record**; add a `review_state` column. Never silently drop rows.
- **Tests are plain `assert` scripts** run with the venv python (repo convention), e.g.
  `./microbiology/.venv/bin/python Lims-data-retrived/scripts/tests/test_section_map.py`
- **Git:** Task 1 creates branch `lims-recovery-clean`. Commit after each task. End every
  commit message with:
  `Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>`
- **Determinism:** re-running a script must produce byte-identical parquets (sort by SampleID
  before writing).

## Two things already done for you

- `_raw_parquet/` (the per-sheet cache) already exists from exploration. Task 1 re-verifies it;
  it's idempotent, so just run it.
- The curated Category→section counts, the verified join key, and verdict semantics are in the
  plan's **"Reference facts"** block — your tests assert against those numbers, so a wrong
  transformer fails loudly. Trust them.

## One caveat to handle carefully (Task 4)

The chemistry keyword crosswalk (`keyword_crosswalk.py`) ships with only the *confirmed*
analyte mappings and `# COMPLETE from YAML` markers. This is intentional. For each fixed-panel
section (heavy_metals, aflatoxins, honey, water_analysis, food_chemistry):
1. Run the exploration command in Task 4 Step 1 to list the real `Keyword`/`Analysis` values.
2. Open the matching `chemistry/schemas/chem_<section>.yaml`, read its `tests:` list.
3. Map every recovery `Keyword` to the schema's `result:` key.
4. `coverage(section)` must return an empty `unmapped` list — the test enforces it.

Do not add a silent fallback. If a category or analyte is genuinely unmappable, stop and record
it in `NOTES.md`.

## When you're done

The plan's **"Final deliverables checklist"** is your definition of done. In particular:
`RECONCILIATION.md` must end with `GATE: PASS`, **or** every residual disagreement must be
explained in writing there. Don't fudge numbers to pass the gate.

## If something in the plan is wrong or impossible

The plan was written from verified exploration, but if reality contradicts it (a count is off,
an import fails, a schema column is missing), **stop and report** rather than inventing a
workaround — a contradiction usually means an upstream assumption needs revisiting. Note it,
and raise it.
