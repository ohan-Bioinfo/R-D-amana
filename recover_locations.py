"""Recall sample locations from the SENAITE recovery master for a given year.

The 2026 lab exports (daily RE reports, SENAITE Sample CSVs, aflatoxins CSV)
carry no facility/municipality, so nothing plots on the sector map. But the
recovery master (data/Lims-data-retrived/_raw_parquet/Samples.parquet) holds a
Client per sample under several id columns — and many 2026 barcodes match it.
For every match we pull Client → municipality + sector (sectors.sector_for),
mirroring enrich_chem_location. Rows with no master match are left untouched.

Run: departments/microbiology/.venv/bin/python recover_locations.py [year]
"""
from __future__ import annotations

import glob
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "departments" / "chemistry" / "scripts"))
import sectors  # noqa: E402

MASTER = ROOT / "data" / "Lims-data-retrived" / "_raw_parquet" / "Samples.parquet"
ID_COLS = ["SampleID", "ClientSampleID", "ClientReference", "ClientOrderNumber"]


def _norm(v) -> str:
    if v is None:
        return ""
    s = str(v).strip().lower()
    if s in ("", "nan", "<na>", "none"):
        return ""
    return re.sub(r"-r0?1$", "", s)


def client_map() -> dict[str, str]:
    """{normalised id (any id column) -> Client} from the master."""
    m = pd.read_parquet(MASTER, columns=ID_COLS + ["Client"])
    out: dict[str, str] = {}
    for c in ID_COLS:
        for v, cl in zip(m[c], m["Client"]):
            k = _norm(v)
            if k and k not in out:
                out[k] = cl
    return out


def _resolve(client):
    """Client → (municipality, sector, flag), mirroring clean_chemistry/enrich."""
    sec, flag = sectors.sector_for(client)
    muni = str(client).strip() if client else None
    if flag == "private":
        muni = "عينة خاصة"
    elif flag in ("unmapped", "no_municipality"):
        muni, flag = None, "no_municipality"
    return muni, sec, flag


def enrich(path: Path, cmap: dict) -> tuple[int, int]:
    """Fill municipality/sector(/sector_flag) for rows whose barcode or sample_id
    matches the master. Returns (matched, got_sector)."""
    df = pd.read_parquet(path)
    n = len(df)
    bc = list(df["barcode"]) if "barcode" in df.columns else [None] * n
    sid = list(df["sample_id_raw"]) if "sample_id_raw" in df.columns else \
        (list(df["sample_id"]) if "sample_id" in df.columns else [None] * n)
    muni = list(df["municipality"]) if "municipality" in df.columns else [None] * n
    sect = list(df["sector"]) if "sector" in df.columns else [None] * n
    has_flag = "sector_flag" in df.columns
    flag = list(df["sector_flag"]) if has_flag else [None] * n
    matched = got = 0
    for i in range(n):
        cl = cmap.get(_norm(bc[i])) or cmap.get(_norm(sid[i]))
        if cl is None:
            continue
        matched += 1
        m, se, fl = _resolve(cl)
        muni[i], sect[i] = m, se
        if has_flag:
            flag[i] = fl
        if se is not None:
            got += 1
    df["municipality"] = pd.array(muni, dtype="string")
    df["sector"] = pd.array(sect, dtype="string")
    if has_flag:
        df["sector_flag"] = pd.array(flag, dtype="string")
    df.to_parquet(path, index=False)
    return matched, got


def main(year: int = 2026) -> int:
    cmap = client_map()
    print(f"master: {len(cmap)} id→Client entries")
    targets = [ROOT / "departments" / "microbiology" / "cleaned" / f"data{year}.parquet"]
    targets += [Path(p) for p in sorted(glob.glob(
        str(ROOT / "departments" / "chemistry" / "cleaned" / f"chem_*_{year}.parquet")))]
    for p in targets:
        if not p.exists():
            continue
        matched, got = enrich(p, cmap)
        print(f"  {p.name:34} matched {matched:4} → located {got}")
    return 0


if __name__ == "__main__":
    yr = int(sys.argv[1]) if len(sys.argv) > 1 else 2026
    raise SystemExit(main(yr))
