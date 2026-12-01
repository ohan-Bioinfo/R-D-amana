# Pesticide-Residue MRL Conformity Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A chemistry-section web page where a specialist uploads an Excel of pesticide-residue results and gets a per-result conforming / non-conforming verdict against GSO 382:2021 MRLs, with human review + approval and a saved audit record.

**Architecture:** A deterministic rules engine + human-confirmed name/commodity matching (no LLM in the decision path). Heavy work (pandas/openpyxl/rapidfuzz) runs under `microbiology/.venv` via a `check.py` CLI; the stdlib `server.py` reaches it through a thin imported `pesticide_bridge.py` that subprocesses the venv — mirroring the existing `pipeline_bridge` split. The page is a self-contained HTML served from `chemistry/reports/`.

**Tech Stack:** Python 3 (stdlib for server/bridge; pandas + openpyxl + pyarrow + rapidfuzz in the venv), self-contained HTML/CSS/vanilla-JS, CSV/parquet reference data.

**Spec:** `docs/superpowers/specs/2026-12-01-pesticide-mrl-conformity-agent-design.md`

## Global Constraints

- Conformity verdict is **deterministic** — no LLM/network in the decision path.
- Units: lab ppm ≡ GSO mg/kg; **no conversion**, strip the suffix to a float.
- Decision rule is **strict**: `concentration > MRL` → non-conforming; `≤ MRL` → conforming.
- Unlisted (substance,commodity) → apply **default MRL = 0.01 mg/kg**, tag `rule=default-0.01`.
- Prohibited substance (infant-food list) detected above reporting limit → non-conforming regardless of amount.
- **Never guess** an unmatched substance/commodity or an unparseable MRL → verdict `needs_review`.
- Reuse `chemistry/scripts/_common.py` (`parse_nd_to_float`, ND/NA tokens, Arabic normalization) — do not reimplement.
- Server stays stdlib-only (`/usr/bin/python3`); all pandas work is subprocessed into the venv.
- Reference provenance on every verdict: `mrl_source="GSO 382:2021"`, `mrl_version="2021"`.
- Reviewer identity = required typed field (auth is not enforced).
- Page is self-contained, bilingual (AR/EN, `dir=rtl`), assets inlined — house style.

## Review Focus

- **Continuation rows** (blank `Sample ID`/`Sample Name`, multiple pesticides per sample) must forward-fill sample metadata before matching — else a sample's 2nd+ pesticides lose their commodity. → Task 4.
- **MRL token variants**: `mg/Kg` vs `mg/kg`, `Prohibited`, `undefined`, blank, and the thousands-comma `1,000 mg/Kg` (a 1000× trap) must parse to a float or be flagged — never silently mis-read. → Task 1.
- **Not-detected concentrations** written as `ND`, `N.D`, Arabic `غير موجود`, `<LOQ`, blank, or `0` must all resolve to conforming, not crash or read as a huge number. → Task 3.
- **Half-matched rows** (substance matched, commodity not — or vice versa) must be `needs_review`, never defaulted to 0.01 or auto-judged. → Task 3.
- **Bad upload** (not an .xlsx, or missing a required column) must be rejected with a message naming the problem, not a 500/stack trace. → Task 4 (+ Task 5 relay).

---

### Task 1: GSO reference-database builder

**Files:**
- Create: `chemistry/pesticide_check/reference/gso_382_2021_mrl.csv` (copy of the converted `GSO_382_2021_all.csv`)
- Create: `chemistry/pesticide_check/scripts/build_mrl_db.py`
- Create: `chemistry/pesticide_check/reference_db/gso_mrl_2021.parquet` (build output; committed)
- Test: `chemistry/pesticide_check/scripts/tests/test_build_mrl_db.py`

**Interfaces:**
- Produces: `parse_mrl(raw: str) -> tuple[float | None, bool, bool]` returning `(mrl_mgkg, is_prohibited, is_unparseable)`.
- Produces: a parquet with columns `category, substance, commodity, mrl_mgkg, mrl_raw, is_lod, is_prohibited, is_unparseable, remark, source, version`. No normalized columns here — normalization lives in `match.py` (Task 2) and is applied at load time by Task 3's `ReferenceIndex`, so Task 1 has no dependency on Task 2.

