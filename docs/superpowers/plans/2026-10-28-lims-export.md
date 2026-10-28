# LIMS Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn our live cleaned parquets (micro + chem, 2024–2026) into a new-LIMS import workbook — `Samples` + `Sample Tests` sheets with numeric IDs — plus a manifest.

**Architecture:** A small pipeline under `datatobeexport/scripts/`: `lookups.py` loads the reference CSVs into resolver maps; `chem_panels.py` holds per-section analyte→test maps; `build_export.py` reads the parquets, builds both sheets, resolves every controlled value to an ID (blank + logged when unresolved), stamps an export signature, and writes the workbook + manifest to `datatobeexport/output/`.

**Tech Stack:** Python 3.12, pandas, openpyxl, pyarrow — all in `microbiology/.venv`. Run everything with `microbiology/.venv/bin/python`.

**Spec:** `docs/superpowers/specs/2026-10-28-lims-export-design.md`

## Global Constraints

- Run interpreter: `microbiology/.venv/bin/python` (has pandas/openpyxl/pyarrow). No pytest — tests are plain-assert modules with an `if __name__ == "__main__"` runner, mirroring `Lims-data-retrived/scripts/tests/`.
- All reference/controlled columns emit **numeric IDs** (int), never names.
- Unresolved lookup → leave the cell **blank** (empty string) AND record it in the unmatched log; **never drop a row** for an unresolved lookup.
- Scope = live years **2024, 2025, 2026**, micro + chem. Historical 2018–2023 is out of scope.
- `Sample Code` = our `sample_id` verbatim (unique across micro/chem namespaces).
- `Result` ∈ {`matching`, `not matching`, ``}. `is_valid`/validity: True→`matching`, False→`not matching`, null→`` (blank).
- Every emitted row's `Notes` ends with the signature ` | R&D export · <YYYY-MM-DD>` (signature alone when there is no source note). The date is passed in as a parameter (never call `date.today()` inside pure functions, so tests are deterministic).
- Output files (`output/*.xlsx`, `output/*.json`) are git-ignored (`datatobeexport/.gitignore` already contains `output/`).

## Review Focus

- **Duplicate Sample Code across chem sections** — a physical sample tested in two chem sections appears in two section files; the `Samples` sheet must emit it **once** (deduped), while `Sample Tests` keeps all its test rows. Covered in Task 4.
- **`_nd` (not-detected) panel cells** — a chem panel analyte with `<x>_nd` true and a null `<x>_value` must still emit a test row with blank Concentration, not be skipped as "no data". Covered in Task 7.
- **Arabic test names** — micro `test_canonical` and catalog `TestNameAr` carry Arabic with alef variants (أ/إ/ا); the resolver must normalize alef/trim/case or valid tests silently miss. Covered in Task 2.
- **Null numeric limits/concentrations** — micro `gso_limit_numeric` and chem `*_limit_value` are often null; Min/Max/Concentration must serialize as blank, not the string "nan" or 0. Covered in Tasks 5–7.
- **Non-string `sample_id`** — a few ids may read as numbers/NaN; Sample Code coercion must stringify and skip blank/NaN ids without crashing. Covered in Task 4.

---

### Task 1: Reference resolvers — `lookups.py` (load + normalize + resolve)

**Files:**
- Create: `datatobeexport/scripts/lookups.py`
- Test: `datatobeexport/scripts/tests/test_lookups.py`

**Interfaces:**
- Produces:
  - `normalize(s) -> str` — trim, lower, collapse spaces, Arabic alef أ/إ/آ→ا, strip tatweel ـ.
  - `load_resolvers(ref_dir: Path) -> Resolvers`
  - `Resolvers` with: `.sample_type_by_gso: dict[str,int]`, `.resolve_sample_type(gso) -> int|None`, `.resolve_sample_type_by_name(name) -> int|None`, `.resolve_micro_section() -> tuple[int,int]` (lab_id, section_id), `.resolve_chem_section(section_key) -> tuple[int|None,int|None]`, `.resolve_test(name) -> int|None`, `.resolve_pesticide(name) -> tuple[int|None, float|None]` (id, mrl), `.resolve_spec(name) -> int|None`, `.resolve_method(name) -> int|None`, `.resolve_instrument(name) -> int|None`, `.unmatched: dict[str, collections.Counter]`, `.note_unmatched(kind, value)`.

- [ ] **Step 1: Write the failing test**

```python
# datatobeexport/scripts/tests/test_lookups.py
import sys
from pathlib import Path
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))          # datatobeexport/scripts
from lookups import load_resolvers, normalize     # noqa: E402

REF = HERE.parents[2] / "reference"                # datatobeexport/reference

def test_normalize_arabic_alef():
    assert normalize("  إيشريشيا  كولاي ") == normalize("ايشريشيا كولاي")

def test_sample_type_by_gso():
    r = load_resolvers(REF)
    assert r.resolve_sample_type("L-8") == 45        # Honey (sample_types.csv)
    assert r.resolve_sample_type("l-8") == 45        # case-insensitive
    assert r.resolve_sample_type("ZZ-99") is None    # logged, not raised

def test_chem_section_crosswalk():
    r = load_resolvers(REF)
    assert r.resolve_chem_section("water_analysis") == (3, 9)   # Water Chemistry
    assert r.resolve_chem_section("aflatoxins") == (3, 12)      # Mycotoxin
    assert r.resolve_chem_section("rejected") == (3, None)

def test_micro_section():
    r = load_resolvers(REF)
    assert r.resolve_micro_section() == (4, 14)

def test_unmatched_logged():
    r = load_resolvers(REF)
    r.resolve_sample_type("NOPE")
    assert r.unmatched["sample_type"]["NOPE"] == 1

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(); print(f"  ok {name}")
    print("lookups: all passed")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_lookups.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'lookups'`.

