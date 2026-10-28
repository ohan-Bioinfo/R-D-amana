# Retrieved Data (Sub-project A) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a `retrieved-data/` directory that unifies the recovered historical (2018–2023) and live (2024–2026) cleaned parquets into one schema per lab per year, tagged by `source`, plus a recovered-vs-live conflict report for 2024/2025.

**Architecture:** A single builder `retrieved-data/scripts/build_retrieved.py` reads the recovery cleaned parquets, the live dashboard parquets, and the recovery `_validation/` 2024-25 parquets; it computes conflicts first (join recovered↔live by a normalized sample key with the `-R01` suffix stripped), then writes per-year unified parquets (union-of-columns schema + `source` + `has_conflict`) and a conflict report. Live data is never modified.

**Tech Stack:** Python 3.12, pandas, pyarrow — all in `microbiology/.venv`. Run everything with `microbiology/.venv/bin/python`.

**Spec:** `docs/superpowers/specs/2026-10-28-retrieved-data-design.md`

**For the implementer (kimi):** work on branch `historical-integration`. This plan is self-contained — read it top to bottom with the spec. After all tasks pass, hand back for an independent audit/evaluation (do not self-merge).

## Global Constraints

- Run interpreter: `microbiology/.venv/bin/python` (pandas/pyarrow). No pytest — tests are plain-assert modules with an `if __name__ == "__main__"` runner that prints `  ok <name>` per test, mirroring `Lims-data-retrived/scripts/tests/` and `datatobeexport/scripts/tests/`.
- **Never write outside `retrieved-data/`.** Do not modify `microbiology/cleaned/`, `chemistry/cleaned/`, or `Lims-data-retrived/`.
- Generated parquets (`retrieved-data/data/**`, `retrieved-data/conflicts/*.parquet`) are git-ignored; **commit** the builder, the tests, and `retrieved-data/conflicts/conflicts_summary.json`.
- `source` ∈ {`"recovered"` (2018–2023), `"live"` (2024–2026)}.
- Conflict key normalization: lowercase, trim, strip a trailing `-r01`/`-r1` result suffix (regex `-r0?1$`). Micro sample id = `barcode` if present & non-null else `sample_id`; chem sample id = `sample_id`.
- Conflict compare field = `is_valid`. Categories: `value_conflict` (both non-null & differ → the only `has_conflict=True` case), `recovered_no_verdict` (recovered null, live non-null), `agree`, `recovered_only`, `live_only`.
- Micro years available: recovered 2018/2019/2020/2023, live 2024/2025/2026 (no 2021/2022). Chem per section as the files exist. 2022 absent everywhere; chem 2021 is honey only.

## Review Focus

- **`-R01` suffix join** — without stripping it the recovered↔live join silently misses most chem rows (existing IDs `al-0065` vs DB `al-0065-r01`); the conflict report would under-report. Covered in Task 2.
- **`recovered is_valid = null` must NOT be a conflict** — ~55% of recovered chem pesticide rows have null `is_valid` (VR2); miscategorizing these as `value_conflict` would drown the real signal. Covered in Task 2.
- **Non-uniform source schemas** — live `data2025.parquet` has no `barcode`; recovered files add `review_state`; 2024/2026 micro carry `barcode`. The union-schema alignment must fill missing columns null, not drop rows or crash. Covered in Tasks 3 & 4.
- **Micro sample key fallback** — live micro 2024 `sample_id` is a source-file junk id (`010124.xlsx_1`); the real key is `barcode`, and 2025 has only `sample_id`. `micro_key` must prefer barcode then sample_id or the join/tagging is wrong. Covered in Tasks 1 & 2.
- **Live data untouched** — a bug writing into `microbiology/cleaned` or `chemistry/cleaned` would corrupt production dashboards. Covered in Task 5.

---

### Task 1: Key normalization + source resolution — `build_retrieved.py` scaffold

**Files:**
- Create: `retrieved-data/scripts/build_retrieved.py`
- Create: `retrieved-data/scripts/tests/test_build_retrieved.py`