- [ ] **Step 1: Write failing tests** in `test_build_mrl_db.py`:
```python
def test_parse_mrl_basic():        assert parse_mrl("1 mg/Kg")   == (1.0, False, False)
def test_parse_mrl_case():         assert parse_mrl("0.01 mg/kg") == (0.01, False, False)
def test_parse_mrl_prohibited():   assert parse_mrl("Prohibited") == (None, True, False)
def test_parse_mrl_undefined():    assert parse_mrl("undefined")  == (None, False, True)
def test_parse_mrl_comma_trap():   assert parse_mrl("1,000 mg/Kg")== (None, False, True)  # never guess 1000 vs 1.0
def test_build_row_count():        assert len(build_dataframe(REF_CSV)) == 5350
def test_known_mrl_citrus():       # 2.4-D × Citrus fruits == 1.0 mg/kg
def test_lod_flag():               # 2.4-D × Eggs -> mrl 0.01, is_lod True (remark has "limit of determination")
def test_prohibited_row():         # "Aldrin and dieldrin..." -> is_prohibited True, mrl_mgkg None
```
- [ ] **Step 2: Run tests, verify they fail** — `../microbiology/.venv/bin/python -m pytest chemistry/pesticide_check/scripts/tests/test_build_mrl_db.py -v` → FAIL (module missing).
- [ ] **Step 3: Implement** `parse_mrl` and `build_dataframe(ref_csv_path) -> pd.DataFrame` in `build_mrl_db.py`, plus a `main()` that writes the parquet. `is_lod` = remark contains "limit of determination" (case-insensitive). Thousands-comma or any non-single-number body → `is_unparseable=True`, `mrl_mgkg=None`.
- [ ] **Step 4: Run tests, verify pass**; then run `main()` and confirm the parquet exists with 5350 rows.
- [ ] **Step 5: Commit** — `feat(pesticide): GSO 382:2021 MRL reference builder + parquet`.

---

### Task 2: Matching module (name + commodity, human-confirmed)

**Files:**
- Create: `chemistry/pesticide_check/scripts/match.py`
- Create: `chemistry/pesticide_check/reference/pesticide_aliases.csv` (seed: header `uploaded,gso_substance`, a few known aliases)
- Create: `chemistry/pesticide_check/reference/gso_commodity_map.csv` (seed: header `keyword,gso_commodity`, e.g. `orange→Citrus fruits`, `lemon→Citrus fruits`, `egg→Eggs`, `date→Dates`)
- Test: `chemistry/pesticide_check/scripts/tests/test_match.py`
- Add dependency: `../microbiology/.venv/bin/pip install rapidfuzz`

**Interfaces:**
- Produces: `normalize_name(s: str) -> str` and `normalize_commodity(s: str) -> str` (trim, casefold, Arabic alef/hamza fold via `_common`, collapse punctuation/whitespace, drop parenthetical residue-definition tails for the key).
- Produces: `MatchResult = {"matched": str | None, "score": float, "suggestions": list[tuple[str, float]]}`.
- Produces: `match_substance(raw: str, choices: list[str], aliases: dict[str,str]) -> MatchResult`.
- Produces: `match_commodity(sample_category: str, sample_name: str, choices: list[str], cmap: dict[str,str]) -> MatchResult`.

- [ ] **Step 1: Write failing tests** in `test_match.py`:
```python
def test_exact_substance():     # "Abamectin" in choices -> matched "Abamectin", score 100
def test_alias_substance():     # alias "24D" -> "2.4-D"
def test_misspelling_suggests_not_applies():  # "Abamactin" -> matched None, suggestions[0][0]=="Abamectin", score<100
def test_arabic_fold():         # normalize_name("أبامكتين") == normalize_name("ابامكتين")
def test_commodity_keyword():   # sample_name "Orange" -> matched "Citrus fruits"
def test_commodity_unmatched(): # sample_name "Rocket leaves", no map hit -> matched None, suggestions present
```
- [ ] **Step 2: Run tests, verify fail.**
- [ ] **Step 3: Implement** the normalizers (delegating Arabic/number folding to `_common`), alias/map exact lookup first, then `rapidfuzz.process.extract` for suggestions. A confident match requires exact/alias hit **or** fuzzy score ≥ 95; otherwise `matched=None` with top-N suggestions (never auto-apply).
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit** — `feat(pesticide): name/commodity matching with human-confirmed suggestions`.

---

### Task 3: Rules engine (`check_result`)

**Files:**
- Create: `chemistry/pesticide_check/scripts/check.py` (core function only this task)
- Test: `chemistry/pesticide_check/scripts/tests/test_check.py`

**Interfaces:**
- Consumes: Task 1 parquet rows, Task 2 `MatchResult`.
- Produces: `check_result(conc_ppm: float | None, is_nd: bool, subj: MatchResult, comm: MatchResult, ref: ReferenceIndex, default_mrl: float = 0.01) -> dict` with keys `verdict` ∈ `{"conforming","non_conforming","needs_review"}`, `rule`, `mrl_value`, `mrl_source`, `mrl_version`, `remark`, `needs_review` (bool), `reason`.
- Produces: `ReferenceIndex.lookup(substance: str, commodity: str) -> row | None` and `.is_prohibited(substance, commodity) -> bool`, built from the Task 1 parquet.

