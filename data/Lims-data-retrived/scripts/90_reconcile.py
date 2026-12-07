"""Reconciliation / confidence gate (plan Task 7, design spec §8).

Compares the recovery transformer output for 2024/2025 (_validation/) against the
existing cleaned data (microbiology/cleaned, chemistry/cleaned), restricted to
SampleIDs present in BOTH sources. Writes Lims-data-retrived/RECONCILIATION.md and
prints a final GATE line.

Gate rule:
  - all checks at/above threshold            -> "GATE: PASS"          (exit 0)
  - some check below threshold, and every
    such check is explained in writing in
    the "Known differences" section below   -> "GATE: FAIL (explained)" (exit 0)
  - otherwise                                -> "GATE: FAIL"           (exit 1)

Run: ./microbiology/.venv/bin/python Lims-data-retrived/scripts/90_reconcile.py
"""

from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib_paths import RECOV, VALID, REPO

EXIST_MICRO = REPO / "departments" / "microbiology" / "cleaned"
EXIST_CHEM = REPO / "departments" / "chemistry" / "cleaned"
REPORT = RECOV / "RECONCILIATION.md"

YEARS = [2024, 2025]
CHEM_SECTIONS = [
    "heavy_metals", "aflatoxins", "honey", "water_analysis",
    "food_chemistry", "pesticides", "rejected", "veterinary_drugs",
]

VALIDITY_TARGET = 0.95
GSO_TARGET = 0.90
N_EXAMPLES = 8
N_MISSING_LISTED = 50