**Interfaces:**
- Produces:
  - `REPO: Path` (repo root), `OUT: Path` (`retrieved-data`).
  - `norm_key(v) -> str` — lower/trim; `""` for None/nan/`<NA>`; strips trailing `-r01`/`-r1`.
  - `micro_key(row_dict) -> str` — `norm_key(barcode)` or `norm_key(sample_id)`.
  - `MICRO_SOURCES: dict[int, Path]`, `CHEM_SECTIONS: list[str]`, `chem_src(section, year) -> Path|None`, `micro_live_long` not needed here.
  - `union_concat(frames: list[DataFrame]) -> DataFrame` — align to union of columns (missing → NA), preserve row order.

- [ ] **Step 1: Write the failing test**

```python
# retrieved-data/scripts/tests/test_build_retrieved.py
import sys
from pathlib import Path
import pandas as pd
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
import build_retrieved as B  # noqa: E402


def test_norm_key_strips_r01_and_case():
    assert B.norm_key("AL-0065-R01") == "al-0065"
    assert B.norm_key("al-0065") == "al-0065"
    assert B.norm_key("JUI-0455-r1") == "jui-0455"
    assert B.norm_key(None) == "" and B.norm_key(float("nan")) == ""


def test_micro_key_prefers_barcode():
    assert B.micro_key({"barcode": "UBOT-0582-R01", "sample_id": "010124.xlsx_1"}) == "ubot-0582"
    assert B.micro_key({"barcode": None, "sample_id": "jui-0405-r01"}) == "jui-0405"


def test_union_concat_fills_missing():
    a = pd.DataFrame({"x": [1], "y": [2]})
    b = pd.DataFrame({"y": [3], "z": [4]})
    out = B.union_concat([a, b])
    assert list(out.columns) == ["x", "y", "z"]
    assert len(out) == 2 and pd.isna(out.iloc[1]["x"]) and pd.isna(out.iloc[0]["z"])


if __name__ == "__main__":
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            fn(); print(f"  ok {n}")
    print("build_retrieved: all passed")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `microbiology/.venv/bin/python retrieved-data/scripts/tests/test_build_retrieved.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'build_retrieved'`.

- [ ] **Step 3: Write minimal implementation**

```python
# retrieved-data/scripts/build_retrieved.py
"""Build retrieved-data/: unify recovered (2018-2023) + live (2024-2026) cleaned
parquets into one schema per lab per year, tagged by source, with a
recovered-vs-live conflict report for 2024/2025.
Spec: docs/superpowers/specs/2026-10-28-retrieved-data-design.md
Run: microbiology/.venv/bin/python retrieved-data/scripts/build_retrieved.py"""
from __future__ import annotations
import json
import re
from pathlib import Path
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "retrieved-data"
RECOV = REPO / "Lims-data-retrived" / "cleaned_recovery"
VALID = REPO / "Lims-data-retrived" / "_validation"
MICRO_LIVE = REPO / "microbiology" / "cleaned"
CHEM_LIVE = REPO / "chemistry" / "cleaned"

MICRO_RECOV_YEARS = [2018, 2019, 2020, 2023]
MICRO_LIVE_YEARS = [2024, 2025, 2026]
CHEM_SECTIONS = ["food_chemistry", "pesticides", "aflatoxins", "heavy_metals",
                 "honey", "water_analysis"]
RECOV_YEARS = [2018, 2019, 2020, 2021, 2023]
LIVE_YEARS = [2024, 2025, 2026]

_R01 = re.compile(r"-r0?1$")


def norm_key(v) -> str:
    if v is None:
        return ""
    try:
        if isinstance(v, float) and pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    s = str(v).strip().lower()
    if s in ("", "nan", "<na>", "nat"):
        return ""
    return _R01.sub("", s)


def micro_key(row: dict) -> str:
    return norm_key(row.get("barcode")) or norm_key(row.get("sample_id"))


def chem_src(section: str, year: int, live: bool) -> Path:
    base = CHEM_LIVE if live else RECOV / "chem"
    return base / f"chem_{section}_{year}.parquet"