- [ ] **Step 1: Write failing tests** in `test_check.py` (build a tiny in-memory `ReferenceIndex` from fixture rows: 2.4-D×Citrus=1.0, 2.4-D×Eggs=0.01, Aldrin…=prohibited):
```python
def test_nd_conforming():         # is_nd=True -> conforming, rule="nd"
def test_over_limit():            # conc 2.0 vs MRL 1.0 (2.4-D×Citrus) -> non_conforming, rule="mrl"
def test_at_limit_conforming():   # conc 1.0 vs 1.0 -> conforming
def test_default_when_unlisted(): # matched substance+commodity but no ref row -> rule="default-0.01", conc 0.05 -> non_conforming
def test_prohibited_detected():   # prohibited substance, conc 0.001>0 -> non_conforming, rule="prohibited"
def test_unmatched_substance():   # subj.matched None -> needs_review, verdict "needs_review"
def test_unmatched_commodity():   # comm.matched None (subj ok) -> needs_review (NOT defaulted)
```
- [ ] **Step 2: Run tests, verify fail.**
- [ ] **Step 3: Implement** `ReferenceIndex` and `check_result` following §7 of the spec, in order: needs_review (either match missing) → nd → prohibited → mrl lookup → default-0.01. Carry `remark` and `is_lod` note into `reason`.
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit** — `feat(pesticide): strict-comparison rules engine`.

---

### Task 4: Batch runner + CLI (`check <xlsx>`, `approve <json>`)

**Files:**
- Modify: `chemistry/pesticide_check/scripts/check.py` (add `run_batch`, `approve_batch`, `main`/argv)
- Create: `chemistry/pesticide_check/scripts/tests/test_batch.py`
- Create test fixture: `chemistry/pesticide_check/scripts/tests/fixtures/sample_results.xlsx` (built in-test via openpyxl)
- Batches dir (runtime, git-ignored): `chemistry/pesticide_check/batches/<batch_id>/`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces: `run_batch(xlsx_path: str) -> dict` = `{"batch_id": str, "rows": [verdict dict + sample fields], "summary": {"conforming":n,"non_conforming":n,"needs_review":n}}`; also writes `batches/<id>/input.xlsx` and `verdicts.json`.
- Produces: `approve_batch(payload: dict) -> dict` writing `approved.xlsx` + `audit.json`, appending confirmed `new_mappings` to the curated CSVs.
- Column resolution uses the alias lists from `chem_pesticides.yaml` style (`Sample ID`, `Sample Name`, `Sample Category`, `Detected Pesticide Name`, `Concentration (ppm)`, optional `Analyzer Instrument`, `Limit (ppm)`); forward-fill blank `Sample ID`/`Sample Name`/`Sample Category` on continuation rows.
- CLI: `python check.py check <xlsx>` prints `run_batch` JSON; `python check.py approve <json-file>` prints `approve_batch` JSON.

- [ ] **Step 1: Write failing tests** in `test_batch.py` — build an xlsx fixture with 5 rows (one conforming citrus, one over-limit citrus, one ND, one prohibited infant-food, one unknown pesticide) incl. a continuation row (blank Sample ID) sharing the prior sample's commodity:
```python
def test_run_batch_summary():      # counts == {conforming:2, non_conforming:2, needs_review:1}
def test_continuation_forward_fill():  # 2nd pesticide of sample inherits commodity "Citrus fruits"
def test_missing_required_column_rejected():  # xlsx without Concentration -> raises/returns error naming the column
def test_non_xlsx_rejected():      # .txt path -> clean error, no traceback
def test_approve_writes_audit():   # approve_batch writes audit.json with reviewer + timestamp + overrides
def test_approve_appends_mapping():# a new_mapping lands in gso_commodity_map.csv
```
- [ ] **Step 2: Run tests, verify fail.**
- [ ] **Step 3: Implement** `run_batch`/`approve_batch`/argv. ND via `_common.parse_nd_to_float`. `batch_id` = `time.strftime("%Y%m%dT%H%M%S")` + short counter. Missing required column or unreadable file → structured `{"error": "..."}` (CLI exits non-zero), never a bare traceback.
- [ ] **Step 4: Run tests, verify pass.**
- [ ] **Step 5: Commit** — `feat(pesticide): batch runner, approve/audit, CLI`.

---

### Task 5: Stdlib bridge (`pesticide_bridge.py`)

**Files:**
- Create: `pesticide_bridge.py` (repo root, stdlib only)
- Test: `tests/test_pesticide_bridge.py`