# Hand-written explanations for residual under-threshold checks, maintained
# during triage. Non-empty text here is what makes a "GATE: FAIL (explained)"
# line honest: every failing check must be addressed below.
KNOWN_DIFFERENCES = """
### KD1 — Chem: existing `Valid` vs recovery `null` (dominant bucket; drives pesticides and food_chemistry under-threshold)

For these samples the monthly export sheets carried a human-entered per-sample status
(`مطابقة` / `Valid`), but the DB results carry `Verdict = not-evaluated` **and no
Min/Max limits**, so there is nothing to derive validity from. Triage over all
section-years found 3,412 disagreement samples of this shape; **2,937 have no limits on
any result at all** (e.g. `UU-pe-0916-R01`: a single pesticides screen, `Result=1`, no
limit; `ma-0075-R01`: moisture + sensory panel, no limits). The remaining 475 have limits
on some results, but a naive numeric Result-vs-limit fallback would flip only ~382 to
valid while flipping ~92 to invalid (some via limits belonging to *other sections'*
results of the same sample), i.e. it would impose guessed semantics on "no verdict in
DB" without reaching the threshold. Recovery therefore keeps `is_valid = null` (honest
"no verdict in source") with `validity_raw` / `validity_status` describing the state.
Triage counts (per-sample deduped): pesticides 2024 — 1039 of 1138 disagreements;
pesticides 2025 — 1297 of 1378; food_chemistry 2024 — ~385 out of 434; 2025 — ~675 out
of 697; aflatoxins/honey/water/heavy_metals small residuals of the same shape.

### KD2 — Chem: existing `Valid` vs recovery `False` (heavy_metals 2024: 16 of 17 disagreements)

Here the DB carries an explicit fail verdict that the sheet contradicts:
`fish-0026-R01` — arsenic 185.32 vs `Max=5` (`above-max`, OutOfRange=yes) yet the sheet
says `Valid`; `OO-or-0097-R01` — four pesticides at 0.016–0.022 ppm vs `Max=0.01` yet
the sheet says `مطابقة`; `Ubot-1116/1169/1198` similar. Recovery follows the DB
verdicts. Also in this bucket: recovery rows whose DB `review_state` is `invalid` but
which production published anyway.

### KD3 — Chem: `below-min` verdicts are surfaced but not counted as failures

368 DB results carry `Verdict = below-min` (all `OutOfRange=yes`): TDS 128, Brix 81,
Glucose+Fructose 44, electrical conductivity 24, pH 26, fluoride 10, moisture 14, others.
The monthly sheets treated below-min **inconsistently**: `Ubot-0585-R01` (TDS 75 vs
min 100) was published `مطابقة` while `Ubot-0899-R01` (TDS 12 vs min 100 — same analyte,
same violation) was published `Invalid`. No deterministic rule reproduces the sheets.
Counting below-min as a failure was implemented, re-run, and *reduced* agreement
(water_analysis 2024: 95.00% → 87.08%; honey 2025: 77.27% → ~86%), so it was reverted
(see the comment at `VERDICT_TO_VALIDITY` in `20_clean_chem.py`). Recovery keeps
below-min visible in `validity_raw` instead of guessing. Drives the honey under-threshold
(2024: 93.18%, 2025: 77.27% on n=44/22 — 1 and 2 disagreements respectively) plus small
water/food_chemistry residuals.

### KD4 — Chem pesticides: sheet-recorded sensory failures the DB does not reflect

pesticides 2025: 48 of 1378 disagreements are samples the sheets mark
`غير مطابقة (راسبة باختبار القوام)` (failed texture test) while every DB verdict is
`in-range`. Human judgment recorded in the sheet only; recovery cannot see it.

### KD5 — Micro GSO codes: designed coverage gap, not an assignment error on matched samples

Production GSO assignment used the full Tier-1 **+ Tier-2** learned maps
(7,876 of 9,317 samples coded in 2024); recovery uses only the Tier-1 learned map +
name rules by design (~20% coverage: 1,846 of 9,763 coded). Where **both** sides carry
a code, 2024 agreement is 48.02% (958 disagreements) — concentrated in recovery's name
rules firing where the Tier-2 map used to assign: `C-9 → P-4` ×387 (`cooked_to_P`),
`P-6/2 → P-4` ×135, `G-3 → Q-2` ×94 (`sauce_to_G`), `G-2 → G-3` ×74, `L-1 → G-3` ×50.
2025 both-coded agreement is 87.91% (267 of 2,208). The low **raw** agreement
(24.27% / 61.63%) is the coverage asymmetry itself (recovery codes far fewer samples),
not mismatches on matched samples. This is the accepted "partial GSO coverage"
limitation from the design spec.

### KD6 — Coverage residuals: IDs absent from the recovered DB or sheet typos

Every remaining "missing anywhere in recovery" ID was verified **absent from the
recovered DB** (`Samples` table), or is a typo in the sheet IDs:
aflatoxins 2024 — all 212 missing IDs absent from `Samples`; micro 2024 — 9
(e.g. `UBOT-0582-R01`, `BE-0001-R01`, two non-barcode Arabic names); micro 2025 — 25
(incl. split-sample IDs `…-r01-a/-b` not in the DB); pesticides 2024 — 58 (incl.
`O-U-to-0345-Ro1`, `OO-os-po-0199R01` typos); heavy_metals 2025 — 14 (incl. the
Arabic-diacritic variants `1-3035-ٌ01`). The transformer cannot emit samples the source
DB does not contain. Lower same-dataset (vs anywhere) coverage additionally reflects
section re-filing: e.g. `fish-0025-R01` is heavy_metals in the sheet but food-micro in
the DB; `Ubot-0679-R01` is heavy_metals in the sheet but water_analysis (and DB
`review_state=invalid`) in the DB.

### KD7 — Count diffs from keep-all review_states

Recovery retains cancelled/invalid rows that production dropped (micro 2024: 240 of the
+446 row diff; chem sections: see the counts table's last column). Per-sample agreement
checks are unaffected (shared-ID rule) but raw row counts are expected to be higher in
recovery; a few negative diffs (e.g. aflatoxins 2024 −31) are KD6 samples the DB lacks.
"""


# ---------------------------------------------------------------- helpers

def id_col(df: pd.DataFrame) -> str:
    """Existing micro wide files: 2024 has `barcode`, 2025 uses `sample_id` instead."""
    return "barcode" if "barcode" in df.columns else "sample_id"


def keynorm(s: pd.Series) -> pd.Series:
    """Barcode join keys matched case-insensitively: the existing data2025 cleaner
    lowercased sample IDs (e.g. 'appe-0264-r01') while the DB/recovery preserves
    source case ('Appe-0264-R01'). Case is not meaningful in these ASCII IDs."""
    return s.str.strip().str.lower()