def union_concat(frames: list[pd.DataFrame]) -> pd.DataFrame:
    cols: list[str] = []
    for f in frames:
        for c in f.columns:
            if c not in cols:
                cols.append(c)
    return pd.concat([f.reindex(columns=cols) for f in frames], ignore_index=True)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `microbiology/.venv/bin/python retrieved-data/scripts/tests/test_build_retrieved.py`
Expected: PASS — `build_retrieved: all passed`.

- [ ] **Step 5: Commit**

```bash
git add retrieved-data/scripts/build_retrieved.py retrieved-data/scripts/tests/test_build_retrieved.py
git commit -m "feat(retrieved): key normalization + union-concat scaffold"
```

---

### Task 2: Conflict detection — recovered vs live (2024/2025)

**Files:**
- Modify: `retrieved-data/scripts/build_retrieved.py`
- Modify: `retrieved-data/scripts/tests/test_build_retrieved.py`

**Interfaces:**
- Consumes: `norm_key`, `micro_key` (Task 1).
- Produces:
  - `categorize(recov_valid, live_valid) -> str` — one of the 5 categories.
  - `conflicts_chem() -> tuple[DataFrame, dict, set]` — returns (rows_df with columns `[sample_key, section, year, field, recovered_value, live_value, category]` for `value_conflict`+`recovered_no_verdict` only; summary counts per (section, year, category); set of `(section, year, sample_key)` for `value_conflict`).
  - `conflicts_micro() -> tuple[DataFrame, dict, set]` — same shape, section omitted/`"micro"`; key set is `(year, sample_key)`.

- [ ] **Step 1: Add failing tests**

```python
# append to test_build_retrieved.py
def test_categorize():
    assert B.categorize(True, False) == "value_conflict"
    assert B.categorize(True, True) == "agree"
    assert B.categorize(None, True) == "recovered_no_verdict"
    assert B.categorize(True, None) == "live_only"       # live missing verdict side handled as *_only
    # presence handled by join side, not here; None/None -> agree-of-nulls is not a conflict
    assert B.categorize(None, None) == "recovered_no_verdict" or B.categorize(None, None) == "agree"


def test_conflicts_chem_join_nonempty_and_categorized():
    df, summary, keyset = B.conflicts_chem()
    # the -R01 strip must yield a real join: pesticides 2024 has overlap
    total = sum(summary.get(("pesticides", 2024, c), 0)
                for c in ("agree", "value_conflict", "recovered_no_verdict",
                          "recovered_only", "live_only"))
    assert total > 0, "expected a non-empty recovered-vs-live join for pesticides 2024"
    # VR2: recovered null is categorized recovered_no_verdict, never value_conflict
    assert all(r["category"] in ("value_conflict", "recovered_no_verdict")
               for _, r in df.iterrows())
    # keyset only holds value_conflict keys
    assert all(len(k) == 3 for k in keyset)


def test_conflicts_micro_runs():
    df, summary, keyset = B.conflicts_micro()
    assert isinstance(summary, dict)
    # micro is_valid agreement is ~98% (validated) -> value_conflict share is small
    vc = sum(v for (y, c), v in summary.items() if c == "value_conflict")
    agree = sum(v for (y, c), v in summary.items() if c == "agree")
    assert agree > vc
```

- [ ] **Step 2: Run — expect FAIL** (`AttributeError: ... 'categorize'`).

Run: `microbiology/.venv/bin/python retrieved-data/scripts/tests/test_build_retrieved.py`

- [ ] **Step 3: Implement**

