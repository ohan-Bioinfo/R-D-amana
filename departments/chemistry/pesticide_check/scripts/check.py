"""Strict-comparison conformity rules engine.

Pure and deterministic: given a measured concentration and the (already matched)
substance + commodity, decide conforming / non_conforming / needs_review against
the GSO 382:2021 reference. No network, no LLM. Every verdict carries the rule it
was decided by and the MRL provenance.

Rule order (spec §7): needs_review (either match missing) -> nd -> prohibited ->
numeric MRL -> default 0.01 for an unlisted (substance, commodity).
"""
from __future__ import annotations
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))  # chemistry/scripts/_common
from build_mrl_db import SOURCE, VERSION, OUT_PARQUET  # noqa: E402
from match import (match_substance, match_commodity, load_aliases,  # noqa: E402
                   load_commodity_map, load_crosswalk, normalize_name, normalize_commodity, REF_DIR)
from _common import parse_nd_to_float  # noqa: E402

# Stateless by design: results are returned inline and never persisted. The only
# thing that outlives a request is the curated learning in reference/*.csv.

# Logical field -> accepted header aliases (chem_pesticides.yaml style).
COLUMN_ALIASES = {
    "sample_id": ["Sample ID"],
    "sample_name": ["Sample Name", "Sample name"],
    "sample_category": ["Sample Category"],
    "pesticide_name": ["Detected Pesticide Name", "Pesticide name"],
    "concentration_ppm": ["Concentration (ppm)"],
    "analyzer": ["Analyzer Instrument", "Analyzer"],
    "limit_ppm": ["Limit (ppm)"],
}
# Display labels for the rejection message.
_REQUIRED_LABELS = {
    "sample_id": "Sample ID",
    "pesticide_name": "Detected Pesticide Name",
    "concentration_ppm": "Concentration (ppm)",
}

_REF_CACHE: ReferenceIndex | None = None
_EU_PARQUET = Path(__file__).resolve().parents[1] / "reference_db" / "eu_mrl.parquet"


def _reference() -> "ReferenceIndex":
    """Load the source hierarchy: GSO 382:2021 (primary) then the EU snapshot if it
    has been imported (fallback). Drop more dated snapshots in later."""
    global _REF_CACHE
    if _REF_CACHE is None:
        paths = [OUT_PARQUET]
        if _EU_PARQUET.exists():
            paths.append(_EU_PARQUET)
        equiv: dict[str, list[str]] = {}
        for g, e in load_crosswalk():            # bidirectional GSO<->EU commodity equivalence
            ng, ne = normalize_commodity(g), normalize_commodity(e)
            equiv.setdefault(ng, []).append(ne)
            equiv.setdefault(ne, []).append(ng)
        _REF_CACHE = ReferenceIndex.from_parquet(paths, equiv=equiv)
    return _REF_CACHE


class ReferenceIndex:
    """(substance, commodity) -> reference row, built from the Task 1 parquet."""

    def __init__(self, sources, equiv: dict[str, list[str]] | None = None):
        """`sources` is one DataFrame or a list of DataFrames in PRIORITY order
        (e.g. [GSO, EU]). Each row keeps its own `source`/`version` columns.
        Keyed by NORMALIZED (substance, commodity) so spelling variants collapse.
        Lookup tries each source in order and returns the first hit, so a
        higher-priority source (GSO) overrides a lower one (EU) for the same pair.
        `equiv` maps a normalized commodity to equivalent normalized commodities
        (the GSO<->EU crosswalk), tried only when the direct key misses."""
        self._equiv = equiv or {}
        if isinstance(sources, pd.DataFrame):
            sources = [sources]
        self._maps: list[dict[tuple[str, str], dict]] = []
        self._substances: list[str] = []
        self._commodities: list[str] = []
        self._prohibited_subs: set[str] = set()
        seen_s, seen_c = set(), set()
        for df in sources:
            m: dict[tuple[str, str], dict] = {}
            for row in df.to_dict("records"):
                nsub, ncom = normalize_name(row["substance"]), normalize_commodity(row["commodity"])
                if bool(row.get("is_prohibited")):
                    self._prohibited_subs.add(nsub)
                key = (nsub, ncom)
                prev = m.get(key)
                if prev is None:
                    m[key] = row
                else:   # same pair twice in ONE source -> keep the stricter numeric MRL (I2)
                    pm, nm = _num(prev.get("mrl_mgkg")), _num(row.get("mrl_mgkg"))
                    if pm is not None and nm is not None and nm < pm:
                        m[key] = row
                if row["substance"] not in seen_s:
                    seen_s.add(row["substance"]); self._substances.append(row["substance"])
                if row["commodity"] not in seen_c:
                    seen_c.add(row["commodity"]); self._commodities.append(row["commodity"])
            self._maps.append(m)

    @classmethod
    def from_parquet(cls, paths=OUT_PARQUET, equiv=None) -> "ReferenceIndex":
        """Accept one path or a list of paths in priority order."""
        if isinstance(paths, (str, Path)):
            paths = [paths]
        return cls([pd.read_parquet(p) for p in paths], equiv=equiv)

    def _hit(self, m, nsub, ncom):
        if (nsub, ncom) in m:
            return m[(nsub, ncom)]
        for alt in self._equiv.get(ncom, ()):     # GSO<->EU crosswalk equivalence
            if (nsub, alt) in m:
                return m[(nsub, alt)]
        return None

    def lookup(self, substance: str, commodity: str) -> dict | None:
        nsub, ncom = normalize_name(substance), normalize_commodity(commodity)
        for m in self._maps:                      # priority order; crosswalk tried within each
            r = self._hit(m, nsub, ncom)
            if r is not None:
                return r
        return None

    def lookup_primary(self, substance: str, commodity: str) -> dict | None:
        """Look up ONLY in the highest-priority source (GSO). Used so GSO's own
        group-inheritance is exhausted before any EU fallback."""
        if not self._maps:
            return None
        return self._hit(self._maps[0], normalize_name(substance), normalize_commodity(commodity))

    def substances(self) -> list[str]:
        return self._substances

    def commodities(self) -> list[str]:
        return self._commodities

    def is_prohibited_substance(self, substance: str) -> bool:
        return normalize_name(substance) in self._prohibited_subs


