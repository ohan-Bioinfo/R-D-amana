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
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))  # chemistry/scripts/_common
from build_mrl_db import SOURCE, VERSION, OUT_PARQUET  # noqa: E402
from match import (match_substance, match_commodity, load_aliases,  # noqa: E402
                   load_commodity_map, normalize_name, normalize_commodity, REF_DIR)
from _common import parse_nd_to_float  # noqa: E402

BATCHES = Path(__file__).resolve().parents[1] / "batches"
_BID_RE = re.compile(r"^\d{8}T\d{6}-[0-9a-f]{4}$")   # matches _batch_id() output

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


def _reference() -> "ReferenceIndex":
    global _REF_CACHE
    if _REF_CACHE is None:
        _REF_CACHE = ReferenceIndex.from_parquet()
    return _REF_CACHE


class ReferenceIndex:
    """(substance, commodity) -> reference row, built from the Task 1 parquet."""

    def __init__(self, df: pd.DataFrame):
        # Keyed by NORMALIZED (substance, commodity): the GSO data spells the same
        # pesticide several ways across tables (e.g. "2.4-D" vs "2,4-D (sum of…)"),
        # and the uploaded name is matched to any of them — normalizing both sides
        # is what makes the lookup land on the right row. First spelling wins.
        self._by_key: dict[tuple[str, str], dict] = {}
        self._substances: list[str] = list(dict.fromkeys(df["substance"].tolist()))
        self._commodities: list[str] = list(dict.fromkeys(df["commodity"].tolist()))
        self._prohibited_subs: set[str] = set()
        for row in df.to_dict("records"):
            nsub, ncom = normalize_name(row["substance"]), normalize_commodity(row["commodity"])
            if bool(row.get("is_prohibited")):
                self._prohibited_subs.add(nsub)
            key = (nsub, ncom)
            prev = self._by_key.get(key)
            if prev is None:
                self._by_key[key] = row
            else:
                # Same pair listed twice with different limits -> keep the STRICTER
                # (smaller) numeric MRL; never arbitrarily drop the safer one (I2).
                pm, nm = _num(prev.get("mrl_mgkg")), _num(row.get("mrl_mgkg"))
                if pm is not None and nm is not None and nm < pm:
                    self._by_key[key] = row

    @classmethod
    def from_parquet(cls, path: Path = OUT_PARQUET) -> "ReferenceIndex":
        return cls(pd.read_parquet(path))

    def lookup(self, substance: str, commodity: str) -> dict | None:
        return self._by_key.get((normalize_name(substance), normalize_commodity(commodity)))

    def substances(self) -> list[str]:
        return self._substances

    def commodities(self) -> list[str]:
        return self._commodities

    def is_prohibited_substance(self, substance: str) -> bool:
        return normalize_name(substance) in self._prohibited_subs


def _verdict(verdict, rule, mrl_value=None, remark="", reason="", needs_review=False):
    return {
        "verdict": verdict,
        "rule": rule,
        "mrl_value": mrl_value,
        "mrl_source": None if needs_review else SOURCE,
        "mrl_version": None if needs_review else VERSION,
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
                        reason="prohibited substance detected (presence forbidden)")

    if row is not None:
        mrl = _num(row.get("mrl_mgkg"))
        remark = (row.get("remark") or "")
        if mrl is None:                      # row exists but no usable numeric limit
            return _verdict("needs_review", "unparseable-mrl", remark=remark,
                            reason="GSO row has no usable numeric MRL", needs_review=True)
        verdict = "non_conforming" if conc_ppm > mrl else "conforming"
        note = " (limit at the detection level)" if row.get("is_lod") else ""
        return _verdict(verdict, "mrl", mrl_value=mrl, remark=remark,
                        reason=f"{conc_ppm} vs MRL {mrl} mg/kg{note}")

    # No GSO row for this (substance, commodity). A substance on the prohibited list
    # must never silently pass via the 0.01 default -> escalate to human (C1).
    if ref.is_prohibited_substance(substance):
        return _verdict("needs_review", "prohibited-no-mrl",
                        reason="prohibited-list substance with no MRL for this commodity "
                               "— needs human decision", needs_review=True)

    verdict = "non_conforming" if conc_ppm > default_mrl else "conforming"
    return _verdict(verdict, "default-0.01", mrl_value=default_mrl,
                    reason=f"no GSO MRL for this pair; default {default_mrl} mg/kg applied")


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


