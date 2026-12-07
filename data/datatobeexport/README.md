# datatobeexport — align our data to the NEW LIMS import format

Working folder for exporting our cleaned lab data into the **new LIMS** (fully
established). The target import contract is defined by `Import-Samples.xlsx`
(repo root). This folder holds the reference lookups extracted from it and will
hold the generated import workbooks.

```
datatobeexport/
  reference/   # the new-LIMS controlled vocabularies (extracted from Import-Samples.xlsx)
  output/      # generated import workbooks (Samples + Sample Tests) — the deliverable
  README.md
```

## The new-LIMS import model

Two sheets we POPULATE, plus 13 lookup sheets that define the allowed values/IDs.

### Target sheet 1 — `Samples` (one row per sample), 18 columns
`Sample Code` · `Sample Date` · `Sample Type` · `Establishment` · `Laboratories` ·
`Sections` · `Sample Sub Type` · `Notes` · `Sample Purpose` ·
`Technical Specification` · `Production Type` · `Sample Name` · `Weight` · `Unit` ·
`Manufacturer` · `Sample Measurements` · `Sample Source Description` ·
`Country of Origin`

### Target sheet 2 — `Sample Tests` (one row per test per sample), 12 columns
`Sample Code` · `Test` · `Min` · `Max` · `Concentration` · `Result` ·
`Laboratory` · `Section` · `Method` · `Specification` · `Instrument` · `Notes`

`Sample Code` is the foreign key linking the two sheets.

### Important: the example rows accept BOTH IDs and names
In the template's sample rows, reference columns are filled sometimes with the
numeric **Id** (e.g. Sample Type `82`, Purpose `2159`, Section `974`) and
sometimes with the **name** (`مختبر الكيمياء`, `عينة روتينية`, `Microbiology Section`).
→ OPEN QUESTION: confirm with the LIMS team whether the importer resolves by Id,
by name, or either. Safest is to emit the **Id** everywhere (unambiguous).

## Reference lookups (in `reference/`)
| file | rows | key columns |
|---|---|---|
| `sample_types.csv` | 130 | Id, **GSOCode**, Code, NameEn, NameAr |
| `sample_sub_types.csv` | 1107 | SubTypeId, SampleTypeId, names, GSOCode |
| `laboratories_sections.csv` | 7 | SectionId, LaboratoryId, Section/Laboratory names+codes |
| `tests.csv` | 1281 | Id, TestNameEn, TestNameAr, **SampleType**, **GSOCode**, Laboratory, Section, Min, Max, Unit |
| `pesticides.csv` | 378 | Id, Name, Status, Unit, MRL |
| `specifications.csv` | 86 | Id, Name (GSO standards) |
| `methods.csv` | 47 | Id, Name (ISO/GSO methods) |
| `instruments.csv` | 20 | Id, NameEn, NameAr |
| `activities.csv` | 34 | Id, NameEn, NameAr, ISICCode |
| `sample_purposes.csv` | 5 | Id, NameEn, NameAr |
| `technical_specifications.csv` | 3 | Id (Imported/Local/Unknown) |
| `origin_countries.csv` | 9 | Id, NameEn, NameAr |
| `weight_units.csv` | 4 | Id, Name, NameAr, Code (KG/G/L/ml) |

Labs/sections (chem lab Id=3, micro lab Id=4):
- Chem sections — Food Chemistry (10/F), Pesticide (11/P), Mycotoxin (12/M),
  Heavy Metal (15/H), Antibiotics & Hormones (16/A), Water Chemistry (9/W)
- Micro — Microbiology Section (14/M)

## How our data aligns (initial mapping plan)
Our cleaned data → new-LIMS fields:
- **Sample Type** ← our `gso_code_canonical` joined to `sample_types.GSOCode`
  (both use the GSO letter-number codes, e.g. `L-8` = Honey).
- **Laboratories / Sections** ← our lab + section → `laboratories_sections` Ids.
- **Test** (+ Min/Max/Unit) ← our micro pathogen/indicator names & chem analytes
  joined to `tests` (by TestNameEn/Ar within SampleType/GSOCode) and `pesticides`.
- **Result** ← our `is_valid` → `matching` / `not matching` (null → see below).
- **Concentration** ← our measured result/concentration.
- **Specification / Method / Instrument** ← our standard/method fields where present.
- **Sample Date** ← our `sampling_date` (template uses Excel date serials).
- **Country of Origin / Establishment / Activity / Manufacturer / Weight+Unit /
  Sample Sub Type / Purpose / Technical Spec** ← where we have them (several are
  absent in recovery data — see gaps).

## Open questions / gaps (to resolve before building the transformer)
1. **Id vs name** in reference columns — which does the importer expect?
2. **Mandatory columns** — which of the 18 + 12 are required vs optional?
3. **Sample Code** — mint new codes (template shows `SMP-…` / `SMP-24-…`) or
   reuse our existing SampleIDs? Must be unique and consistent across both sheets.
4. **GSO coverage** — only ~20% of recovery micro has a GSO code → those samples
   can't resolve a Sample Type; need a fallback or exclude.
5. **Test-name join** — our Arabic/English test names vs the `tests` catalog;
   expect fuzzy matches + unmapped tests.
6. **Null-validity chem** — how should "not evaluated" map to `Result`?
7. **Scope** — which data to export first: 2026 only? a year? one lab? a pilot set?
8. **Date serials** — one template example shows an implausible serial (`2929498`);
   confirm the expected date encoding.

Next step: design the export transformer (brainstorm) once the above are answered.
