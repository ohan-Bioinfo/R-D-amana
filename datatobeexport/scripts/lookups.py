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
        self._section_by_code: dict[tuple[int, str], tuple[int, int]] = {}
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
        self._pest_by_name: dict[str, tuple[int | None, float | None]] = {}
        for row in _rows(ref / "pesticides.csv"):
            self._pest_by_name[normalize(row["Name"])] = (_int(row["Id"]), _float(row.get("MRL")))
        # specifications / methods / instruments by name
        self._spec = {normalize(r["Name"]): _int(r["Id"]) for r in _rows(ref / "specifications.csv")}
        self._method = {normalize(r["Name"]): _int(r["Id"]) for r in _rows(ref / "methods.csv")}
        self._instr: dict[str, int] = {}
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


def load_resolvers(ref_dir) -> Resolvers:
    return Resolvers(Path(ref_dir))