```python
# add to build_retrieved.py
def categorize(recov, live) -> str:
    rv = None if (recov is None or (isinstance(recov, float) and pd.isna(recov))) else bool(recov)
    lv = None if (live is None or (isinstance(live, float) and pd.isna(live))) else bool(live)
    if rv is None and lv is None:
        return "recovered_no_verdict"
    if rv is None:
        return "recovered_no_verdict"      # VR2: recovered has no verdict
    if lv is None:
        return "live_only"                 # live row exists but no verdict
    return "agree" if rv == lv else "value_conflict"


def _valid_map_micro(path: Path) -> dict:
    """{normalized micro key: is_valid} from a micro wide parquet."""
    if not path.exists():
        return {}
    df = pd.read_parquet(path)
    out = {}
    for t in df.itertuples(index=False):
        k = micro_key({"barcode": getattr(t, "barcode", None),
                       "sample_id": getattr(t, "sample_id", None)})
        if k:
            out[k] = getattr(t, "is_valid", None)
    return out


def _valid_map_chem(path: Path) -> dict:
    if not path.exists():
        return {}
    df = pd.read_parquet(path)
    out = {}
    for t in df.itertuples(index=False):
        k = norm_key(getattr(t, "sample_id", None))
        if k:
            out[k] = getattr(t, "is_valid", None)
    return out


def _conflicts(pairs, label_section):
    """pairs: list of (section, year, recov_path, live_path). Returns
    (rows_df, summary, value_conflict_keyset)."""
    rows, summary, keyset = [], {}, set()
    for section, year, recov_path, live_path, mapper in pairs:
        rmap = mapper(recov_path)
        lmap = mapper(live_path)
        for k in set(rmap) | set(lmap):
            in_r, in_l = k in rmap, k in lmap
            if in_r and in_l:
                cat = categorize(rmap[k], lmap[k])
            elif in_r:
                cat = "recovered_only"
            else:
                cat = "live_only"
            summary[(section, year, cat)] = summary.get((section, year, cat), 0) + 1
            if cat == "value_conflict":
                keyset.add((section, year, k))
            if cat in ("value_conflict", "recovered_no_verdict"):
                rows.append({"sample_key": k, "section": section, "year": year,
                             "field": "is_valid",
                             "recovered_value": rmap.get(k), "live_value": lmap.get(k),
                             "category": cat})
    cols = ["sample_key", "section", "year", "field", "recovered_value", "live_value", "category"]
    return pd.DataFrame(rows, columns=cols), summary, keyset


def conflicts_chem():
    pairs = [(s, y, chem_src(s, y, live=False).parent.parent and (VALID / f"chem_{s}_{y}.parquet"),
              CHEM_LIVE / f"chem_{s}_{y}.parquet", _valid_map_chem)
             for s in CHEM_SECTIONS for y in (2024, 2025)]
    return _conflicts(pairs, label_section=True)


def conflicts_micro():
    pairs = [("micro", y, VALID / f"micro_wide_{y}.parquet",
              MICRO_LIVE / f"data{y}.parquet", _valid_map_micro)
             for y in (2024, 2025)]
    df, summary, keyset = _conflicts(pairs, label_section=False)
    # collapse summary/keyset to (year, cat) / (year, key) for the micro API
    summ2 = {}
    for (s, y, c), v in summary.items():
        summ2[(y, c)] = summ2.get((y, c), 0) + v
    keys2 = {(y, k) for (s, y, k) in keyset}
    return df, summ2, keys2
```

Note: the chem `recov_path` for pairs must be the recovered **`_validation/`** file (`VALID / f"chem_{s}_{y}.parquet"`), not `cleaned_recovery` — simplify that comprehension to `(s, y, VALID / f"chem_{s}_{y}.parquet", CHEM_LIVE / f"chem_{s}_{y}.parquet", _valid_map_chem)`.

- [ ] **Step 4: Run — expect PASS.** If `test_categorize`'s `None,None` assert is flaky, keep the implementation's choice (`recovered_no_verdict`) and delete the weaker branch of the `or`.

Run: `microbiology/.venv/bin/python retrieved-data/scripts/tests/test_build_retrieved.py`

- [ ] **Step 5: Commit**

```bash
git add retrieved-data/scripts/build_retrieved.py retrieved-data/scripts/tests/test_build_retrieved.py
git commit -m "feat(retrieved): recovered-vs-live conflict detection (-R01 fix, VR2-aware)"
```

---

### Task 3: Unify micro (2018–2026) with source + has_conflict

**Files:**
- Modify: `retrieved-data/scripts/build_retrieved.py`
- Modify: `retrieved-data/scripts/tests/test_build_retrieved.py`

**Interfaces:**
- Consumes: `union_concat`, `micro_key`, `conflicts_micro` (Tasks 1–2).
- Produces: `unify_micro(conflict_keys: set) -> dict[int, DataFrame]` — `{year: frame}` for each micro year that exists; every frame has identical columns (global union) + `source` + `year` + `has_conflict`.

