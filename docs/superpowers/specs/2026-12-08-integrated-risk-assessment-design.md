# Integrated Risk Assessment Dashboard — Design

**Date:** 2026-12-08
**Status:** Draft for approval
**Author:** Claude (with Muhannad)
**Mockup:** `departments/microbiology/reports/risk_assessment_mockup.html` (served on :8080)

---

## 1. Intent & the why

The lab runs two departments — Microbiology and Chemistry — that have, between
2024 and 2026, produced **42,324 sample records** across the **five municipal
sectors of Riyadh Amanah** (Central, East, North, West, South). Today those
numbers live in two separate dashboards and tell you *what happened*. They do
not tell management *where to sample next*.

This dashboard turns the combined historical record into **geographical risk
intelligence**: one wall-mounted screen in the lab that answers five questions
at a glance —

1. Where have we sampled, and how much, per sector?
2. What share of each sector's samples failed (non-compliance)?
3. Which sectors are highest-risk?
4. Which sectors are under-sampled or have *no reliable data* (not "safe by default")?
5. Where should the next sampling cycle go, and in what micro/chem mix?

It is a **decision-support board**, not another report.

**Why now:** 2026 data is freshly integrated (micro 5,290, chem 277), the
2024–2026 record is finally unified and sector-tagged, and the lab wants a
standing wall display to drive sampling strategy for the next cycle.

---

## 2. What the data actually supports (the honest baseline)

This design is built on *our* numbers, not a generic national-GIS template.
**Unit = unique physical samples** (decision locked): micro is one row per
sample; chem is deduped across assay sections (a sample that failed *any*
section counts as non-compliant). The raw chem store holds 16,153 *test-events*
across 12,968 unique samples — we count the 12,968.

Figures below are **post location-recovery** (micro-2024 recall run 2026-12-08,
`recover_locations.py 2024` → 99% of 2024 micro and chem-2024 pesticides now
located):

| Sector | Samples | Micro | Chem | NC % | Coverage % |
|---|---|---|---|---|---|
| Central | 12,324 | 7,980 | 4,344 | 19 | 36 |
| West | 8,572 | 5,213 | 3,359 | **21** | 25 |
| East | 6,856 | 5,178 | 1,678 | **23** | 20 |
| North | 4,646 | 3,070 | 1,576 | 21 | 14 |
| South | 1,981 | 879 | 1,102 | 17 | **6** |

**Totals:** 39,139 unique samples (micro 26,171 + chem 12,968) · **34,379
located (88%)** · **4,760 grey / unassigned (12%)**.

Recovery note: before the recall, located was only 60% and West read as
8% NC / low-risk — an artifact of 2024 being unlocated. With 2024 recovered,
West is correctly a 21%-NC, high-volume sector. This is why gap-recovery runs
*before* launch.

### Hard constraints this imposes
- **Scope is Riyadh Amanah (one city), 5 municipal sectors** — not a country, not
  8 compass sectors. The schematic map reflects that.
- **No per-sample lat/long exists.** Location is sector + municipality only.
  The map is a **sector choropleth** (click a sector → panel), *not* pin-drops.
- **40% of records are unlocated** and must render as an explicit **grey
  "insufficient data"** bucket — never folded into "low risk."
- Location coverage is uneven and partly **recoverable before launch**:
  - Micro 2024 = **0% located** (9,317 samples) — recoverable via `recover_locations.py`, same path that gave 2025 its 99%.
  - Micro 2026 Apr–Oct, all chem 2026, chem pesticides-2024 = 0% — **not** recoverable from the current SENAITE master (dump ends 2026-03-04).

---

## 3. Goals / Non-goals / Anti-goals

**Goals**
- One self-contained HTML page, wall-legible, auto-refreshing, served on the
  existing :8080 server (same as every other dashboard).
- Integrated micro+chem view with per-sector drill-down.
- A transparent, defensible **risk score** and **next-cycle allocation**.
- Honest treatment of coverage gaps (grey bucket, "insufficient data" badges).
- Rebuildable from the parquets by a Python builder, like the other dashboards
  — new data flows in without redeveloping the page.

**Non-goals**
- Per-sample GPS mapping / real Riyadh geographic boundaries (no coordinate data).
- Live database connection — it reads the same cleaned parquets, rebuilt on demand.
- Editing / data entry — read-only, like the rest.
- Authentication — the server is open on the LAN by design.

