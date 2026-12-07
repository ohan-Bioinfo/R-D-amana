"""Build the new-LIMS import workbook (Samples + Sample Tests) from our live
cleaned parquets. See docs/superpowers/specs/2026-10-28-lims-export-design.md."""
from __future__ import annotations
import datetime as dt
from pathlib import Path
import json
import os
import pandas as pd
from openpyxl import Workbook
from lookups import load_resolvers, Resolvers
from chem_panels import PANELS

SAMPLES_COLUMNS = ["Sample Code", "Sample Date", "Sample Type", "Establishment",
    "Laboratories", "Sections", "Sample Sub Type", "Notes", "Sample Purpose",
    "Technical Specification", "Production Type", "Sample Name", "Weight", "Unit",
    "Manufacturer", "Sample Measurements", "Sample Source Description", "Country of Origin"]
# NOTE: template literally misspells "Insturment" — kept to match the importer.
TESTS_COLUMNS = ["Sample Code", "Test", "Min", "Max", "Concentration", "Result",
    "Laboratory", "Section", "Method", "Specification", "Insturment", "Notes"]

CHEM_SECTIONS = ["food_chemistry", "pesticides", "aflatoxins", "heavy_metals",
                 "honey", "water_analysis", "veterinary_drugs", "rejected"]


def cleaned_dirs(repo) -> dict:
    repo = Path(repo)
    return {"micro": repo / "departments" / "microbiology" / "cleaned",
            "chem": repo / "departments" / "chemistry" / "cleaned",
            "micro_long": {2024: repo / "departments" / "microbiology" / "cleaned" / "data2024_long.parquet",
                           2025: repo / "data" / "Lims-data-retrived" / "_validation" / "micro_long_2025.parquet",
                           2026: repo / "data" / "Lims-data-retrived" / "_extract" / "micro" / "micro_long_2026.parquet"}}


def _isna(v) -> bool:
    try:
        return v is None or (not isinstance(v, (list, tuple)) and bool(pd.isna(v)))
    except (TypeError, ValueError):
        return False


def sig(note, export_date: dt.date) -> str:
    stamp = f"R&D export · {export_date.isoformat()}"
    note = "" if _isna(note) else str(note).strip()
    if note.lower() in ("", "nan", "<na>", "nat"):
        note = ""
    return f"{note} | {stamp}" if note else stamp


def _code(v):
    """Normalized Sample Code: NA/blank -> ""; else stripped + lowercased so the
    same physical sample matches across wide/long regardless of case."""
    if _isna(v):
        return ""
    s = str(v).strip()
    return "" if s.lower() in ("", "nan", "<na>", "nat") else s.lower()


def _s(v):
    """NA-safe passthrough: None / NaN / NaT / pd.NA -> "" (the `x or ""` idiom
    raises 'boolean value of NA is ambiguous' on pandas nullable scalars)."""
    try:
        if v is None or (not isinstance(v, (list, tuple)) and pd.isna(v)):
            return ""
    except (TypeError, ValueError):
        pass
    return v


def _blankrow():
    return {c: "" for c in SAMPLES_COLUMNS}


def _tblank():
    return {c: "" for c in TESTS_COLUMNS}


def _num(v):
    try:
        f = float(v)
        return "" if pd.isna(f) else f
    except (TypeError, ValueError):
        return ""