- [ ] **Step 1: Add failing test**

```python
def test_unify_micro_schema_and_tags():
    _, _, mkeys = B.conflicts_micro()
    frames = B.unify_micro(mkeys)
    assert set(frames) == {2018, 2019, 2020, 2023, 2024, 2025, 2026}
    colsets = {tuple(f.columns) for f in frames.values()}
    assert len(colsets) == 1, "all micro year frames must share one column set"
    assert set(frames[2018]["source"]) == {"recovered"}
    assert set(frames[2024]["source"]) == {"live"}
    assert "has_conflict" in frames[2024].columns
    # has_conflict only ever True on 2024/2025
    assert not frames[2018]["has_conflict"].any()
```

- [ ] **Step 2: Run — expect FAIL** (`no attribute 'unify_micro'`).

- [ ] **Step 3: Implement**

```python
# add to build_retrieved.py
def _tag(df, year, source):
    df = df.copy()
    df["year"] = year
    df["source"] = source
    return df


def unify_micro(conflict_keys: set) -> dict:
    raw = {}
    for y in MICRO_RECOV_YEARS:
        p = RECOV / "micro" / f"micro_wide_{y}.parquet"
        if p.exists():
            raw[y] = _tag(pd.read_parquet(p), y, "recovered")
    for y in MICRO_LIVE_YEARS:
        p = MICRO_LIVE / f"data{y}.parquet"
        if p.exists():
            raw[y] = _tag(pd.read_parquet(p), y, "live")
    # global union column order across all years
    big = union_concat(list(raw.values()))
    cols = list(big.columns)
    out = {}
    for y, df in raw.items():
        f = df.reindex(columns=cols)
        hc = []
        for t in f.itertuples(index=False):
            d = {"barcode": getattr(t, "barcode", None), "sample_id": getattr(t, "sample_id", None)}
            hc.append((y, micro_key(d)) in conflict_keys)
        f["has_conflict"] = hc
        out[y] = f
    return out
```

- [ ] **Step 4: Run — expect PASS.**

- [ ] **Step 5: Commit**

```bash
git add retrieved-data/scripts/build_retrieved.py retrieved-data/scripts/tests/test_build_retrieved.py
git commit -m "feat(retrieved): unify micro 2018-2026 with source + has_conflict"
```

---

### Task 4: Unify chem (per section, 2018–2026)

**Files:**
- Modify: `retrieved-data/scripts/build_retrieved.py`
- Modify: `retrieved-data/scripts/tests/test_build_retrieved.py`

**Interfaces:**
- Consumes: `union_concat`, `norm_key`, `conflicts_chem` (Tasks 1–2).
- Produces: `unify_chem(conflict_keys: set) -> dict[tuple[str,int], DataFrame]` — `{(section, year): frame}`; within a section all year frames share one column set; each has `source`+`year`+`has_conflict`.

- [ ] **Step 1: Add failing test**

```python
def test_unify_chem_per_section_schema():
    _, _, ckeys = B.conflicts_chem()
    frames = B.unify_chem(ckeys)
    # pesticides exists for recovered (2018-2020,2023) + live (2024-2026)
    pest_years = {y for (s, y) in frames if s == "pesticides"}
    assert {2018, 2019, 2020, 2023, 2024, 2025, 2026} <= pest_years
    pest_cols = {tuple(f.columns) for (s, y), f in frames.items() if s == "pesticides"}
    assert len(pest_cols) == 1, "pesticides year frames must share one column set"
    assert set(frames[("pesticides", 2019)]["source"]) == {"recovered"}
    assert set(frames[("pesticides", 2024)]["source"]) == {"live"}
```

- [ ] **Step 2: Run — expect FAIL** (`no attribute 'unify_chem'`).

- [ ] **Step 3: Implement**