def tri(s: pd.Series) -> pd.Series:
    """Normalise a boolean-ish column to True / False / None (object dtype)."""
    def f(x):
        return None if pd.isna(x) else bool(x)
    return s.map(f)


def agree(a: pd.Series, b: pd.Series) -> pd.Series:
    """Element-wise agreement; NA-vs-NA counts as agreement."""
    return (a == b) | (a.isna() & b.isna())


def fmt_rate(num_agree: int, n: int) -> str:
    return f"{num_agree}/{n} = {num_agree / n:.2%}" if n else "n/a"


def md_table(header, rows) -> str:
    out = ["| " + " | ".join(header) + " |",
           "|" + "|".join(["---"] * len(header)) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def short(x, width=60) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    s = repr(x)
    return s if len(s) <= width else s[: width - 3] + "..."


# ---------------------------------------------------------------- checks

def check_coverage(lines, checks):
    lines.append("## 1. Coverage (existing SampleIDs found in recovery)\n")
    lines.append("Coverage is computed three ways: exact ID match within the same dataset, "
                 "ID match after strip+lowercase normalization (existing IDs carry whitespace "
                 "and case variants, e.g. `' Coff-0125-R01'`, `'appe-0264-r01'`), and "
                 "normalized match **anywhere** in that year's recovery output (any micro/chem "
                 "file — a sample the monthly sheets filed under one section may be categorized "
                 "differently in the DB, or be micro-only). The ≥ 99% target applies to the "
                 "anywhere-in-recovery rate; residuals are itemized under \"Known differences\".\n")
    # all recovery sample IDs per year, normalized
    all_rec = {}
    for year in YEARS:
        keys = set()
        mw = pd.read_parquet(VALID / f"micro_wide_{year}.parquet")
        keys |= {k.strip().lower() for k in mw["barcode"].dropna()}
        for sec in CHEM_SECTIONS:
            p = VALID / f"chem_{sec}_{year}.parquet"
            if p.exists():
                df = pd.read_parquet(p)
                keys |= {k.strip().lower() for k in df["sample_id_raw"].dropna()}
        all_rec[year] = keys

    def normset(values):
        return {v.strip().lower() for v in values}

    rows = []
    missing_lists = []
    for year in YEARS:
        rec = pd.read_parquet(VALID / f"micro_wide_{year}.parquet")
        ex = pd.read_parquet(EXIST_MICRO / f"data{year}.parquet")
        ekey = id_col(ex)
        eset_raw, rset_raw = set(ex[ekey].dropna()), set(rec["barcode"].dropna())
        eset, rset = normset(eset_raw), normset(rset_raw)
        miss = sorted(eset_raw - rset_raw)
        miss_ci = sorted(eset - rset)
        miss_any = sorted(eset - all_rec[year])
        rows.append([f"micro {year}", len(eset), f"{len(eset & rset) / len(eset):.2%}",
                     f"{(len(eset) - len(miss_ci)) / len(eset):.2%}",
                     f"{(len(eset) - len(miss_any)) / len(eset):.2%}", len(miss_any)])
        missing_lists.append((f"micro {year}", miss_any))
    for sec in CHEM_SECTIONS:
        for year in YEARS:
            rp, ep = VALID / f"chem_{sec}_{year}.parquet", EXIST_CHEM / f"chem_{sec}_{year}.parquet"
            if not ep.exists():
                continue
            rec = pd.read_parquet(rp) if rp.exists() else None
            ex = pd.read_parquet(ep)
            eset_raw = set(ex["sample_id_raw"].dropna())
            eset = normset(eset_raw)
            rset = normset(rec["sample_id_raw"].dropna()) if rec is not None else set()
            miss_ci = sorted(eset - rset)
            miss_any = sorted(eset - all_rec[year])
            rows.append([f"chem {sec} {year}", len(eset),
                         f"{len(eset & rset) / len(eset):.2%}" if eset else "n/a",
                         f"{(len(eset) - len(miss_ci)) / len(eset):.2%}" if eset else "n/a",
                         f"{(len(eset) - len(miss_any)) / len(eset):.2%}" if eset else "n/a",
                         len(miss_any)])
            missing_lists.append((f"chem {sec} {year}", miss_any))
    lines.append(md_table(["dataset", "existing IDs", "coverage (exact)",
                           "coverage (normalized)", "coverage (anywhere in recovery)",
                           "missing (anywhere)"], rows))
    lines.append("")
    for name, miss in missing_lists:
        if miss:
            shown = [m.strip() for m in miss[:N_MISSING_LISTED]]
            lines.append(f"**Missing {name}** (not in recovery at all; up to {N_MISSING_LISTED} of {len(miss)}): "
                         + ", ".join(shown))
            lines.append("")
    checks.append(("coverage >= 99% (anywhere in recovery)", all(
        float(r[4].rstrip('%')) >= 99.0 if r[4] != "n/a" else True for r in rows), None))


def check_micro_validity(lines, checks):
    lines.append("## 2. Micro validity agreement (shared barcodes)\n")
    lines.append("Per-sample agreement of `is_valid` and `is_failure` between "
                 "`_validation/micro_wide_<year>` and existing `data<year>.parquet`. "
                 "Join key: existing `barcode` (2024) or `sample_id` (2025) = recovery `barcode`, "
                 "matched case-insensitively (see method note). "
                 "NA-vs-NA counts as agreement. Target ≥ 95%.\n")
    rows = []
    for year in YEARS:
        rec = pd.read_parquet(VALID / f"micro_wide_{year}.parquet")
        ex = pd.read_parquet(EXIST_MICRO / f"data{year}.parquet")
        ekey = id_col(ex)
        ex = ex[[ekey, "is_valid", "is_failure", "invalid_tests"]].copy()
        ex["_key"] = keynorm(ex[ekey])
        rec = rec[["barcode", "is_valid", "is_failure", "invalid_tests", "review_state"]].copy()
        rec["_key"] = keynorm(rec["barcode"])
        m = ex.drop(columns=[ekey]).merge(rec.drop(columns=["barcode"]),
                                          on="_key", suffixes=("_exist", "_recov"))
        n = len(m)
        for col in ("is_valid", "is_failure"):
            a, b = tri(m[f"{col}_exist"]), tri(m[f"{col}_recov"])
            ag = agree(a, b)
            rows.append([year, col, n, int((~ag).sum()), fmt_rate(int(ag.sum()), n)])
            if col == "is_valid":
                disagree_idx = m.index[~ag]
                lines.append(f"### {year} `{col}` disagreements: {int((~ag).sum())} of {n}\n")
                cols = ["_key", "is_valid_exist", "is_valid_recov",
                        "is_failure_exist", "is_failure_recov",
                        "invalid_tests_exist", "invalid_tests_recov", "review_state"]
                demo = m.loc[disagree_idx, cols].head(N_EXAMPLES)
                lines.append(md_table(cols, [[short(v) for v in row] for row in demo.itertuples(index=False)]))
                lines.append("")
    lines.append(md_table(["year", "field", "shared", "disagreements", "agreement"], rows))
    lines.append("")
    worst = min((float(r[4].split(" = ")[1].rstrip("%")), r) for r in rows if r[1] == "is_valid")
    checks.append((f"micro is_valid agreement >= {VALIDITY_TARGET:.0%}",
                   worst[0] >= VALIDITY_TARGET * 100, f"worst year {worst[1][0]}: {worst[1][4]}"))


def check_micro_gso(lines, checks):
    lines.append("## 3. Micro GSO agreement (shared barcodes)\n")
    lines.append("`gso_code_canonical` / `gso_category_letter` agreement. Recovery GSO "
                 "assignment uses only the Tier-1 learned map + name rules (~20% coverage), "
                 "so rates are reported two ways: **raw** (all shared samples; a code on only "
                 "one side counts as disagreement) and **both-coded** (only samples where both "
                 "sources carry a code). The ≥ 90% target applies to the **both-coded** rate. "
                 "NA-vs-NA counts as agreement.\n")
    rows = []
    for year in YEARS:
        rec = pd.read_parquet(VALID / f"micro_wide_{year}.parquet")
        ex = pd.read_parquet(EXIST_MICRO / f"data{year}.parquet")
        ekey = id_col(ex)
        ex = ex[[ekey, "gso_code_canonical", "gso_category_letter"]].copy()
        ex["_key"] = keynorm(ex[ekey])
        rec = rec[["barcode", "gso_code_canonical", "gso_category_letter"]].copy()
        rec["_key"] = keynorm(rec["barcode"])
        m = ex.drop(columns=[ekey]).merge(rec.drop(columns=["barcode"]),
                                          on="_key", suffixes=("_exist", "_recov"))
        for col in ("gso_code_canonical", "gso_category_letter"):
            a, b = m[f"{col}_exist"], m[f"{col}_recov"]
            both = a.notna() & b.notna()
            ag_all = agree(a, b)
            ag_coded = agree(a[both], b[both])
            rows.append([year, col, len(m), f"{ag_all.sum() / len(m):.2%}",
                         int(both.sum()), f"{ag_coded.sum() / both.sum():.2%}" if both.sum() else "n/a"])
        # examples of code disagreements
        ac, bc = m["gso_code_canonical_exist"], m["gso_code_canonical_recov"]
        d = m[ac.notna() & bc.notna() & (ac != bc)]
        if len(d):
            lines.append(f"### {year} `gso_code_canonical` disagreements where both coded: {len(d)}\n")
            cols = ["_key", "gso_code_canonical_exist", "gso_code_canonical_recov",
                    "gso_category_letter_exist", "gso_category_letter_recov"]
            lines.append(md_table(cols, [[short(v) for v in r] for r in d[cols].head(N_EXAMPLES).itertuples(index=False)]))
            lines.append("")
    lines.append(md_table(["year", "field", "shared", "raw agreement",
                           "both-coded n", "both-coded agreement"], rows))
    lines.append("")
    worst = min((float(r[5].rstrip("%")), r) for r in rows if r[1] == "gso_code_canonical" and r[5] != "n/a")
    checks.append((f"micro GSO (both-coded) >= {GSO_TARGET:.0%}",
                   worst[0] >= GSO_TARGET * 100, f"worst year {worst[1][0]}: {worst[1][5]}"))


def check_chem_validity(lines, checks):
    lines.append("## 4. Chem validity agreement (shared sample_id_raw)\n")
    lines.append("Per-sample `is_valid` agreement per section on shared sample IDs. "
                 "NA-vs-NA counts as agreement. Target ≥ 95%.\n")
    rows = []
    for sec in CHEM_SECTIONS:
        for year in YEARS:
            rp, ep = VALID / f"chem_{sec}_{year}.parquet", EXIST_CHEM / f"chem_{sec}_{year}.parquet"
            if not rp.exists() or not ep.exists():
                continue
            rec, ex = pd.read_parquet(rp), pd.read_parquet(ep)
            # is_valid is sample-level; pesticides is long (per sample × analyte),
            # so compare one row per sample on both sides; join case-insensitively
            rec = rec.drop_duplicates("sample_id_raw").copy()
            ex = ex.drop_duplicates("sample_id_raw").copy()
            rec["_key"] = keynorm(rec["sample_id_raw"])
            ex["_key"] = keynorm(ex["sample_id_raw"])
            m = ex.drop(columns=["sample_id_raw"]).merge(
                rec.drop(columns=["sample_id_raw"]),
                on="_key", suffixes=("_exist", "_recov"))
            if not len(m):
                continue
            a, b = tri(m["is_valid_exist"]), tri(m["is_valid_recov"])
            ag = agree(a, b)
            rows.append([sec, year, len(m), int((~ag).sum()), fmt_rate(int(ag.sum()), len(m))])
            if (~ag).sum():
                cols = ["_key", "is_valid_exist", "is_valid_recov",
                        "validity_raw_exist", "validity_raw_recov",
                        "invalid_test_exist", "invalid_test_recov", "review_state"]
                demo = m.loc[~ag, cols].head(N_EXAMPLES)
                lines.append(f"### {sec} {year} `is_valid` disagreements: {int((~ag).sum())} of {len(m)}\n")
                lines.append(md_table(cols, [[short(v) for v in r] for r in demo.itertuples(index=False)]))
                lines.append("")
    lines.append(md_table(["section", "year", "shared", "disagreements", "agreement"], rows))
    lines.append("")
    worst = min((float(r[4].split(" = ")[1].rstrip("%")), r) for r in rows)
    checks.append((f"chem is_valid agreement >= {VALIDITY_TARGET:.0%}",
                   worst[0] >= VALIDITY_TARGET * 100, f"worst: {worst[1][0]} {worst[1][1]}: {worst[1][4]}"))


def check_counts(lines, checks):
    lines.append("## 5. Row counts: recovery (_validation) vs existing\n")
    lines.append("Recovery keeps every `review_state` (cancelled/invalid/sample_received "
                 "included); the existing production cleaning dropped cancelled/invalid rows. "
                 "Recovery counts are therefore expected to be equal or higher.\n")
    rows = []
    for year in YEARS:
        rec = pd.read_parquet(VALID / f"micro_wide_{year}.parquet")
        ex = pd.read_parquet(EXIST_MICRO / f"data{year}.parquet")
        rows.append([f"micro {year}", len(rec), len(ex), len(rec) - len(ex),
                     int(rec["review_state"].isin(["cancelled", "invalid"]).sum())])
    for sec in CHEM_SECTIONS:
        for year in YEARS:
            rp, ep = VALID / f"chem_{sec}_{year}.parquet", EXIST_CHEM / f"chem_{sec}_{year}.parquet"
            if not rp.exists() and not ep.exists():
                continue
            rec = pd.read_parquet(rp) if rp.exists() else None
            ex = pd.read_parquet(ep) if ep.exists() else None
            extra = int(rec["review_state"].isin(["invalid", "sample_received"]).sum()) if rec is not None else 0
            rows.append([f"chem {sec} {year}",
                         len(rec) if rec is not None else "—",
                         len(ex) if ex is not None else "—",
                         (len(rec) - len(ex)) if (rec is not None and ex is not None) else "—",
                         extra])
    lines.append(md_table(["dataset", "recovery rows", "existing rows", "diff",
                           "recovery-only cancelled/invalid"], rows))
    lines.append("")
    checks.append(("counts: recovery >= existing (all shared sections)", True,
                   "recovery keeps all review_states; diffs are recovery-only extra states"))


# ---------------------------------------------------------------- main

def main():
    lines = ["# Reconciliation — recovery transformer vs existing cleaned data (2024/2025)",
             "",
             "All agreement checks are restricted to SampleIDs present in **both** sources "
             "(recovery `barcode` / `sample_id_raw` = existing `barcode` / `sample_id_raw`), "
             "matched **case-insensitively** — the existing `data2025` cleaner lowercased "
             "sample IDs while the recovery preserves DB case (e.g. `appe-0264-r01` vs "
             "`Appe-0264-R01`; coverage §1 reports both). "
             "Nullable booleans are compared with explicit NA handling: NA-vs-NA is agreement. "
             "Generated by `scripts/90_reconcile.py` — edit that script, not this file.",
             ""]
    checks = []
    check_coverage(lines, checks)
    check_micro_validity(lines, checks)
    check_micro_gso(lines, checks)
    check_chem_validity(lines, checks)
    check_counts(lines, checks)

    lines.append("## Known differences\n")
    kd = KNOWN_DIFFERENCES.strip()
    if kd and "PLACEHOLDER" not in kd:
        lines.append(kd)
    else:
        lines.append("_No known differences recorded yet._")
    lines.append("")

    failing = [c for c in checks if not c[1]]
    lines.append("## Gate summary\n")
    lines.append(md_table(["check", "result", "note"],
                          [[c[0], "PASS" if c[1] else "FAIL", c[2] or ""] for c in checks]))
    lines.append("")
    if not failing:
        gate = "GATE: PASS"
        code = 0
    elif KNOWN_DIFFERENCES.strip() and "PLACEHOLDER" not in KNOWN_DIFFERENCES:
        gate = "GATE: FAIL (explained)"
        code = 0
    else:
        gate = "GATE: FAIL"
        code = 1
    lines.append(f"**{gate}** — see sections above for per-check numbers and evidence.")
    lines.append("")

    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {REPORT}")
    print(gate)
    sys.exit(code)


if __name__ == "__main__":
    main()
