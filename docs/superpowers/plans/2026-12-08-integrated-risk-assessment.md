# Integrated Risk Assessment Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a wall-mounted, auto-refreshing dashboard that turns the unified 2024–2026 microbiology + chemistry record into sector-level risk intelligence and a next-cycle sampling plan.

**Architecture:** A Python aggregation module (`risk_model.py`) reads the existing cleaned parquets, deduplicates chemistry to unique samples, maps the five Arabic branch sectors to English, and returns a single JSON payload. A builder (`build_risk_dashboard.py`) injects that payload into a self-contained dark-theme HTML template (ported from the approved mockup) and writes one file to `departments/risk/reports/`. Served by the existing `server.py`; linked from the landing hub. No hard-coded numbers — everything recomputes from parquets, the house pattern.

**Tech Stack:** Python 3.12 + pandas (via `departments/microbiology/.venv/bin/python`); self-contained HTML/CSS/vanilla-JS; plain-assert tests (no pytest); stdlib `server.py`.

**Spec:** `docs/superpowers/specs/2026-12-08-integrated-risk-assessment-design.md`

## Global Constraints

- Unit of analysis = **unique physical samples** (39,139): micro one row/sample; chem deduped by `sample_id`, non-compliant if it fails **any** section.
- The **five** sectors are Arabic branch strings mapped to English: `فرع أمانة في المنطقة الوسطى`→Central, `فرع أمانة في الشرق`→East, `فرع أمانة في الشمال`→North, `فرع أمانة في الغرب`→West, `فرع أمانة في الجنوب`→South. Any other value (incl. null) is **unassigned**, never a 6th sector.
- Non-compliant = `is_valid == False`; denominator is verdict-**known** rows only (`is_valid` not null).
- Risk level: NC ≥20% HIGH, 12–20% MODERATE, <12% LOW — **overridden to INSUFFICIENT when coverage <10%**.
- Priority = `0.5·(nc_pct/maxNC) + 0.5·(1 − cov/maxCov)`; weighting shown on-screen.
- No hard-coded sample counts in the HTML; all figures come from the injected payload.
- Run all Python with `departments/microbiology/.venv/bin/python`.
- Theme: dark control-room. Micro + chem only (no genome).

## Review Focus

- **Sector value outside the five branches** (future "Special"/unmapped/null) → must fall into `unassigned`, not crash or create a 6th sector. *(Task 1 test)*
- **Chem sample failing one section, passing another** → counted once, non-compliant. *(Task 1 test)*
- **Verdict-unknown sample** (`is_valid` all null) → included in totals and coverage, excluded from the NC denominator. *(Task 1 test)*
- **Empty / zero-known sector or maxCov=0** → `nc_pct` and `priority` return 0.0, no ZeroDivisionError. *(Task 1 test)*
- **Allocation at slider extremes** → per-sector allocations are non-negative and sum to the target (±rounding). *(Task 1 test on `allocate`)*

---

### Task 1: Aggregation & risk model (`risk_model.py`)

**Files:**
- Create: `departments/risk/scripts/risk_model.py`
- Test: `departments/risk/scripts/tests/test_risk_model.py`

**Interfaces:**
- Consumes: cleaned parquets `departments/microbiology/cleaned/data<YYYY>.parquet` (one row/sample; cols `sample_id, sector, is_valid`, `year` optional) and `departments/chemistry/cleaned/chem_*_<YYYY>.parquet` (cols `sample_id, sector, is_valid`; year parsed from filename).
- Produces:
  - `SECTOR_EN: dict[str, str]` — the 5 Arabic→English map above.
  - `load_samples(root: Path) -> pandas.DataFrame` — unified unique-sample frame, columns `sample_id, dept('micro'|'chem'), en(str|None), nc(bool), known(bool), year(int|None)`. Chem rows grouped by `sample_id`: `sector`=first non-null, `nc`=any `is_valid==False`, `known`=any `is_valid` not-null, `year`=min.
  - `nc_pct(nc: int, known: int) -> float` — `round(100*nc/known,1)` or `0.0` if `known==0`.
  - `priority(nc_p: float, cov: float, max_nc: float, max_cov: float) -> float` — formula above; `0.0` if `max_nc==0 or max_cov==0`.
  - `allocate(sectors: list[dict], target: int) -> dict[str,int]` — `{en: round(target*priority/Σpriority)}`; `{}` if Σpriority==0.
  - `build_payload(root: Path) -> dict` — the full payload (schema below).