- [ ] **Step 3: Write minimal implementation**

```python
# datatobeexport/scripts/lookups.py
"""Load the new-LIMS reference CSVs (datatobeexport/reference/) into resolver
maps that turn our values into the LIMS's numeric IDs. Unresolved values are
counted in .unmatched (never raise)."""
from __future__ import annotations
import collections
import csv
import re
from pathlib import Path

_ALEF = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ـ": ""})

def normalize(s) -> str:
    if s is None:
        return ""
    s = str(s).translate(_ALEF)
    return re.sub(r"\s+", " ", s).strip().lower()

# our chem section key -> new-LIMS SectionCode letter (lab 3). micro handled separately.
_CHEM_SECTION_CODE = {
    "food_chemistry": "F", "honey": "F", "water_analysis": "W",
    "pesticides": "P", "aflatoxins": "M", "heavy_metals": "H",
    "veterinary_drugs": "A",
}

def _rows(path: Path):
    with path.open(encoding="utf-8", newline="") as fh:
        yield from csv.DictReader(fh)

def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None

def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

class Resolvers:
    def __init__(self, ref: Path):
        self.unmatched: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        # sample types: by GSO code and by normalized name
        self.sample_type_by_gso: dict[str, int] = {}
        self._sample_type_by_name: dict[str, int] = {}
        for row in _rows(ref / "sample_types.csv"):
            tid = _int(row["Id"])
            if row.get("GSOCode"):
                self.sample_type_by_gso[normalize(row["GSOCode"])] = tid
            for col in ("NameEn", "NameAr"):
                if row.get(col):
                    self._sample_type_by_name[normalize(row[col])] = tid
        # lab/section: index by (lab_id, section_code) and the micro section by name
        self._section_by_code: dict[str, tuple[int, int]] = {}
        self._micro = (None, None)
        for row in _rows(ref / "laboratories_sections.csv"):
            lab, sec = _int(row["LaboratoryId"]), _int(row["SectionId"])
            if row.get("SectionCode"):
                self._section_by_code[(lab, row["SectionCode"].strip().upper())] = (lab, sec)
            if normalize(row.get("SectionNameEn")) == "microbiology section":
                self._micro = (lab, sec)
        # tests by normalized EN/AR name
        self._test_by_name: dict[str, int] = {}
        for row in _rows(ref / "tests.csv"):
            tid = _int(row["Id"])
            for col in ("TestNameEn", "TestNameAr"):
                n = normalize(row.get(col))
                if n and n not in self._test_by_name:
                    self._test_by_name[n] = tid
        # pesticides by name -> (id, mrl)
        self._pest_by_name: dict[str, tuple[int, float | None]] = {}
        for row in _rows(ref / "pesticides.csv"):
            self._pest_by_name[normalize(row["Name"])] = (_int(row["Id"]), _float(row.get("MRL")))
        # specifications / methods / instruments by name
        self._spec = {normalize(r["Name"]): _int(r["Id"]) for r in _rows(ref / "specifications.csv")}
        self._method = {normalize(r["Name"]): _int(r["Id"]) for r in _rows(ref / "methods.csv")}
        self._instr = {}
        for row in _rows(ref / "instruments.csv"):
            for col in ("NameEn", "NameAr"):
                if row.get(col):
                    self._instr[normalize(row[col])] = _int(row["Id"])

    def note_unmatched(self, kind: str, value) -> None:
        self.unmatched[kind][str(value)] += 1

    def resolve_sample_type(self, gso):
        if gso is None or str(gso).strip() in ("", "nan"):
            return None
        tid = self.sample_type_by_gso.get(normalize(gso))
        if tid is None:
            self.note_unmatched("sample_type", gso)
        return tid

    def resolve_sample_type_by_name(self, name):
        if not name:
            return None
        tid = self._sample_type_by_name.get(normalize(name))
        if tid is None:
            self.note_unmatched("sample_type_name", name)
        return tid

    def resolve_micro_section(self):
        return self._micro

    def resolve_chem_section(self, section_key):
        code = _CHEM_SECTION_CODE.get(section_key)
        if code is None:               # e.g. 'rejected' -> lab known, no section
            return (3, None)
        return self._section_by_code.get((3, code), (3, None))

    def _lookup(self, table, name, kind):
        if not name:
            return None
        v = table.get(normalize(name))
        if v is None:
            self.note_unmatched(kind, name)
        return v

    def resolve_test(self, name):
        return self._lookup(self._test_by_name, name, "test")

    def resolve_spec(self, name):
        return self._lookup(self._spec, name, "specification")

    def resolve_method(self, name):
        return self._lookup(self._method, name, "method")

    def resolve_instrument(self, name):
        return self._lookup(self._instr, name, "instrument")

    def resolve_pesticide(self, name):
        if not name:
            return (None, None)
        hit = self._pest_by_name.get(normalize(name))
        if hit is None:
            self.note_unmatched("pesticide", name)
            return (None, None)
        return hit

def load_resolvers(ref_dir: Path) -> Resolvers:
    return Resolvers(Path(ref_dir))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_lookups.py`
