"""Ingest an EU Pesticides-Database MRL export into the shared reference schema.

The EU database is an online, rate-limited app whose own UI exports to .xlsx — so,
exactly like GSO (PDF -> CSV), EU data enters as a dated snapshot file rather than a
live query (a verdict must stay reproducible against a fixed version). Drop the EU
export in and run:

    microbiology/.venv/bin/python chemistry/pesticide_check/scripts/build_eu_mrl.py <export.xlsx|csv> [version]

-> writes reference_db/eu_mrl.parquet with source="EU (Reg. 396/2005)". The checker
picks it up automatically as the fallback below GSO 382:2021.
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_mrl_db import parse_mrl  # noqa: E402

SOURCE = "EU (Reg. 396/2005)"
OUT_PARQUET = Path(__file__).resolve().parents[1] / "reference_db" / "eu_mrl.parquet"

# EU exports vary slightly; match headers by alias (case-insensitive, trimmed).
COLUMN_ALIASES = {
    "substance": ["pesticide", "substance", "pesticide/substance", "active substance", "pesticide residue"],
    "commodity": ["product", "commodity", "product/commodity", "food", "product group"],
    "mrl": ["mrl (mg/kg)", "mrl mg/kg", "mrl", "value", "mrl value"],
}


def _resolve(cols: list[str]) -> dict[str, str]:
    lower = {str(c).strip().lower(): c for c in cols}
    out: dict[str, str] = {}
    for field, aliases in COLUMN_ALIASES.items():
        for a in aliases:
            if a in lower:
                out[field] = lower[a]
                break
    missing = [f for f in ("substance", "commodity", "mrl") if f not in out]
    if missing:
        raise ValueError(f"EU export missing column(s) for: {', '.join(missing)} (have: {list(cols)})")
    return out


def build_dataframe(path: str | Path, source: str = SOURCE, version: str = "import") -> pd.DataFrame:
    path = Path(path)
    src = (pd.read_excel(path, dtype=str) if path.suffix.lower() in (".xlsx", ".xls")
           else pd.read_csv(path, dtype=str, keep_default_na=False))
    col = _resolve(list(src.columns))
    recs, mrl_vals = [], []
    for r in src.to_dict("records"):
        mrl, prohibited, unparseable = parse_mrl(r.get(col["mrl"]))
        mrl_vals.append(mrl)
        recs.append({
            "category": "EU MRL",
            "substance": (r.get(col["substance"]) or "").strip(),
            "commodity": (r.get(col["commodity"]) or "").strip(),
            "mrl_raw": r.get(col["mrl"]),
            "is_lod": False,
            "is_prohibited": prohibited,
            "is_unparseable": unparseable,
            "remark": "",
            "source": source,
            "version": version,
        })
    df = pd.DataFrame.from_records(recs)
    df.insert(3, "mrl_mgkg", pd.Series(mrl_vals, dtype=object))
    return df


def _is_datalake_ndjson(path: Path) -> bool:
    """SANTE open-data bulk download: one JSON object per line with EU field names."""
    if Path(path).suffix.lower() in (".xlsx", ".xls"):
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if ln:
                    return "pesticide_residue_name" in json.loads(ln)
    except Exception:
        return False
    return False


def _datalake_kind(path: Path) -> str | None:
    """Return 'ndjson', 'csv' (SANTE datalake), or None (treat as a generic export)."""
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xls"):
        return None
    if _is_datalake_ndjson(path):
        return "ndjson"
    try:
        with open(path, encoding="utf-8") as fh:
            header = fh.readline()
        if "pesticide_residue_name" in header and "product_name" in header:
            return "csv"
    except Exception:
        pass
    return None


def _build_from_datalake(records, source: str, version: str, applicable_only: bool) -> pd.DataFrame:
    """Shared mapping for SANTE datalake records (NDJSON lines or CSV rows). Keeps only
    currently-applicable MRLs by default (the dataset carries historical versions too)."""
    recs, mrl_vals = [], []
    for r in records:
        if applicable_only and str(r.get("applicability_text", "")).strip().lower() != "applicable":
            continue
        sub = (r.get("pesticide_residue_name") or "").strip()
        com = (r.get("product_name") or "").strip()
        if not sub or not com:
            continue
        raw = r.get("mrl_value_only")
        mrl, prohibited, unparseable = parse_mrl("" if raw is None else str(raw))
        is_lod = str(r.get("mrl_lod", "")).strip() == "*" or str(r.get("mrl_value", "")).strip().endswith("*")
        mrl_vals.append(mrl)
        recs.append({
            "category": "EU MRL",
            "substance": sub,
            "commodity": com,
            "mrl_raw": r.get("mrl_value"),
            "is_lod": is_lod,
            "is_prohibited": prohibited,
            "is_unparseable": unparseable,
            "remark": (r.get("pesticide_residue_footnote") or "").strip(),
            "source": source,
            "version": version,
        })
    df = pd.DataFrame.from_records(recs)
    df.insert(3, "mrl_mgkg", pd.Series(mrl_vals, dtype=object))
    return df


def _ndjson_records(path):
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                yield json.loads(ln)
            except Exception:
                continue


def build_dataframe_ndjson(path: str | Path, source: str = SOURCE, version: str = "import",
                           applicable_only: bool = True) -> pd.DataFrame:
    return _build_from_datalake(_ndjson_records(path), source, version, applicable_only)


def build_dataframe_datalake_csv(path: str | Path, source: str = SOURCE, version: str = "import",
                                 applicable_only: bool = True) -> pd.DataFrame:
    src = pd.read_csv(path, dtype=str, keep_default_na=False)
    return _build_from_datalake(src.to_dict("records"), source, version, applicable_only)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: build_eu_mrl.py <export.xlsx|csv|ndjson> [version]")
        return 2
    version = argv[2] if len(argv) > 2 else "import"
    path = Path(argv[1])
    kind = _datalake_kind(path)
    if kind == "ndjson":
        df = build_dataframe_ndjson(path, version=version)
    elif kind == "csv":
        df = build_dataframe_datalake_csv(path, version=version)
    else:
        df = build_dataframe(path, version=version)
    OUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT_PARQUET, index=False)
    print(f"wrote {OUT_PARQUET}  ({len(df)} EU rows, version={version}, "
          f"{int(df.mrl_mgkg.notna().sum())} numeric MRLs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