def map_result(validity) -> str:
    if validity is None or (not isinstance(validity, (list, tuple)) and pd.isna(validity)):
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
            name = _s(getattr(t, "test_canonical", None)) or _s(getattr(t, "test", None))
            if not code:
                r.note_unmatched("micro_skipped_no_barcode", str(y))
                continue
            if not name:
                continue
            row = _tblank()
            row.update({"Sample Code": code,
                "Test": r.resolve_test(name, _s(getattr(t, "gso_code_canonical", None))) or "",
                "Min": "", "Max": _num(getattr(t, "gso_limit_numeric", None)),
                "Concentration": _num(getattr(t, "result_numeric", None)),
                "Result": map_result(getattr(t, "validity", None)),
                "Laboratory": lab, "Section": sec,
                "Notes": sig(None, export_date)})
            out.append(row)
    return out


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
            name = _s(getattr(t, "pesticide_name", None))
            if not code or not name:
                continue
            pid, mrl = r.resolve_pesticide(name)
            limit = getattr(t, "limit_ppm", None)
            maxv = _num(limit)
            if maxv == "":
                maxv = _num(mrl)
            exceeds = getattr(t, "exceeds_limit", None)
            row = _tblank()
            row.update({"Sample Code": code,
                "Test": pid or "", "Min": 0, "Max": maxv,
                "Concentration": _num(getattr(t, "concentration_ppm", None)),
                "Result": ("not matching" if exceeds is True else
                           "matching" if exceeds is False else ""),
                "Laboratory": lab, "Section": sec,
                "Specification": r.resolve_spec(_s(getattr(t, "specification", None))) or "",
                "Insturment": r.resolve_instrument(_s(getattr(t, "analyzer", None))) or "",
                "Notes": sig(getattr(t, "testing_notes", None), export_date)})
            out.append(row)
    return out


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
            # micro links to its test rows (long) by `barcode`. 2024/2026 wide
            # carry `barcode`; 2025 wide has no barcode column and stores the same
            # id in `sample_id` (lowercased). So: barcode if present, else sample_id.
            # (wide `sample_id` for 2024 is a source-file junk id, but those rows
            # carry a real barcode, so the fallback only fires for 2025.)
            code = _code(getattr(t, "barcode", None)) or _code(getattr(t, "sample_id", None))
            if not code:
                r.note_unmatched("micro_skipped_no_code", str(y))
                continue
            if code in seen:
                continue
            row = _blankrow()
            row.update({"Sample Code": code,
                "Sample Date": _s(getattr(t, "sampling_date", None)),
                "Sample Type": r.resolve_sample_type(getattr(t, "gso_code_canonical", None)) or "",
                "Establishment": _s(getattr(t, "facility_name", None)),
                "Laboratories": lab, "Sections": sec,
                "Sample Name": _s(getattr(t, "sample_name", None)),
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
                    "Sample Date": _s(getattr(t, "sampling_date", None)),
                    "Sample Type": r.resolve_sample_type_by_name(getattr(t, "sample_category_canonical", None)) or "",
                    "Establishment": _s(getattr(t, "facility_name", None)),
                    "Laboratories": lab or "", "Sections": sec or "",
                    "Sample Name": _s(getattr(t, "sample_name", None)),
                    "Notes": sig(getattr(t, "sample_notes", None), export_date)})
                seen[code] = row
    return list(seen.values())


def drop_orphan_tests(samples, tests, r: Resolvers) -> list[dict]:
    """Enforce the Sample Code FK: keep only test rows whose sample exists in the
    Samples sheet. Dropped rows (tests for samples absent from our data) are
    counted in the manifest, never silently removed."""
    codes = {row["Sample Code"] for row in samples}
    kept = []
    for t in tests:
        if t["Sample Code"] in codes:
            kept.append(t)
        else:
            r.note_unmatched("orphan_test_dropped", t["Sample Code"])
    return kept


def write_workbook(samples, tests, out_xlsx) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Samples"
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
    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(out_json).write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")


def main(export_date: dt.date | None = None) -> int:
    export_date = export_date or dt.date.fromisoformat(os.environ.get("EXPORT_DATE", "2026-10-28"))
    repo = Path(__file__).resolve().parents[3]   # repo root (datatobeexport now under data/)
    out = repo / "data" / "datatobeexport" / "output"
    r = load_resolvers(repo / "data" / "datatobeexport" / "reference")
    dirs = cleaned_dirs(repo)
    years = [2024, 2025, 2026]
    samples = build_samples(dirs, r, export_date, years)
    tests = (build_tests_micro(dirs, r, export_date, years)
             + build_tests_pesticides(dirs, r, export_date, years)
             + build_tests_panels(dirs, r, export_date, years))
    tests = drop_orphan_tests(samples, tests, r)        # enforce Sample Code FK
    stamp = export_date.isoformat()
    write_workbook(samples, tests, out / f"LIMS_Import_{stamp}.xlsx")
    write_manifest(samples, tests, r, out / f"manifest_{stamp}.json", export_date)
    print(f"samples={len(samples)} sample_tests={len(tests)} "
          f"unmatched={ {k: sum(v.values()) for k, v in r.unmatched.items()} }")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