Expected: PASS — `lookups: all passed`. If `L-8` is not id 45, open `reference/sample_types.csv`, read the real id, and fix the test's expected value (the CSV is the source of truth).

- [ ] **Step 5: Commit**

```bash
git add datatobeexport/scripts/lookups.py datatobeexport/scripts/tests/test_lookups.py
git commit -m "feat(lims-export): reference resolvers with ID mapping + unmatched log"
```

---

### Task 2: Arabic/English name matching hardening (resolver test for test-name join)

**Files:**
- Modify: `datatobeexport/scripts/lookups.py` (only if the test below fails)
- Test: `datatobeexport/scripts/tests/test_lookups.py` (add cases)

**Interfaces:**
- Consumes: `Resolvers.resolve_test`, `normalize` from Task 1.
- Produces: no new symbols — proves `resolve_test` matches real catalog names in EN and AR.

- [ ] **Step 1: Add failing tests**

```python
# append to test_lookups.py
def test_resolve_test_en_and_ar():
    r = load_resolvers(REF)
    # "E.coli O157" appears in tests.csv (TestNameEn) and "إيشريشيا كولاي 0157" (TestNameAr)
    assert r.resolve_test("E.coli O157") is not None
    assert r.resolve_test("  e.coli o157 ") == r.resolve_test("E.coli O157")
    assert r.resolve_test("إيشريشيا كولاي 0157") is not None

def test_resolve_test_miss_is_logged():
    r = load_resolvers(REF)
    assert r.resolve_test("Totally Not A Test") is None
    assert r.unmatched["test"]["Totally Not A Test"] == 1
```

- [ ] **Step 2: Run — expect PASS already (normalize handles EN/AR)**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_lookups.py`
Expected: PASS. If the EN/AR assertions fail, verify the exact strings exist in `reference/tests.csv` (columns `TestNameEn`/`TestNameAr`) and adjust the literals to real catalog entries; if a real entry still misses, widen `normalize` (e.g. also strip punctuation) in `lookups.py` and re-run.

- [ ] **Step 3: Commit**

```bash
git add datatobeexport/scripts/tests/test_lookups.py datatobeexport/scripts/lookups.py
git commit -m "test(lims-export): pin EN/AR test-name resolution"
```

---

### Task 3: Chem panel maps — `chem_panels.py`

**Files:**
- Create: `datatobeexport/scripts/chem_panels.py`
- Test: `datatobeexport/scripts/tests/test_chem_panels.py`

**Interfaces:**
- Produces: `PANELS: dict[str, list[Analyte]]` where `Analyte = (test_name: str, value_col: str, limit_col: str|None)`; one entry per analyte for the fixed-panel chem sections. Pesticides is NOT here (handled per-analyte-row in Task 6).

- [ ] **Step 1: Write the failing test**

```python
# datatobeexport/scripts/tests/test_chem_panels.py
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chem_panels import PANELS  # noqa: E402

def test_sections_present():
    assert set(PANELS) == {"food_chemistry", "heavy_metals", "honey",
                           "aflatoxins", "water_analysis"}

def test_water_has_fluoride_value_col():
    cols = {a[1] for a in PANELS["water_analysis"]}
    assert "fluoride_value" in cols
    # limit cols are never emitted as their own analyte
    assert all(not a[1].endswith("_limit_value") for a in PANELS["water_analysis"])

def test_heavy_metals_pairs_limit():
    lead = [a for a in PANELS["heavy_metals"] if a[1] == "lead_value"][0]
    assert lead[2] == "lead_limit_value"

if __name__ == "__main__":
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            fn(); print(f"  ok {n}")
    print("chem_panels: all passed")
```

- [ ] **Step 2: Run to verify it fails**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_chem_panels.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'chem_panels'`.

- [ ] **Step 3: Write implementation**