def _verdict(verdict, rule, mrl_value=None, remark="", reason="", needs_review=False,
             mrl_source=None, mrl_version=None):
    return {
        "verdict": verdict,
        "rule": rule,
        "mrl_value": mrl_value,
        "mrl_source": mrl_source,
        "mrl_version": mrl_version,
        "remark": remark,
        "needs_review": needs_review,
        "reason": reason,
    }


def _num(v):
    """Reference mrl_mgkg is object/None/float; NaN from a parquet round-trip is None."""
    if v is None:
        return None
    if isinstance(v, float) and pd.isna(v):
        return None
    return float(v)


def check_result(conc_ppm: float | None, is_nd: bool,
                 subj: dict, comm: dict, ref: ReferenceIndex,
                 default_mrl: float = 0.01) -> dict:
    if not subj.get("matched") or not comm.get("matched"):
        missing = "pesticide" if not subj.get("matched") else "commodity"
        return _verdict("needs_review", "unmatched",
                        reason=f"{missing} not matched to GSO — needs human mapping",
                        needs_review=True)

    substance, commodity = subj["matched"], comm["matched"]
    row = ref.lookup(substance, commodity)

    if is_nd:
        return _verdict("conforming", "nd", reason="not detected")

    if conc_ppm is None:                     # non-ND but blank/unparseable number (M4)
        return _verdict("needs_review", "missing-concentration",
                        reason="concentration missing or unparseable — cannot judge",
                        needs_review=True)

    if row is not None and bool(row.get("is_prohibited")):
        return _verdict("non_conforming", "prohibited",
                        mrl_source=row.get("source"), mrl_version=row.get("version"),
                        reason="prohibited substance detected (presence forbidden)")

    if row is not None:
        mrl = _num(row.get("mrl_mgkg"))
        remark = (row.get("remark") or "")
        src, ver = row.get("source"), row.get("version")
        if mrl is None:                      # row exists but no usable numeric limit
            return _verdict("needs_review", "unparseable-mrl", remark=remark,
                            reason="reference row has no usable numeric MRL", needs_review=True)
        verdict = "non_conforming" if conc_ppm > mrl else "conforming"
        note = " (limit at the detection level)" if row.get("is_lod") else ""
        return _verdict(verdict, "mrl", mrl_value=mrl, remark=remark,
                        mrl_source=src, mrl_version=ver,
                        reason=f"{conc_ppm} vs MRL {mrl} mg/kg{note}")

    # No GSO row for this (substance, commodity). A substance on the prohibited list
    # must never silently pass via the 0.01 default -> escalate to human (C1).
    if ref.is_prohibited_substance(substance):
        return _verdict("needs_review", "prohibited-no-mrl",
                        reason="prohibited-list substance with no MRL for this commodity "
                               "— needs human decision", needs_review=True)

    verdict = "non_conforming" if conc_ppm > default_mrl else "conforming"
    return _verdict(verdict, "default-0.01", mrl_value=default_mrl,
                    mrl_source="default", mrl_version=None,
                    reason=f"no listed MRL for this pair; default {default_mrl} mg/kg applied")


_ND_RE = re.compile(r"^(n\.?d\.?|not\s*detected|<\s*lo[qd])$", re.I)
_ND_AR = {"غير موجود", "غير موجودة", "غيرموجودة"}


def _parse_conc(raw) -> tuple[float | None, bool]:
    """Concentration parse that recognises not-detected more liberally than the
    shared helper: case-insensitive ND / N.D. and <LOQ/<LOD, plus Arabic tokens."""
    s = ("" if raw is None else str(raw)).strip()
    if s in _ND_AR or _ND_RE.match(s.replace(" ", "")):
        return 0.0, True
    return parse_nd_to_float(raw)


# --------------------------------------------------------------------------- #
# Batch runner + approve/audit + CLI
# --------------------------------------------------------------------------- #