**Anti-goals (would make it a failure even if it "works")**
- Showing under-sampled sectors as green/low-risk.
- Presenting the planner's allocation as an authoritative order rather than an
  evidence-based recommendation.
- Hard-coded numbers that drift from the parquets (the stale-totals trap we
  already hit on the landing page).

---

## 4. The five sections (layout)

A single scrolling board, top-to-bottom, tuned for a 16:9 wall screen:

1. **National/Lab Overview** — header + 10 KPI cards (totals, splits, overall
   NC%, located%, highest-risk sector, biggest gap, micro blind-spots,
   recommended focus). All derived, none hard-typed.
2. **Interactive Sector Map** — schematic 5-sector Riyadh layout, 3 modes
   (Sampling / Risk / Future), click → sector panel with a plain recommendation.
   Risk mode hatches sectors with <10% coverage as "insufficient."
3. **Microbiology × Chemistry** — micro/chem split per sector; department
   comparison.
4. **Historical Sampling Analysis** — risk ranking bars (NC% by sector),
   coverage bars, annual trend (volume + NC% per year), filterable by
   year/dept/sector.
5. **Future Sampling Strategy** — gap analysis + the allocation planner:
   set a target N, distribute by `priority = 0.5·risk + 0.5·gap`, with
   micro-deficient sectors tilted toward micro; output a per-sector
   micro/chem/total table tagged HOTSPOT / WATCH / GAP / ROUTINE.

---

## 5. The risk & allocation model (transparent by design)

- **Non-compliance rate** = failed ÷ verdict-known samples (both depts use
  `is_valid == False`). This is the risk signal.
- **Coverage** = a sector's share of all located samples.
- **Risk level:** NC ≥20% = HIGH (red), 12–20% = MODERATE (orange), <12% = LOW
  (green) — **overridden to INSUFFICIENT (grey)** when coverage <10%.
- **Next-cycle priority** = `0.5 · (NC%/maxNC%) + 0.5 · (1 − cov/maxCov)` —
  rewards both high failure and low coverage. Weighting is a **policy choice**
  (see open decisions).
- **Micro/chem tilt:** sectors where micro <20% of samples (West, South) get a
  higher micro share of their allocation.

All formulas shown on-screen so the board explains itself.

---

## 6. How it gets built (my calls unless you say otherwise)

- **Builder:** a Python script `build_risk_dashboard.py` (house pattern) that
  loads the parquets, computes the sector/year aggregates + model, and writes a
  self-contained HTML (JS/CSS inlined), exactly like `build_dashboard_combined.py`.
- **Home:** new `departments/risk/` with `reports/risk_dashboard.html`; add that
  prefix to `server.py` ALLOW_PREFIX; add a card on the main landing hub.
- **Refresh:** page auto-reloads on an interval for the wall; rebuilt whenever
  the underlying dashboards are rebuilt.
- **Theme:** dark control-room (chosen for wall legibility); switchable to the
  light house palette.
- **Tests:** plain-assert module (house style) over the aggregation + model
  functions (sector totals, NC%, priority ordering, grey-bucket rule).
- **Exports:** per-sector + planner tables to CSV/Excel; PDF deferred to v2
  unless required for v1.

---

## 7. Decisions (locked 2026-12-08)

1. **Unit = unique samples (39,139).** Chem deduped across assay sections;
   sample non-compliant if it fails any section. Micro+chem directly comparable.
2. **Gap recovery: DONE before launch.** `recover_locations.py 2024` run →
   located 60%→88%. (Still grey: micro-2026 Apr–Oct, all chem-2026 — not in the
   master. These populate the off-map "unassigned" tile, item below.)
3. **Scope: all five sections** in v1, including the planner.
4. **Theme: dark control-room** (wall legibility).
5. **Unlocated records get an explicit off-map "Unassigned / insufficient
   data" tile** (4,760 samples) — never hidden, never folded into a sector.

**Builder's calls (my defaults, flag if wrong):**
- Planner weighting **50% risk + 50% gap** (adjustable in code; shown on-screen).
- **Micro+chem only** — genome (WGS) excluded; it isn't sector-sampling.
- Canonical location = reconcile micro `derive_sector_5` and chem
  `sectors.sector_for` onto the five Arabic branch names; a record is "located"
  iff that yields one of the five sectors.

---

## 8. Expected outcome

A centralized, auto-refreshing wall board that converts 42,324 historical
micro+chem records into sector-level risk intelligence and an evidence-based
next-cycle sampling plan — honest about where we simply don't have enough data
yet, and rebuildable from the parquets as new samples arrive.