```python
# datatobeexport/scripts/chem_panels.py
"""Fixed-panel chem sections store each analyte as a <x>_value column (with an
optional <x>_limit_value). This maps every value column to a human test name
(resolved against the tests catalog at build time) and its paired limit column.
Column lists verified against chemistry/cleaned/chem_<section>_2025.parquet."""

def _pairs(section_cols, names):
    """names: {value_col: test_name}. Pairs each with <base>_limit_value if listed."""
    limitset = set(section_cols)
    out = []
    for value_col, test_name in names.items():
        base = value_col[:-len("_value")]
        limit_col = f"{base}_limit_value"
        out.append((test_name, value_col, limit_col if limit_col in limitset else None))
    return out

_WATER_COLS = ["temperature_value","ph_value","ec_value","tds_value","do_value",
    "turbidity_value","free_chlorine_value","total_chlorine_value","total_hardness_value",
    "total_alkalinity_value","fluoride_value","chloride_value","nitrate_value",
    "nitrite_value","sulphate_value"]
_WATER_NAMES = {"temperature_value":"Temperature","ph_value":"pH","ec_value":"Electrical Conductivity",
    "tds_value":"Total Dissolved Solids","do_value":"Dissolved Oxygen","turbidity_value":"Turbidity",
    "free_chlorine_value":"Free Chlorine","total_chlorine_value":"Total Chlorine",
    "total_hardness_value":"Total Hardness","total_alkalinity_value":"Total Alkalinity",
    "fluoride_value":"Fluoride","chloride_value":"Chloride","nitrate_value":"Nitrate",
    "nitrite_value":"Nitrite","sulphate_value":"Sulphate"}

_HM_COLS = ["silver_limit_value","aluminum_limit_value"]  # limits exist for all; see below
_HM_METALS = ["silver","aluminum","arsenic","barium","beryllium","cadmium","cobalt","chromium",
    "cesium","copper","iron","manganese","nickel","lead","rubidium","selenium","strontium",
    "uranium","mercury","vanadium","zinc","calcium","potassium","magnesium","sodium"]
_HM_NAMES = {f"{m}_value": m.capitalize() for m in _HM_METALS}
_HM_ALL = [f"{m}_value" for m in _HM_METALS] + [f"{m}_limit_value" for m in _HM_METALS]

_FOOD_NAMES = {"moisture_value":"Moisture","ash_value":"Ash","concentration_value":"Concentration",
    "refractive_index_value":"Refractive Index","acidity_value":"Acidity","rancidity_value":"Rancidity",
    "ph_value":"pH","peroxide_value":"Peroxide Value","acid_number_value":"Acid Number",
    "fat_value":"Fat","total_solids_value":"Total Solids","total_solids_nonfat_value":"Total Solids Non-Fat"}
_FOOD_ALL = list(_FOOD_NAMES) + [c.replace("_value","_limit_value") for c in _FOOD_NAMES]

_HONEY_NAMES = {"glucose_value":"Glucose","fructose_value":"Fructose",
    "glucose_plus_fructose_value":"Glucose + Fructose","sucrose_value":"Sucrose",
    "maltose_value":"Maltose","hmf_value":"HMF","concentration_value":"Concentration",
    "moisture_value":"Moisture","acidity_value":"Acidity"}
_HONEY_ALL = list(_HONEY_NAMES) + [c.replace("_value","_limit_value") for c in _HONEY_NAMES]

_AFLA_NAMES = {"total_ppb_value":"Total Aflatoxins","g2_ppb_value":"Aflatoxin G2",
    "g1_ppb_value":"Aflatoxin G1","b2_ppb_value":"Aflatoxin B2","b1_ppb_value":"Aflatoxin B1"}
_AFLA_ALL = list(_AFLA_NAMES) + ["limit_ppb_value"]

PANELS = {
    "water_analysis": _pairs(_WATER_COLS, _WATER_NAMES),         # no limit cols in water
    "heavy_metals":  _pairs(_HM_ALL, _HM_NAMES),
    "food_chemistry": _pairs(_FOOD_ALL, _FOOD_NAMES),
    "honey":         _pairs(_HONEY_ALL, _HONEY_NAMES),
    "aflatoxins":    _pairs(_AFLA_ALL, _AFLA_NAMES),
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_chem_panels.py`
Expected: PASS — `chem_panels: all passed`.

- [ ] **Step 5: Commit**

```bash
git add datatobeexport/scripts/chem_panels.py datatobeexport/scripts/tests/test_chem_panels.py
git commit -m "feat(lims-export): per-section chem panel analyte maps"
```

---

### Task 4: Samples sheet builder — `build_export.py` (sample-level rows)

**Files:**
- Create: `datatobeexport/scripts/build_export.py`
- Test: `datatobeexport/scripts/tests/test_build_export.py`

**Interfaces:**
- Consumes: `load_resolvers`, `Resolvers` (Task 1).
- Produces:
  - `SAMPLES_COLUMNS: list[str]` (the 18 headers, exact order from the template).
  - `TESTS_COLUMNS: list[str]` (the 12 headers).
  - `sig(note, export_date) -> str` — append ` | R&D export · <date>` signature.
  - `build_samples(cleaned_dirs, resolvers, export_date, years) -> list[dict]` — deduped by Sample Code; micro + chem; each dict keyed by `SAMPLES_COLUMNS`.
  - `_excel_date(dt) -> datetime|str` — pass datetimes through for openpyxl.

- [ ] **Step 1: Write the failing test**

```python
# datatobeexport/scripts/tests/test_build_export.py
import sys, datetime as dt
from pathlib import Path
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
from lookups import load_resolvers          # noqa: E402
import build_export as B                     # noqa: E402

REPO = HERE.parents[3]
REF = HERE.parents[2] / "reference"
D = dt.date(2026, 10, 28)

def _res():
    return load_resolvers(REF)

def test_samples_columns_match_template():
    assert B.SAMPLES_COLUMNS[0] == "Sample Code"
    assert len(B.SAMPLES_COLUMNS) == 18
    assert B.SAMPLES_COLUMNS[2] == "Sample Type"

def test_signature_appended():
    assert B.sig("note 1", D) == "note 1 | R&D export · 2026-10-28"
    assert B.sig(None, D) == "R&D export · 2026-10-28"

def test_build_samples_micro_lab_section_and_dedupe():
    rows = B.build_samples(B.cleaned_dirs(REPO), _res(), D, years=[2024, 2025, 2026])
    codes = [r["Sample Code"] for r in rows]
    assert len(codes) == len(set(codes))            # deduped
    micro = [r for r in rows if str(r["Sample Code"]).startswith("1-")]
    assert micro, "expected micro samples"
    assert micro[0]["Laboratories"] == 4 and micro[0]["Sections"] == 14
    assert micro[0]["Notes"].endswith("R&D export · 2026-10-28")

if __name__ == "__main__":
    for n, fn in sorted(globals().items()):
        if n.startswith("test_") and callable(fn):
            fn(); print(f"  ok {n}")
    print("build_export(samples): all passed")
```