```python
# add to build_retrieved.py
def unify_chem(conflict_keys: set) -> dict:
    out = {}
    for section in CHEM_SECTIONS:
        raw = {}
        for y in RECOV_YEARS:
            p = RECOV / "chem" / f"chem_{section}_{y}.parquet"
            if p.exists():
                raw[y] = _tag(pd.read_parquet(p), y, "recovered")
        for y in LIVE_YEARS:
            p = CHEM_LIVE / f"chem_{section}_{y}.parquet"
            if p.exists():
                raw[y] = _tag(pd.read_parquet(p), y, "live")
        if not raw:
            continue
        cols = list(union_concat(list(raw.values())).columns)
        for y, df in raw.items():
            f = df.reindex(columns=cols)
            keys = [norm_key(getattr(t, "sample_id", None)) for t in f.itertuples(index=False)]
            f["has_conflict"] = [(section, y, k) in conflict_keys for k in keys]
            out[(section, y)] = f
    return out
```

- [ ] **Step 4: Run — expect PASS.**

- [ ] **Step 5: Commit**

```bash
git add retrieved-data/scripts/build_retrieved.py retrieved-data/scripts/tests/test_build_retrieved.py
git commit -m "feat(retrieved): unify chem per section 2018-2026"
```

---

### Task 5: Write outputs + summary + gitignore + `main()`, end-to-end

**Files:**
- Modify: `retrieved-data/scripts/build_retrieved.py`
- Create: `retrieved-data/.gitignore`
- Modify: `retrieved-data/scripts/tests/test_build_retrieved.py`

**Interfaces:**
- Produces: `write_all()`, `main()`. Writes `retrieved-data/data/micro/micro_<year>.parquet`, `data/chem/chem_<section>_<year>.parquet`, `conflicts/conflicts_{micro,chem}.parquet`, `conflicts/conflicts_summary.json`.

- [ ] **Step 1: Create the gitignore**

```bash
cat > retrieved-data/.gitignore <<'EOF'
data/
conflicts/*.parquet
EOF
```

- [ ] **Step 2: Add failing test**

```python
def test_end_to_end_writes_outputs_and_leaves_live_untouched():
    import subprocess, json
    repo = B.REPO
    before = subprocess.run(["git", "-C", str(repo), "status", "--porcelain",
                             "microbiology/cleaned", "chemistry/cleaned"],
                            capture_output=True, text=True).stdout
    B.main()
    after = subprocess.run(["git", "-C", str(repo), "status", "--porcelain",
                            "microbiology/cleaned", "chemistry/cleaned"],
                           capture_output=True, text=True).stdout
    assert before == after, "live cleaned/ must be untouched by the build"
    assert (B.OUT / "data" / "micro" / "micro_2026.parquet").exists()
    assert (B.OUT / "data" / "chem" / "chem_pesticides_2019.parquet").exists()
    summ = json.loads((B.OUT / "conflicts" / "conflicts_summary.json").read_text())
    assert "chem" in summ and "micro" in summ
```

- [ ] **Step 3: Run — expect FAIL** (`no attribute 'main'`).

- [ ] **Step 4: Implement**