def _batch_id() -> str:
    return time.strftime("%Y%m%dT%H%M%S") + "-" + os.urandom(2).hex()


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

    bid = _batch_id()
    bdir = BATCHES / bid
    bdir.mkdir(parents=True, exist_ok=True)
    try:
        import shutil
        shutil.copy(path, bdir / "input.xlsx")
    except Exception:
        pass
    result = {"batch_id": bid, "rows": rows, "summary": summary}
    (bdir / "verdicts.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def _append_mapping(path: Path, key: str, value: str) -> None:
    import csv
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["keyword", "gso_commodity"])
        w.writerow([key, value])


def approve_batch(payload: dict,
                  cmap_path: Path = REF_DIR / "gso_commodity_map.csv",
                  alias_path: Path = REF_DIR / "pesticide_aliases.csv") -> dict:
    bid = payload.get("batch_id", "")
    if not _BID_RE.match(bid):               # reject path traversal / malformed ids (I3)
        return {"error": f"invalid batch id: {bid!r}"}
    bdir = (BATCHES / bid).resolve()
    if BATCHES.resolve() not in bdir.parents:  # defence in depth: stay inside batches/
        return {"error": "batch id escapes batches directory"}
    vfile = bdir / "verdicts.json"
    if not vfile.exists():
        return {"error": f"unknown batch: {bid}"}
    data = json.loads(vfile.read_text(encoding="utf-8"))
    rows = data["rows"]

    for ov in payload.get("overrides", []):        # validate every override (I4/I5)
        idx = ov.get("row_index")
        if not isinstance(idx, int) or not (0 <= idx < len(rows)):
            return {"error": f"override row_index out of range: {idx}"}
        if ov.get("verdict") not in ("conforming", "non_conforming", "needs_review"):
            return {"error": f"invalid override verdict: {ov.get('verdict')!r}"}
        reason = (ov.get("reason") or "").strip()
        if not reason:
            return {"error": "override reason is required"}
        rows[idx]["verdict"] = ov["verdict"]
        rows[idx]["override_reason"] = reason
        rows[idx]["overridden"] = True

    for m in payload.get("new_mappings", []):
        if m.get("type") == "commodity":
            _append_mapping(cmap_path, m["key"], m["value"])
        elif m.get("type") == "alias":
            _append_mapping(alias_path, m["key"], m["value"])

    export_cols = ["sample_id", "sample_name", "pesticide", "matched_substance",
                   "commodity_matched", "concentration_ppm", "mrl_value", "rule",
                   "verdict", "reason"]
    pd.DataFrame([{c: r.get(c) for c in export_cols} for r in rows]).to_excel(
        bdir / "approved.xlsx", index=False)

    audit = {
        "batch_id": bid,
        "reviewer": payload.get("reviewer", ""),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "summary": data.get("summary"),
        "overrides": payload.get("overrides", []),
        "new_mappings": payload.get("new_mappings", []),
    }
    (bdir / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "approved_xlsx": str(bdir / "approved.xlsx"), "audit": audit}


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[1] == "check":
        res = run_batch(argv[2])
    elif len(argv) >= 3 and argv[1] == "approve":
        res = approve_batch(json.loads(Path(argv[2]).read_text(encoding="utf-8")))
    else:
        print(json.dumps({"error": "usage: check.py check <xlsx> | approve <payload.json>"}))
        return 2
    print(json.dumps(res, ensure_ascii=False))
    return 1 if "error" in res else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