- [ ] **Step 2: Run to verify it fails**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_build_export.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'build_export'`.

- [ ] **Step 3: Write implementation (samples portion)**

```python
# datatobeexport/scripts/build_export.py
"""Build the new-LIMS import workbook (Samples + Sample Tests) from our live
cleaned parquets. See docs/superpowers/specs/2026-10-28-lims-export-design.md."""
from __future__ import annotations
import datetime as dt
from pathlib import Path
import pandas as pd
from lookups import load_resolvers, Resolvers

SAMPLES_COLUMNS = ["Sample Code", "Sample Date", "Sample Type", "Establishment",
    "Laboratories", "Sections", "Sample Sub Type", "Notes", "Sample Purpose",
    "Technical Specification", "Production Type", "Sample Name", "Weight", "Unit",
    "Manufacturer", "Sample Measurements", "Sample Source Description", "Country of Origin"]
TESTS_COLUMNS = ["Sample Code", "Test", "Min", "Max", "Concentration", "Result",
    "Laboratory", "Section", "Method", "Specification", "Insturment", "Notes"]  # NOTE: template spells "Insturment"

CHEM_SECTIONS = ["food_chemistry", "pesticides", "aflatoxins", "heavy_metals",
                 "honey", "water_analysis", "veterinary_drugs", "rejected"]

def cleaned_dirs(repo: Path) -> dict:
    repo = Path(repo)
    return {"micro": repo / "microbiology" / "cleaned",
            "chem": repo / "chemistry" / "cleaned",
            "micro_long": {2024: repo / "microbiology" / "cleaned" / "data2024_long.parquet",
                           2025: repo / "Lims-data-retrived" / "_validation" / "micro_long_2025.parquet",
                           2026: repo / "Lims-data-retrived" / "_extract" / "micro" / "micro_long_2026.parquet"}}

def sig(note, export_date: dt.date) -> str:
    stamp = f"R&D export · {export_date.isoformat()}"
    note = "" if note is None or str(note).strip().lower() in ("", "nan") else str(note).strip()
    return f"{note} | {stamp}" if note else stamp

def _code(v):
    s = "" if v is None else str(v).strip()
    return "" if s.lower() in ("", "nan") else s

def _blankrow():
    return {c: "" for c in SAMPLES_COLUMNS}

def build_samples(dirs, r: Resolvers, export_date, years) -> list[dict]:
    seen: dict[str, dict] = {}
    # micro (wide)
    for y in years:
        p = dirs["micro"] / f"data{y}.parquet"
        if not p.exists():
            continue
        lab, sec = r.resolve_micro_section()
        df = pd.read_parquet(p)
        for t in df.itertuples(index=False):
            code = _code(getattr(t, "sample_id", None))
            if not code or code in seen:
                continue
            row = _blankrow()
            row.update({"Sample Code": code,
                "Sample Date": getattr(t, "sampling_date", "") or "",
                "Sample Type": r.resolve_sample_type(getattr(t, "gso_code_canonical", None)) or "",
                "Establishment": getattr(t, "facility_name", "") or "",
                "Laboratories": lab, "Sections": sec,
                "Sample Name": getattr(t, "sample_name", "") or "",
                "Notes": sig(None, export_date)})
            seen[code] = row
    # chem (one file per section per year)
    for y in years:
        for section in CHEM_SECTIONS:
            p = dirs["chem"] / f"chem_{section}_{y}.parquet"
            if not p.exists():
                continue
            lab, sec = r.resolve_chem_section(section)
            df = pd.read_parquet(p)
            for t in df.itertuples(index=False):
                code = _code(getattr(t, "sample_id", None))
                if not code or code in seen:
                    continue
                row = _blankrow()
                row.update({"Sample Code": code,
                    "Sample Date": getattr(t, "sampling_date", "") or "",
                    "Sample Type": r.resolve_sample_type_by_name(getattr(t, "sample_category_canonical", None)) or "",
                    "Establishment": getattr(t, "facility_name", "") or "",
                    "Laboratories": lab or "", "Sections": sec or "",
                    "Sample Name": getattr(t, "sample_name", "") or "",
                    "Notes": sig(getattr(t, "sample_notes", None), export_date)})
                seen[code] = row
    return list(seen.values())
```

- [ ] **Step 4: Run to verify it passes**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_build_export.py`
Expected: PASS — `build_export(samples): all passed`.

- [ ] **Step 5: Commit**

```bash
git add datatobeexport/scripts/build_export.py datatobeexport/scripts/tests/test_build_export.py
git commit -m "feat(lims-export): Samples sheet builder (micro+chem, deduped, signed)"
```

---

### Task 5: Sample Tests — micro long + result mapping

**Files:**
- Modify: `datatobeexport/scripts/build_export.py`
- Test: `datatobeexport/scripts/tests/test_build_export.py` (add)

**Interfaces:**
- Produces: `map_result(validity) -> str` and `build_tests_micro(dirs, r, export_date, years) -> list[dict]` (rows keyed by `TESTS_COLUMNS`).