def _resolve_columns(cols: list[str]) -> tuple[dict[str, str], list[str]]:
    """Map logical field -> actual header. Returns (mapping, missing_labels)."""
    lower = {str(c).strip().lower(): c for c in cols}
    mapping: dict[str, str] = {}
    for field, aliases in COLUMN_ALIASES.items():
        for a in aliases:
            if a.strip().lower() in lower:
                mapping[field] = lower[a.strip().lower()]
                break
    missing = [lbl for f, lbl in _REQUIRED_LABELS.items() if f not in mapping]
    if "sample_name" not in mapping and "sample_category" not in mapping:
        missing.append("Sample Name or Sample Category")
    return mapping, missing


def run_batch(xlsx_path: str) -> dict:
    path = Path(xlsx_path)
    if path.suffix.lower() != ".xlsx":
        return {"error": f"not an .xlsx file: {path.name}"}
    try:
        df = pd.read_excel(path, dtype=str, engine="openpyxl")
    except Exception as e:  # unreadable / corrupt workbook
        return {"error": f"could not read workbook: {e}"}

    mapping, missing = _resolve_columns(list(df.columns))
    if missing:
        return {"error": "missing required column(s): " + ", ".join(missing)}

    # Forward-fill sample identity across continuation rows (blank id/name/category).
    for field in ("sample_id", "sample_name", "sample_category"):
        if field in mapping:
            col = mapping[field]
            df[col] = df[col].replace(r"^\s*$", pd.NA, regex=True).ffill()

    ref = _reference()
    subs, comms = ref.substances(), ref.commodities()
    aliases, cmap = load_aliases(), load_commodity_map()

    def g(rec, field):
        return rec[mapping[field]] if field in mapping else None

    rows, summary = [], {"conforming": 0, "non_conforming": 0, "needs_review": 0}
    for i, rec in enumerate(df.to_dict("records")):
        conc, is_nd = _parse_conc(g(rec, "concentration_ppm"))
        subj = match_substance(g(rec, "pesticide_name") or "", subs, aliases)
        comm = match_commodity(g(rec, "sample_category") or "", g(rec, "sample_name") or "", comms, cmap)
        # Group inheritance: GSO MRLs are commodity-GROUP based. If the matched
        # commodity is a narrow one with no row for this substance but maps to a
        # broader group that does, judge against the group (specific still wins when
        # it has its own row). Only switches when the group actually has a limit.
        if subj.get("matched") and comm.get("matched") and ref.lookup_primary(subj["matched"], comm["matched"]) is None:
            grp = cmap.get(normalize_commodity(comm["matched"]))
            if grp and grp != comm["matched"] and ref.lookup_primary(subj["matched"], grp) is not None:
                comm = {**comm, "matched": grp}
        v = check_result(conc, is_nd, subj, comm, ref)
        rows.append({
            "row_index": i,
            "sample_id": g(rec, "sample_id"),
            "sample_name": g(rec, "sample_name"),
            "sample_category": g(rec, "sample_category"),
            "pesticide": g(rec, "pesticide_name"),
            "matched_substance": subj["matched"],
            "substance_score": subj["score"],
            "substance_suggestions": subj["suggestions"],
            "commodity_matched": comm["matched"],
            "commodity_suggestions": comm["suggestions"],
            "concentration_ppm": conc,
            "is_nd": is_nd,
            "analyzer": g(rec, "analyzer"),
            "lims_limit_ppm": g(rec, "limit_ppm"),
            **v,
        })
        summary[v["verdict"]] += 1

    return {"rows": rows, "summary": summary}   # stateless: nothing written to disk


_MAP_HEADERS = {"commodity": ["keyword", "gso_commodity"], "alias": ["uploaded", "gso_substance"]}


def _append_mapping(path: Path, key: str, value: str, header: list[str]) -> None:
    import csv
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(header)
        w.writerow([key, value])


def learn(mappings: list[dict],
          cmap_path: Path = REF_DIR / "gso_commodity_map.csv",
          alias_path: Path = REF_DIR / "pesticide_aliases.csv") -> dict:
    """Persist confirmed matches so future predictions improve. The ONLY state that
    survives a request. Each mapping: {type: 'commodity'|'alias', key, value}."""
    learned = 0
    for m in mappings or []:
        t, key, value = m.get("type"), (m.get("key") or "").strip(), (m.get("value") or "").strip()
        if not key or not value or t not in _MAP_HEADERS:
            continue
        path = cmap_path if t == "commodity" else alias_path
        _append_mapping(path, key, value, _MAP_HEADERS[t])
        learned += 1
    return {"ok": True, "learned": learned}


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] == "check":
        res = run_batch(argv[2])
    elif len(argv) >= 3 and argv[1] == "learn":
        res = learn(json.loads(Path(argv[2]).read_text(encoding="utf-8")).get("mappings", []))
    else:
        print(json.dumps({"error": "usage: check.py check <xlsx> | learn <payload.json>"}))
        return 2
    print(json.dumps(res, ensure_ascii=False))
    return 1 if "error" in res else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