Payload schema:
```
{ total, micro, chem, located, unlocated, nc_total, known, nc_pct,     # ints/float
  sectors:[ {ar, en, total, micro, chem, nc, known, nc_pct, cov, priority} ],  # 5, located
  unassigned:{ total, micro, chem, nc, known, nc_pct },                 # off-map bucket
  years:[ {year, total, micro, chem, nc, known, nc_pct} ] }
```

- [ ] **Step 1: Write failing tests** in `test_risk_model.py` (plain-assert, `if __name__=="__main__"` runner printing `ok <name>`). Build tiny in-memory DataFrames (not real parquets) and call the pure helpers:

```python
def test_chem_sample_failing_one_section_is_noncompliant_once():
    # one sample_id, two section-rows: pass + fail  -> nc True, counted once
    df = mk_chem([("S1", True), ("S1", False)])
    s = collapse_chem(df)
    assert len(s) == 1 and bool(s.iloc[0]["nc"]) is True

def test_unknown_verdict_excluded_from_denominator():
    assert nc_pct(nc=0, known=0) == 0.0

def test_priority_zero_when_no_spread():
    assert priority(10.0, 10.0, 0.0, 0.0) == 0.0

def test_unmapped_sector_is_unassigned():
    assert SECTOR_EN.get("فرع أمانة في مكان آخر") is None

def test_allocate_sums_to_target_and_nonnegative():
    secs = [{"en":"A","nc_pct":22,"cov":5},{"en":"B","nc_pct":8,"cov":40}]
    a = allocate(_with_priority(secs), 1000)
    assert all(v >= 0 for v in a.values()) and abs(sum(a.values())-1000) <= 2
```
(Expose `collapse_chem(df)` and `_with_priority(secs)` as small helpers so the unit tests avoid disk.)