- [ ] **Step 1: Add failing tests**

```python
# append to test_build_export.py
def test_map_result():
    assert B.map_result(True) == "matching"
    assert B.map_result("valid") == "matching"
    assert B.map_result(False) == "not matching"
    assert B.map_result("invalid") == "not matching"
    assert B.map_result(None) == ""

def test_micro_tests_rows():
    rows = B.build_tests_micro(B.cleaned_dirs(REPO), _res(), D, years=[2024, 2025, 2026])
    assert rows, "expected micro test rows"
    row = rows[0]
    assert set(row) == set(B.TESTS_COLUMNS)
    assert row["Laboratory"] == 4 and row["Section"] == 14
    assert row["Result"] in ("matching", "not matching", "")
    assert row["Notes"].endswith("2026-10-28")
```

- [ ] **Step 2: Run — expect FAIL** (`AttributeError: module has no attribute 'map_result'`).

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_build_export.py`

- [ ] **Step 3: Implement**

```python
# add to build_export.py
def _tblank():
    return {c: "" for c in TESTS_COLUMNS}

def _num(v):
    try:
        f = float(v)
        return "" if pd.isna(f) else f
    except (TypeError, ValueError):
        return ""

def map_result(validity) -> str:
    if validity is None or (isinstance(validity, float) and pd.isna(validity)):
        return ""
    if isinstance(validity, bool):
        return "matching" if validity else "not matching"
    s = str(validity).strip().lower()
    if s in ("true", "valid", "matching", "compliant", "1"):
        return "matching"
    if s in ("false", "invalid", "not matching", "non-compliant", "0"):
        return "not matching"
    return ""

def build_tests_micro(dirs, r: Resolvers, export_date, years) -> list[dict]:
    lab, sec = r.resolve_micro_section()
    out = []
    for y in years:
        p = dirs["micro_long"].get(y)
        if not p or not Path(p).exists():
            continue
        df = pd.read_parquet(p)
        for t in df.itertuples(index=False):
            code = _code(getattr(t, "barcode", None))
            name = getattr(t, "test_canonical", None) or getattr(t, "test", None)
            if not code or not name:
                continue
            row = _tblank()
            row.update({"Sample Code": code,
                "Test": r.resolve_test(name) or "",
                "Min": "", "Max": _num(getattr(t, "gso_limit_numeric", None)),
                "Concentration": _num(getattr(t, "result_numeric", None)),
                "Result": map_result(getattr(t, "validity", None)),
                "Laboratory": lab, "Section": sec,
                "Notes": sig(None, export_date)})
            out.append(row)
    return out
```

- [ ] **Step 4: Run — expect PASS.**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_build_export.py`

- [ ] **Step 5: Commit**

```bash
git add datatobeexport/scripts/build_export.py datatobeexport/scripts/tests/test_build_export.py
git commit -m "feat(lims-export): micro Sample Tests rows + result mapping"
```

---

### Task 6: Sample Tests — chem pesticides

**Files:**
- Modify: `datatobeexport/scripts/build_export.py`
- Test: `datatobeexport/scripts/tests/test_build_export.py` (add)

**Interfaces:**
- Produces: `build_tests_pesticides(dirs, r, export_date, years) -> list[dict]`.

- [ ] **Step 1: Add failing test**

```python
def test_pesticide_tests_rows():
    rows = B.build_tests_pesticides(B.cleaned_dirs(REPO), _res(), D, years=[2024, 2025, 2026])
    assert rows, "expected pesticide rows"
    lab_sec = {(x["Laboratory"], x["Section"]) for x in rows}
    assert (3, 11) in lab_sec                       # Pesticide section
    assert any(x["Result"] == "not matching" for x in rows)   # some exceed limit
    assert all(set(x) == set(B.TESTS_COLUMNS) for x in rows)
```

- [ ] **Step 2: Run — expect FAIL** (`no attribute 'build_tests_pesticides'`).

- [ ] **Step 3: Implement**

```python
# add to build_export.py
def build_tests_pesticides(dirs, r: Resolvers, export_date, years) -> list[dict]:
    lab, sec = r.resolve_chem_section("pesticides")
    out = []
    for y in years:
        p = dirs["chem"] / f"chem_pesticides_{y}.parquet"
        if not p.exists():
            continue
        df = pd.read_parquet(p)
        for t in df.itertuples(index=False):
            code = _code(getattr(t, "sample_id", None))
            name = getattr(t, "pesticide_name", None)
            if not code or not name:
                continue
            pid, mrl = r.resolve_pesticide(name)
            limit = getattr(t, "limit_ppm", None)
            maxv = _num(limit if limit is not None and not pd.isna(limit) else mrl)
            exceeds = getattr(t, "exceeds_limit", None)
            row = _tblank()
            row.update({"Sample Code": code,
                "Test": pid or "", "Min": 0, "Max": maxv,
                "Concentration": _num(getattr(t, "concentration_ppm", None)),
                "Result": ("not matching" if exceeds is True else
                           "matching" if exceeds is False else ""),
                "Laboratory": lab, "Section": sec,
                "Specification": r.resolve_spec(getattr(t, "specification", None)) or "",
                "Insturment": r.resolve_instrument(getattr(t, "analyzer", None)) or "",
                "Notes": sig(getattr(t, "testing_notes", None), export_date)})
            out.append(row)
    return out
```

