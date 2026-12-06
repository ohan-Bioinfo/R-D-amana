# Pesticide-Residue MRL Conformity Agent — design spec

**Date:** 2026-12-01 · **Branch:** `pesticide-mrl-agent` (suggested) · **Status:** APPROVED (2026-12-01), spec-review corrections applied — building v1

**v1.1 revision (2026-12-02):** per user direction the tool is **standalone and
stateless** — no LIMS integration, no reading of historical chemistry data, and
**nothing is persisted**. The server-side approve/audit + saved-batches flow (§5,
§9) is **removed**; results are returned inline and shown in the browser (refresh
clears; a client-side CSV download replaces the saved report). The only persisted
state is the curated **learning**: a lightweight `/api/pesticide/learn` appends a
confirmed name/commodity match to `reference/*.csv`, and the page re-runs the same
file to resolve those rows. The page gains a pipeline figure and a reference panel.
The reference DB, matching, and strict-comparison rules engine are unchanged.

**v1.2 revision (2026-12-06): multi-source hierarchy.** The reference is now a
priority-ordered stack of **dated local snapshots**, each row carrying its own
`source`/`version`: **GSO 382:2021 (Middle East, primary) → EU Reg. 396/2005
(fallback) → default 0.01**. `ReferenceIndex` takes a list of sources and
`lookup` returns the first hit, so GSO overrides EU for the same pair; every
verdict records which source supplied the MRL (shown as a pill in the table).
EU enters as a snapshot like GSO did — and is now **shipped**: `build_eu_mrl.py`
ingests the official EU open-data MRL dataset (European Commission SANTE datalake,
`pesticide-residues-mrls-download`, CSV/NDJSON) → `eu_mrl.parquet` = **299,303
currently-applicable EU limits** (version `v3.0-2026-12`), keeping only
`applicability_text == "Applicable"`. No live query — a verdict must stay
reproducible against a fixed version. The checker auto-loads the EU snapshot when
present. The reference panel shows both
sources with their logos (GSO badge + EU emblem). **Known caveat:** EU uses
specific product names (e.g. "Apples") where GSO uses Codex groups ("Pome
fruits"); the commodity map must bridge both vocabularies as EU data lands —
unmatched commodities stay `needs_review`, never guessed.

**Input approach (confirmed):** v1 = specialist **uploads the machine results Excel**
and we parse/compare against local GSO data. Later phases may add snapshot-a-photo
or a direct machine link, and the online EU/UK sources. Build now against **local
data**, testable end-to-end, before touching any online retrieval.

## 1. Purpose & why

Give the chemistry lab a self-service page where a specialist **uploads an Excel of
new pesticide-residue results** (from LC-MS/MS and GC-MS/MS) and the system
**checks every result against the approved GSO 382:2021 MRLs**, issuing a
**conforming / non-conforming** verdict per result — then lets the specialist
review, correct name/commodity matches, override with a reason, and **approve**.

Why: result review today is manual — slow, inconsistent between analysts, and
with no record of *which* MRL value or version was applied. This standardises the
decision against one authoritative reference, cuts human error, speeds review, and
makes every verdict **reproducible and auditable**.

**Deliberate design choice:** the conformity decision is a **deterministic rules
engine**, not an LLM. The "intelligence" is confined to *suggesting* pesticide-name
and commodity matches for a human to confirm; it never decides conformity. This
keeps a regulatory decision pure, explainable, and offline — consistent with the
rest of this dashboard (stdlib server, assets inlined, runs with no internet).

Success = a specialist uploads a results sheet and gets, in one pass, a verdict
table where every matched result is judged correctly against GSO 382:2021 with its
MRL value and provenance shown; every unmatched pesticide/commodity is **flagged
for review, never silently guessed**; and the approved output + an audit record
are saved.

## 2. Scope

- **In (v1):** pesticide residues only. GSO 382:2021 as the sole MRL authority.
  Upload → check → review → approve → export, as a new page in the chemistry
  section. Strict-comparison decision rule.
- **Designed-in, not built (phase 2):** EU and UK MRL sources as dated snapshots.
  The reference DB carries `source` / `version` / `capture_date` from day one so
  these slot in as a pure add-on with no redesign.
- **Out:** other chemistry sections (heavy metals, aflatoxins, …) and other
  departments — same pattern reused later; reading raw instrument files directly
  (we read the specialist's exported Excel, one step downstream of the instrument);
  any write-back to LIMS; an LLM in the decision path.

## 3. The reference data (already in hand, converted & clean)

Source: `GSO_382_2021/` (converted from the regulation PDF). **5,350 MRL rows**,
590 substances × 376 commodities, across 4 regulatory tables:

| Table | Rows | Shape |
|---|---|---|
| General agricultural & food products | 4,856 | Substance × Commodity × MRL × Remark |
| Dates | 478 | Pesticide × MRL (commodity = Dates) |
| Infant/young-children food (MRL) | 5 | Pesticide × MRL |
| Infant/young-children food (prohibited) | 11 | Pesticide (presence forbidden) |

Data facts that drive the engine:
- **Units:** every MRL is `mg/Kg`/`mg/kg`; lab results are **ppm ≡ mg/kg** →
  no conversion, just strip the suffix to a float.
- **~1,000 rows** carry *"at or about the limit of determination"* — LOD-level
  limits ("must not be present above detection"), handled by strict comparison
  but **tagged** so the expert sees why the limit is so low.
- **~4 junk MRL values** (`undefined`, stray comma, blank) → flagged, never guessed.
- **Commodities are Codex-style groups** ("Citrus fruits", "Pome fruits", "Grapes",
  "Edible offal (mammalian)"…) → mapping a lab sample ("mango", "cucumber") to the
  right group is the main engineering task (§6.2).
- **Substances carry residue definitions** ("sum of X and Y, expressed as Z") →
  name matching is the other task (§6.1).

## 4. Inputs / outputs / layout

```
chemistry/pesticide_check/
  reference/
    gso_382_2021_mrl.csv          # committed — the master table (from GSO_382_2021_all.csv)
    gso_commodity_map.csv         # committed, curated — sample keyword/category -> GSO commodity group
    pesticide_aliases.csv         # committed, curated — uploaded pesticide name -> GSO substance
  scripts/
    build_mrl_db.py               # reference CSVs -> normalized reference parquet (+ source/version/capture_date)
    match.py                      # name + commodity normalization, alias lookup, fuzzy suggestions
    check.py                      # core rules engine: results batch -> verdicts (pure, deterministic). ALSO a CLI
                                  #   (check <xlsx> / approve <json>) runnable under the venv — see §5.
    tests/                        # unit + row-trace tests
  reference_db/
    gso_mrl_2021.parquet          # built reference (regenerated by build_mrl_db.py)
  batches/                        # [git-ignored] one dir per checked batch
    <batch_id>/ input.xlsx  verdicts.json  approved.xlsx  audit.json
pesticide_bridge.py               # repo root, stdlib-only — imported by server.py, subprocesses the venv (§5)
chemistry/reports/pesticide-check.html   # the upload / review / approve page (in ALLOW_PREFIX + nav-injected)
```

Scripts run on the existing shared venv:
`microbiology/.venv/bin/python chemistry/pesticide_check/scripts/build_mrl_db.py`
(pandas, openpyxl, pyarrow + `rapidfuzz` — new, add to the venv).

## 5. Server integration (verified against server.py + pipeline_bridge.py)

**Verified facts:** the dashboard is launched as `/usr/bin/python3 server.py`
(system interpreter, `requirements.txt` empty) — so **server.py cannot import
pandas/openpyxl/rapidfuzz in-process**; those live only in `microbiology/.venv`.
`server.py` already imports `pipeline_bridge` as a thin in-process module and that
module in turn **subprocesses** the heavy launcher. We mirror that exact split:

- **`pesticide_bridge.py`** (repo root, **stdlib-only**, imported by `server.py`):
  thin glue. For anything needing pandas it runs
  `microbiology/.venv/bin/python chemistry/pesticide_check/scripts/check.py <subcmd>`
  as a subprocess and relays the JSON on stdout. This is why `check.py` is both the
  rules library *and* a small CLI.
- `GET /chemistry/reports/pesticide-check.html` — the page lives under
  `chemistry/reports/`, which is already in `ALLOW_PREFIX` **and** `DELIVERABLE_PREFIX`,
  so it is served and gets the floating nav injected with no server change.
- `POST /api/pesticide/check` — JSON `{filename, xlsx_base64}` (base64 in JSON,
  reusing the existing JSON-POST style; avoids stdlib multipart). Bridge writes bytes
  to a temp file, runs `check.py check <file>`, returns the verdict JSON + `batch_id`.
- `POST /api/pesticide/approve` — `{batch_id, reviewer, overrides[], new_mappings[]}`;
  runs `check.py approve`; writes `approved.xlsx` + `audit.json`; persists confirmed
  name/commodity mappings back to the curated CSVs.
- `GET /api/pesticide/batches` — list saved batches (re-opening / history).

These four routes are added to `do_GET`/`do_POST` beside the existing
`/api/pipeline/*` branches.

**Reviewer identity:** `server.py` *has* a `/login` POST handler, a `USERS` dict and
an `_authed()` helper — but **auth is not enforced**: `do_GET` never checks the
cookie and the code comment states *"Open LAN dashboard — no sign-in."* There is thus
no reliable logged-in identity. So the approver's name is a **required typed field**
on the approve action, recorded in `audit.json`. (Flagged in §11.)

## 6. Matching (the only "intelligent" part — human confirms)

### 6.1 Pesticide name → GSO substance
Normalize (trim, case-fold, Arabic alef/hamza normalization, collapse punctuation,
strip parenthetical residue-definition tails for the match key). Then, in order:
1. Exact normalized match to a GSO substance.
2. Curated alias in `pesticide_aliases.csv` (grows every time a human confirms one).
3. `rapidfuzz` top-N **suggestions** (score shown) — **not auto-applied**.
No confident match → row verdict = **NEEDS REVIEW** with suggestions attached.

### 6.2 Sample → GSO commodity group (the crux)
The uploaded sheet must carry the sample's commodity/type (§8 — open question).
Map it to one of GSO 382's ~376 commodity groups via `gso_commodity_map.csv`.
**Scope correction (spec review):** the existing `chemistry/scripts/categories.py`
is only **13 coarse buckets** and defaults all pesticide samples to fruit/veg — it
*cannot* distinguish "Citrus fruits" from "Pome fruits", so it is **not** a usable
seed for the fine-grained map. `gso_commodity_map.csv` is therefore built **largely
from scratch** (specimen keyword → one Codex group); categories.py is used only to
supply raw keyword strings. Expect a **high human-review burden early**, falling as
the map accumulates confirmed mappings. Same ladder: exact → curated map → fuzzy
suggestion → **NEEDS REVIEW** (never guessed). Commodity routing also picks the
table: commodity = *Dates* → dates table; *infant food* → infant MRL + prohibited
list; otherwise the general table.

Confirmed matches from the review step are **written back** to the curated CSVs, so
the system gets more accurate with use (no ML, just an accumulating lookup).

## 7. Decision rule (strict comparison — user decision)

For each result row, after matching:

1. **ND / not-detected** (or value ≤ reporting limit) → **CONFORMING** (0 ≤ any MRL).
2. **Prohibited** substance for an infant-food commodity, detected above LOQ →
   **NON-CONFORMING** (presence forbidden), regardless of amount.
3. **MRL found** for (substance, commodity): `concentration > MRL` → **NON-CONFORMING**;
   `concentration ≤ MRL` → **CONFORMING** (at-or-below the limit is compliant).
4. **No MRL** for that (substance, commodity): apply the **default 0.01 mg/kg**
   (user decision) and compare as in (3); verdict is tagged `rule=default-0.01`.
5. **Unmatched** substance or commodity, or **junk MRL** → **NEEDS REVIEW** (never
   auto-judged).

No measurement-uncertainty allowance in v1 (strict). Every verdict records the
`rule` applied so the expert sees the basis.

### Provenance stamped on every verdict row
`sample_id, uploaded_pesticide, matched_substance, uploaded_commodity,
matched_commodity, concentration_ppm, mrl_value, mrl_source=GSO 382:2021,
mrl_version=2021, remark (e.g. LOD note), rule, verdict, needs_review,
match_score`. Plus, if the upload includes the LIMS-entered limit, a
**cross-reference flag** when it disagrees with the GSO MRL (value-add, non-blocking).

## 8. Expected upload schema (configurable, chem_pesticides.yaml-style aliases)

| Field | Example header | Required | Note |
|---|---|---|---|
| sample id | `Sample ID` | yes | row key |
| **commodity / sample type** | `Sample Type` / `Sample Name` | **yes** | **needed to pick the MRL — top open question §12** |
| pesticide name | `Detected Pesticide Name` | yes | matched per §6.1 |
| concentration (ppm) | `Concentration (ppm)` | yes | parsed to float; ND tokens recognised |
| analyzer | `Analyzer` | no | LC-MS/MS / GC-MS/MS — informational |
| LIMS limit | `Limit (ppm)` | no | cross-reference only (§7), never the authority |

Column names resolved through an alias map (same approach as the existing section
schemas); unknown/missing **required** columns → the upload is rejected with a clear
message naming the missing field, not a partial run.

## 9. The page (chemistry/reports/pesticide-check.html)

Self-contained, bilingual (AR/EN, `dir=rtl`), house palette/fonts inlined — matches
the existing chemistry pages; linked from `chemistry/index.html` portal grid. Flow:
1. **Upload** an .xlsx → spinner → verdict table.
2. **Verdict table**: per row — sample, pesticide (matched, with score), commodity
   (matched), concentration, GSO MRL + remark, rule, **verdict chip**
   (مطابق / غير مطابق / قيد المراجعة). Filter chips: All / Conforming / Non-conforming /
   Needs review. Counts summary at top.
3. **Review**: for NEEDS-REVIEW rows, pick from suggestions or type the correct GSO
   substance/commodity; optionally override any verdict **with a required reason**.
4. **Approve**: type reviewer name → saves `approved.xlsx` + `audit.json`, persists
   confirmed mappings. Download the approved workbook.

## 10. Testing

- `check.py` rule unit tests: each branch of §7 (ND, prohibited, over/under MRL,
  equal-to-MRL = conforming, default-0.01, unmatched → needs-review).
- `build_mrl_db.py`: row count == 5,350; MRL parse yields floats for all but the
  ~4 known junk rows (which are flagged); dates/infant/prohibited tables routed.
- `match.py`: known aliases resolve; a deliberately misspelled pesticide yields a
  sensible top suggestion and is **not** auto-applied; Arabic-form normalization.
- End-to-end: a small crafted upload (one conforming, one non-conforming, one ND,
  one prohibited-infant, one unmatched) traced by hand through to verdicts + audit.
- Server: `/api/pesticide/check` round-trips a base64 xlsx and returns verdicts;
  `/api/pesticide/approve` writes the two files and the mapping-backfill.

## 11. Risks / limitations (surfaced, not hidden)

- **Commodity mapping is best-effort and starts near-empty** — `categories.py`
  cannot seed the fine-grained Codex groups (§6.2), so the map is built from scratch
  and the early NEEDS-REVIEW rate will be high until it matures. This is the main
  accuracy risk; mitigated by human confirmation + accumulating map. Unmatched is
  shown, never guessed.
- **Residue-definition name matching** against 590 substances — fuzzy suggestions,
  human confirms; misses surface as NEEDS REVIEW.
- **No reviewer authentication** — approver name is typed, not verified (server has
  no sign-in). Acceptable for a LAN tool; note for later.
- **Default 0.01 for unlisted** is a policy choice — GSO/Codex may treat some
  unlisted cases differently; the value is configurable and the rule is stamped.
- **Strict comparison** gives no measurement-uncertainty benefit-of-the-doubt; this
  is intentional per decision, but means borderline results read as non-conforming.

## 12. Open questions for the specialist (do not block the build)

1. **Does the uploaded sheet carry the sample's commodity/type, and in which
   column?** Without it we cannot select the MRL. (Top blocker for real data —
   build proceeds with the assumed `Sample Type`/`Sample Name` alias.)
2. ND / below-reporting-limit — how is "not detected" written in the sheet
   (blank, `ND`, `< LOQ`, `0`)? We'll recognise the common tokens; confirm yours.
3. Should an approved batch also **feed the chemistry dashboard** (phase 2), or
   stay a standalone export for now? (Assumed standalone for v1.)

## 13. Out of scope (v1)

EU/UK snapshots (designed-in, phase 2); other sections/departments; direct
instrument-file ingestion; LIMS write-back; LLM-assisted matching or explanations
(phase 2, suggestions only); reviewer authentication.