- [ ] **Step 2: Run** `departments/microbiology/.venv/bin/python departments/risk/scripts/tests/test_risk_model.py` — expect failures (module/functions missing).
- [ ] **Step 3: Implement** `risk_model.py` with the signatures in Interfaces. `ROOT = Path(__file__).resolve().parents[2]` (scripts→risk→repo root is parents[2]). `load_samples` globs micro `data[0-9][0-9][0-9][0-9].parquet` and chem `chem_*_[0-9][0-9][0-9][0-9].parquet`.
- [ ] **Step 4: Run** the test file — expect all `ok`.
- [ ] **Step 5: Smoke-check real data:** run a one-liner that prints `build_payload(ROOT)` totals; confirm `total==39139`, `located==34379`, `chem==12968`, sector order Central/West/East/North/South. (Investigate, don't blindly adjust tests, if off.)
- [ ] **Step 6: Commit** `feat(risk): sample-level aggregation + risk model`.

---

### Task 2: Dashboard template (`risk_template.html`)

**Files:**
- Create: `departments/risk/app/risk_template.html`
- Reference (port from): `departments/microbiology/reports/risk_assessment_mockup.html`

**Interfaces:**
- Consumes: a single `const DATA = __DATA__;` placeholder, filled by Task 3.
- Produces: a self-contained page (inline CSS+JS, no external requests) rendering the five sections from `DATA`.

- [ ] **Step 1:** Copy the mockup's markup/CSS/JS into the template; keep the dark control-room theme. Leave `const DATA = __DATA__;` as the only data source (remove any inlined numbers).
- [ ] **Step 2:** Remove the `MOCKUP` tag; set `<title>Integrated Risk Assessment — Riyadh Amanah</title>`.
- [ ] **Step 3:** Add the **off-map "Unassigned / insufficient data" tile** beside the map, rendered from `DATA.unassigned` (count + micro/chem split + "no sector — excluded from sector risk"). This is the item the design requires so the 4,760 grey samples are never hidden.
- [ ] **Step 4:** Add **auto-refresh**: `<meta http-equiv="refresh" content="900">` (15 min) for the wall, plus keep the live clock.
- [ ] **Step 5:** Make `allocate` in the planner JS mirror `risk_model.allocate` (proportional to `s.priority`, micro-deficit tilt for sectors with micro/total<0.2).
- [ ] **Step 6:** Add a **CSV export** button (design §6) — one vanilla-JS handler that serializes the sector table (en, total, micro, chem, nc, nc_pct, cov) + the current planner allocation to a `data:text/csv` download. No library.
- [ ] **Step 7: Verify** no leftover hard numbers and the placeholder is intact: `grep -c "__DATA__" template` ==1; `grep -c "MOCKUP" template` ==0. Commit `feat(risk): dashboard HTML template`.

**Scope note (v1):** Live **year/dept/sector filtering** (design §4.4) is **deferred to a fast-follow**. v1 shows the all-years integrated view plus the annual-trend panel (which carries the year dimension). Reason: client-side filtering needs a sector×year×dept cross-tab payload — a real increment that shouldn't delay the wall display. Flagged to the user at handoff.

---

### Task 3: Builder (`build_risk_dashboard.py`)

**Files:**
- Create: `departments/risk/scripts/build_risk_dashboard.py`
- Test: `departments/risk/scripts/tests/test_build_risk_dashboard.py`

**Interfaces:**
- Consumes: `risk_model.build_payload`, `risk_model.ROOT`, and `app/risk_template.html`.
- Produces: writes `departments/risk/reports/risk_dashboard.html`; `main() -> Path` returns the output path.

- [ ] **Step 1: Write failing test:** call `main()`, then assert the output file exists, contains no literal `__DATA__`, and contains `"total": 39139` and `Central`.

```python
def test_build_writes_inlined_report():
    out = build.main()
    html = out.read_text(encoding="utf-8")
    assert "__DATA__" not in html
    assert '"total": 39139' in html and "Central" in html
```

- [ ] **Step 2: Run** the test — expect failure (no builder).
- [ ] **Step 3: Implement** `main()`: `payload = build_payload(ROOT)`; read template; assert exactly one `__DATA__`; `html = template.replace("__DATA__", json.dumps(payload, ensure_ascii=False))`; write to `ROOT/"departments"/"risk"/"reports"/"risk_dashboard.html"` (mkdir parents); print `wrote <path> (<kb> KB, <total> samples)`.
- [ ] **Step 4: Run** the test — expect PASS.
- [ ] **Step 5: Commit** `feat(risk): dashboard builder`.

---

### Task 4: Serve + landing hub wiring, final verify

**Files:**
- Modify: `server.py:37` (ALLOW_PREFIX)
- Modify: `build_landing.py` (root card grid, near line 629 after the existing extra card)

**Interfaces:**
- Consumes: the built `departments/risk/reports/risk_dashboard.html`.

- [ ] **Step 1:** Add `"departments/risk/reports/"` to the `ALLOW_PREFIX` tuple in `server.py`.
- [ ] **Step 2:** Add a standalone `<a class="lab risk" href="departments/risk/reports/risk_dashboard.html">` card to the root grid in `build_landing.py` (model on the existing non-lab card ~line 629; headline `39,139 samples · 5 sectors · risk & sampling`, Arabic `تقييم المخاطر والتخطيط للعينات`). Hard-coded headline is acceptable (house pattern); add a `# keep in sync with risk_model` comment.
- [ ] **Step 3: Rebuild** landing: `departments/microbiology/.venv/bin/python build_landing.py`; `grep -c "class=\"lab risk\"" index.html` ==1.
- [ ] **Step 4: Build** the risk dashboard: `departments/microbiology/.venv/bin/python departments/risk/scripts/build_risk_dashboard.py`.
- [ ] **Step 5: Run the whole test suite** for this feature: both test files under `departments/risk/scripts/tests/` — all `ok`.
- [ ] **Step 6: Restart + serve-verify:** `fuser -k 8080/tcp; setsid bash deploy/start-dashboard.sh`; `curl -s -o /dev/null -w "%{http_code}" .../departments/risk/reports/risk_dashboard.html` ==200, and landing `/index.html` ==200.
- [ ] **Step 7: Commit** `feat(risk): serve + landing card + build` and report the served Tailscale/LAN URLs.

---

## Notes for the executor
- The approved mockup at `departments/microbiology/reports/risk_assessment_mockup.html` is the visual reference for Task 2 and is a **throwaway** — do not wire it into the landing; the real page is `departments/risk/reports/risk_dashboard.html`. Leave the mockup in place (useful for side-by-side) or delete it in Task 4; either is fine.
- Still-grey after recovery (populate the unassigned tile): micro-2026 Apr–Oct and all chem-2026 (not in the SENAITE master). This is expected, not a bug.