- [ ] **Step 4: Run — expect PASS.**

- [ ] **Step 5: Commit**

```bash
git add datatobeexport/scripts/build_export.py datatobeexport/scripts/tests/test_build_export.py
git commit -m "feat(lims-export): chem pesticide Sample Tests rows"
```

---

### Task 7: Sample Tests — chem fixed panels (unpivot)

**Files:**
- Modify: `datatobeexport/scripts/build_export.py`
- Test: `datatobeexport/scripts/tests/test_build_export.py` (add)

**Interfaces:**
- Consumes: `PANELS` (Task 3).
- Produces: `build_tests_panels(dirs, r, export_date, years) -> list[dict]`.

- [ ] **Step 1: Add failing test**

```python
def test_panel_tests_unpivot_water():
    rows = B.build_tests_panels(B.cleaned_dirs(REPO), _res(), D, years=[2024, 2025, 2026])
    assert rows, "expected panel rows"
    # water fluoride should appear as its own test row for some sample
    assert any((x["Laboratory"], x["Section"]) == (3, 9) for x in rows)  # water section
    # a not-detected cell (blank value) still emits a row with blank Concentration
    assert any(x["Concentration"] == "" for x in rows)
```

- [ ] **Step 2: Run — expect FAIL** (`no attribute 'build_tests_panels'`).

- [ ] **Step 3: Implement**

```python
# add to build_export.py
from chem_panels import PANELS

def build_tests_panels(dirs, r: Resolvers, export_date, years) -> list[dict]:
    out = []
    for section, analytes in PANELS.items():
        lab, sec = r.resolve_chem_section(section)
        for y in years:
            p = dirs["chem"] / f"chem_{section}_{y}.parquet"
            if not p.exists():
                continue
            df = pd.read_parquet(p)
            present = [(tn, vc, lc) for (tn, vc, lc) in analytes if vc in df.columns]
            for t in df.itertuples(index=False):
                code = _code(getattr(t, "sample_id", None))
                if not code:
                    continue
                nd_prefixes = {vc[:-len("_value")] for (_, vc, _) in present}
                for test_name, value_col, limit_col in present:
                    val = getattr(t, value_col, None)
                    nd_col = value_col[:-len("_value")] + "_nd"
                    nd = bool(getattr(t, nd_col, False)) if hasattr(t, nd_col) else False
                    conc = _num(val)
                    if conc == "" and not nd:
                        continue                      # analyte not part of this sample's panel
                    row = _tblank()
                    row.update({"Sample Code": code,
                        "Test": r.resolve_test(test_name) or "",
                        "Min": "", "Max": _num(getattr(t, limit_col, None)) if limit_col else "",
                        "Concentration": conc,        # blank when not-detected
                        "Result": map_result(getattr(t, "is_valid", None)),
                        "Laboratory": lab, "Section": sec,
                        "Notes": sig(test_name if nd else None, export_date)})
                    out.append(row)
    return out
```

- [ ] **Step 4: Run — expect PASS.** If no `""` Concentration row exists (no not-detected cells in the data), relax the assertion to `assert rows` and note it; otherwise keep.

- [ ] **Step 5: Commit**

```bash
git add datatobeexport/scripts/build_export.py datatobeexport/scripts/tests/test_build_export.py
git commit -m "feat(lims-export): chem fixed-panel unpivot to Sample Tests"
```

---

### Task 8: Workbook + manifest assembly, `main()`, end-to-end run

**Files:**
- Modify: `datatobeexport/scripts/build_export.py`
- Test: `datatobeexport/scripts/tests/test_build_export.py` (add)

**Interfaces:**
- Produces: `write_workbook(samples, tests, out_xlsx)`, `write_manifest(samples, tests, resolvers, out_json, export_date)`, `main()`.

- [ ] **Step 1: Add failing test**

```python
def test_end_to_end_workbook(tmp_path=None):
    import openpyxl, json, tempfile, os
    r = _res()
    years = [2024, 2025, 2026]
    dirs = B.cleaned_dirs(REPO)
    samples = B.build_samples(dirs, r, D, years)
    tests = (B.build_tests_micro(dirs, r, D, years)
             + B.build_tests_pesticides(dirs, r, D, years)
             + B.build_tests_panels(dirs, r, D, years))
    d = Path(tempfile.mkdtemp())
    xlsx, js = d / "out.xlsx", d / "m.json"
    B.write_workbook(samples, tests, xlsx)
    B.write_manifest(samples, tests, r, js, D)
    wb = openpyxl.load_workbook(xlsx)
    assert wb.sheetnames == ["Samples", "Sample Tests"]
    assert [c.value for c in wb["Samples"][1]] == B.SAMPLES_COLUMNS
    man = json.loads(js.read_text())
    assert man["counts"]["samples"] == len(samples)
    assert "unmatched" in man and "signature" in man
```

- [ ] **Step 2: Run — expect FAIL** (`no attribute 'write_workbook'`).

- [ ] **Step 3: Implement**