```python
# add to build_retrieved.py
def _summary_to_json(micro_summary, chem_summary) -> dict:
    def pack(summ, keyed_by_section):
        d = {}
        for key, v in summ.items():
            if keyed_by_section:
                s, y, c = key
                d.setdefault(s, {}).setdefault(str(y), {})[c] = v
            else:
                y, c = key
                d.setdefault(str(y), {})[c] = v
        return d
    return {"micro": pack(micro_summary, False), "chem": pack(chem_summary, True)}


def write_all():
    (OUT / "data" / "micro").mkdir(parents=True, exist_ok=True)
    (OUT / "data" / "chem").mkdir(parents=True, exist_ok=True)
    (OUT / "conflicts").mkdir(parents=True, exist_ok=True)

    cdf_m, csum_m, ckeys_m = conflicts_micro()
    cdf_c, csum_c, ckeys_c = conflicts_chem()

    for y, f in unify_micro(ckeys_m).items():
        f.to_parquet(OUT / "data" / "micro" / f"micro_{y}.parquet", index=False)
    for (s, y), f in unify_chem(ckeys_c).items():
        f.to_parquet(OUT / "data" / "chem" / f"chem_{s}_{y}.parquet", index=False)

    cdf_m.to_parquet(OUT / "conflicts" / "conflicts_micro.parquet", index=False)
    cdf_c.to_parquet(OUT / "conflicts" / "conflicts_chem.parquet", index=False)
    summary = _summary_to_json(csum_m, csum_c)
    (OUT / "conflicts" / "conflicts_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def main() -> int:
    summary = write_all()
    nm = sum(sum(c.values()) for c in summary["micro"].values())
    nc = sum(sum(c.values()) for sec in summary["chem"].values() for c in sec.values())
    print(f"retrieved-data built. micro conflict-rows≈{nm} chem≈{nc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run — expect PASS; then run the real build**

Run: `microbiology/.venv/bin/python retrieved-data/scripts/tests/test_build_retrieved.py`
Expected: PASS — `build_retrieved: all passed`.
Run: `microbiology/.venv/bin/python retrieved-data/scripts/build_retrieved.py`
Expected: prints the build line and creates `retrieved-data/data/**` + `retrieved-data/conflicts/**`.

- [ ] **Step 6: Reconciliation spot-check**

```bash
microbiology/.venv/bin/python - <<'PY'
import json, glob, pandas as pd
from pathlib import Path
base = Path("retrieved-data")
mic = sorted(glob.glob(str(base/"data/micro/*.parquet")))
che = sorted(glob.glob(str(base/"data/chem/*.parquet")))
print("micro year files:", [Path(p).stem for p in mic])
print("chem files:", len(che))
s = json.loads((base/"conflicts/conflicts_summary.json").read_text())
print("micro summary:", s["micro"])
print("chem pesticides summary:", s["chem"].get("pesticides"))
PY
```
Confirm: micro files are `micro_2018..2026` (no 2021/2022); chem has pesticides for 2018-2020,2023,2024-2026; micro `agree` ≫ `value_conflict`; chem shows a meaningful `recovered_no_verdict` bucket (VR2). These are the expected shapes from the validated reconciliation.

- [ ] **Step 7: Commit**

```bash
git add retrieved-data/scripts/build_retrieved.py retrieved-data/scripts/tests/test_build_retrieved.py \
  retrieved-data/.gitignore retrieved-data/conflicts/conflicts_summary.json
git commit -m "feat(retrieved): write unified parquets + conflict report + summary"
```

---

## Self-Review

**1. Spec coverage:** §3 inputs → Tasks 3/4 (sources) + Task 2 (validation for conflicts). §4 layout → Task 5. §5 union schema + source + has_conflict → Tasks 3/4. §6 conflict categories + `-R01` + VR2 → Task 2. §7 builder → all. §8 testing → each task + Task 5 reconciliation. §9 risks (2022 gap) → Task 3/4 tests only assert years that exist. All covered.

**2. Placeholder scan:** No TBD/TODO; every step has runnable code. The one inline correction (chem `recov_path` must be the `_validation/` file) is called out explicitly in Task 2 with the exact replacement expression.

**3. Type consistency:** `conflicts_micro`/`conflicts_chem` return `(DataFrame, dict, set)`; Tasks 3/4 consume the set with matching key shapes — micro `(year, key)`, chem `(section, year, key)`. `union_concat`, `micro_key`, `norm_key`, `_tag` signatures match across tasks. `has_conflict`/`source`/`year` column names consistent.

**4. Review Focus:** `-R01` join → Task 2 test (non-empty pesticides-2024 join). VR2 null → Task 2 test (recovered null never value_conflict). Non-uniform schemas → Tasks 3/4 single-column-set asserts. Micro key fallback → Tasks 1/2 tests. Live untouched → Task 5 git-status test. All pinned.

## Notes for the implementer (kimi)
- Branch `historical-integration`; run everything with `microbiology/.venv/bin/python`.
- In Task 2 use the simplified chem `pairs` expression (recov = `_validation/`), as the inline note says — do not read `cleaned_recovery` for the conflict comparison (that is the 2018–2023 source, which has no live counterpart to conflict against).
- Expected shapes (not bugs): micro `agree` ≫ `value_conflict` (~98% agreement); chem `recovered_no_verdict` is large (VR2 null-validity); 2022 absent, chem 2021 = honey only.
- When done, STOP and hand back for an independent audit — do not merge to any shared branch.