**Interfaces:**
- Consumes: Task 4 CLI.
- Produces: `check(xlsx_bytes: bytes, filename: str) -> tuple[int, dict]`, `approve(payload: dict) -> tuple[int, dict]`, `batches() -> list[dict]`. Each writes a temp file as needed, runs `VENV/bin/python chemistry/pesticide_check/scripts/check.py <subcmd> <arg>` via `subprocess.run`, parses stdout JSON. Non-zero exit or bad JSON → `(500, {"error": ...})`; the Task-4 structured error → `(400, error)`.

- [ ] **Step 1: Write failing test** `test_pesticide_bridge.py::test_check_roundtrip` — read the Task-4 fixture bytes, call `check(bytes, "sample_results.xlsx")`, assert `code==200` and `dict["summary"]["needs_review"]==1`.
- [ ] **Step 2: Run test, verify fail.**
- [ ] **Step 3: Implement** the three functions; locate the venv via a module constant `VENV = Path(__file__).parent/"microbiology/.venv/bin/python"`.
- [ ] **Step 4: Run test, verify pass.**
- [ ] **Step 5: Commit** — `feat(pesticide): stdlib server bridge to venv CLI`.

---

### Task 6: Server routes

**Files:**
- Modify: `server.py` (`do_GET` + `do_POST`, beside the `/api/pipeline/*` branches; import `pesticide_bridge as pest`)
- Test: `tests/test_server_pesticide.py`

**Interfaces:**
- Consumes: Task 5.
- Adds routes: `POST /api/pesticide/check` (JSON `{filename, xlsx_base64}` → `pest.check`), `POST /api/pesticide/approve` (→ `pest.approve`), `GET /api/pesticide/batches` (→ `pest.batches`). The page itself (`chemistry/reports/pesticide-check.html`) needs **no** new route — already in `ALLOW_PREFIX`.

- [ ] **Step 1: Write failing test** — start the handler (or call a thin request helper), POST a base64-encoded fixture to `/api/pesticide/check`, assert `200` and JSON has `summary`. (If full HTTP harness is heavy, test the dispatch helper that maps path+body → `pest.*` return.)
- [ ] **Step 2: Run test, verify fail.**
- [ ] **Step 3: Implement** the three branches: decode base64, call the bridge, `self._json(code, payload)`. Invalid JSON/base64 → `self._json(400, {...})`.
- [ ] **Step 4: Run test, verify pass.**
- [ ] **Step 5: Commit** — `feat(pesticide): server API routes`.

---

### Task 7: The upload/review/approve page + portal link

**Files:**
- Create: `chemistry/reports/pesticide-check.html` (self-contained)
- Modify: `build_landing.py` (add a portal card/link to the page from `chemistry/index.html`)
- Test: `tests/test_pesticide_page.py` (static assertions) + a manual browser smoke-test checklist

**Interfaces:**
- Consumes: Task 6 routes. Vanilla JS `fetch` with base64 of the chosen file.

- [ ] **Step 1: Write failing test** `test_pesticide_page.py` — assert the file exists and contains the upload input, the three filter chips, the verdict-table container, the reviewer-name field, and `dir="rtl"`; assert `build_landing.py` output links to `reports/pesticide-check.html`.
- [ ] **Step 2: Run test, verify fail.**
- [ ] **Step 3: Implement** the page (house palette/fonts inlined): file picker → `POST /api/pesticide/check` → render table (sample, pesticide+score, commodity, conc, GSO MRL+remark, rule, verdict chip مطابق/غير مطابق/قيد المراجعة), filter chips + counts, per-needs-review mapping controls + per-row override-with-reason, reviewer-name field → `POST /api/pesticide/approve` → download `approved.xlsx`. Add the portal card in `build_landing.py`; rebuild landing.
- [ ] **Step 4: Run test, verify pass**; run `../microbiology/.venv/bin/python build_landing.py` and confirm the link renders.
- [ ] **Step 5: Commit** — `feat(pesticide): upload/review/approve page + portal link`.

---

### Task 8: End-to-end smoke + docs

**Files:**
- Modify: `.gitignore` (ignore `chemistry/pesticide_check/batches/`)
- Create: `chemistry/pesticide_check/README.md` (run/build steps, data provenance, how to extend to EU/UK)

- [ ] **Step 1:** Start the server locally (`PORT=8080 /usr/bin/python3 server.py`), open `/chemistry/reports/pesticide-check.html`, upload the fixture, confirm the five verdicts render and approve writes `approved.xlsx` + `audit.json`.
- [ ] **Step 2:** Run the whole test suite: `../microbiology/.venv/bin/python -m pytest chemistry/pesticide_check -v` → all pass.
- [ ] **Step 3: Commit** — `docs(pesticide): README + gitignore batches; v1 complete`.