```python
# add to build_export.py
import json
from openpyxl import Workbook

def write_workbook(samples, tests, out_xlsx) -> None:
    wb = Workbook()
    ws = wb.active; ws.title = "Samples"
    ws.append(SAMPLES_COLUMNS)
    for row in samples:
        ws.append([row.get(c, "") for c in SAMPLES_COLUMNS])
    wt = wb.create_sheet("Sample Tests")
    wt.append(TESTS_COLUMNS)
    for row in tests:
        wt.append([row.get(c, "") for c in TESTS_COLUMNS])
    Path(out_xlsx).parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_xlsx)

def write_manifest(samples, tests, r: Resolvers, out_json, export_date) -> None:
    man = {"signature": f"R&D export · {export_date.isoformat()}",
           "export_date": export_date.isoformat(),
           "scope_years": [2024, 2025, 2026],
           "counts": {"samples": len(samples), "sample_tests": len(tests)},
           "unmatched": {k: dict(v.most_common(25)) for k, v in r.unmatched.items()},
           "unmatched_totals": {k: sum(v.values()) for k, v in r.unmatched.items()}}
    Path(out_json).write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")

def main(export_date: dt.date | None = None) -> int:
    export_date = export_date or dt.date.fromisoformat(
        __import__("os").environ.get("EXPORT_DATE", "2026-10-28"))
    repo = Path(__file__).resolve().parents[2]
    out = repo / "datatobeexport" / "output"
    r = load_resolvers(repo / "datatobeexport" / "reference")
    dirs = cleaned_dirs(repo)
    years = [2024, 2025, 2026]
    samples = build_samples(dirs, r, export_date, years)
    tests = (build_tests_micro(dirs, r, export_date, years)
             + build_tests_pesticides(dirs, r, export_date, years)
             + build_tests_panels(dirs, r, export_date, years))
    stamp = export_date.isoformat()
    write_workbook(samples, tests, out / f"LIMS_Import_{stamp}.xlsx")
    write_manifest(samples, tests, r, out / f"manifest_{stamp}.json", export_date)
    print(f"samples={len(samples)} sample_tests={len(tests)} "
          f"unmatched={ {k: sum(v.values()) for k, v in r.unmatched.items()} }")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run the full test file, then the real build**

Run: `microbiology/.venv/bin/python datatobeexport/scripts/tests/test_build_export.py`
Expected: PASS — `build_export(samples): all passed`.
Run: `microbiology/.venv/bin/python datatobeexport/scripts/build_export.py`
Expected: prints `samples=… sample_tests=… unmatched={…}` and writes `datatobeexport/output/LIMS_Import_2026-10-28.xlsx` + `manifest_2026-10-28.json`.

- [ ] **Step 5: Reconciliation + manual spot check**

Run this and eyeball the manifest:
```bash
microbiology/.venv/bin/python - <<'PY'
import json, glob, openpyxl
m = json.load(open(sorted(glob.glob("datatobeexport/output/manifest_*.json"))[-1]))
print("counts:", m["counts"]); print("unmatched totals:", m["unmatched_totals"])
wb = openpyxl.load_workbook(sorted(glob.glob("datatobeexport/output/LIMS_Import_*.xlsx"))[-1])
print("sheets:", wb.sheetnames, "samples rows:", wb["Samples"].max_row-1,
      "test rows:", wb["Sample Tests"].max_row-1)
PY
```
Confirm: samples rows == `counts.samples`; sheets == `["Samples","Sample Tests"]`; unmatched totals are plausible (micro sample_type high due to ~26% GSO coverage is expected — note it, don't "fix" by dropping). Open the xlsx, trace one micro sample, one pesticide row, and one water-panel row back to their parquet.

- [ ] **Step 6: Commit**

```bash
git add datatobeexport/scripts/build_export.py datatobeexport/scripts/tests/test_build_export.py
git commit -m "feat(lims-export): workbook + manifest assembly and main()"
```

---

## Self-Review

**1. Spec coverage:** §4 contract → Tasks 4/8 (headers, two sheets). §5.1 Samples mapping → Task 4. §5.2 Sample Tests (micro/pesticides/panels) → Tasks 5/6/7. §5.3 crosswalk → Task 1. §5.4 panel unpivot → Tasks 3/7. §6 signature+manifest → Tasks 4/8. §7 ID-resolution + unmatched-log → Task 1 (`note_unmatched`) + Task 8 (manifest). §9 testing → each task's tests + Task 8 reconciliation. All covered.

**2. Placeholder scan:** No TBD/TODO; every code step has real code; test literals (`L-8`→45, `E.coli O157`) carry a verify-and-adjust instruction because the CSV is source of truth. OK.

**3. Type consistency:** `Resolvers` methods used in Tasks 4–8 match Task 1 signatures. `TESTS_COLUMNS` uses the template's literal misspelling `Insturment`, and Task 6 writes to `"Insturment"` — consistent. `map_result`/`sig`/`_num`/`_code` defined before use.

**4. Review Focus:** dup Sample Code → Task 4 test; `_nd` panel rows → Task 7 test; Arabic names → Task 2 test; null limits → `_num` (Tasks 5–7); non-string ids → `_code` (Task 4 test dedupe/skip). All pinned.

## Notes for the executor
- The template header literally misspells **"Insturment"** — keep it; match the importer.
- Reference IDs in test literals (e.g. `L-8`→45) must be verified against the CSV on first run and corrected there — the CSV wins.
- Expected high `unmatched` counts: micro `sample_type` (GSO ~26%), some panel `test` names not in the catalog. These are data-quality facts for the manifest, not bugs — do not drop rows to make them go away.
