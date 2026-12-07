"""Recover chem location/sector from the LIMS recovery master's `Client` field.

The recovery-dump chem years (e.g. 2026) were cleaned with empty location —
facility/district/municipality were dropped. But the master `Samples` table
carries a `Client` per SampleID, and for 2026 that Client is the بلدية /
قطاع (or «عينة خاصة» for private samples) — exactly what sectors.py maps. This
tool joins each cleaned chem parquet to the master by sample_id and fills
municipality + sector + sector_flag, mirroring clean_chemistry's own sector
logic. Samples absent from the master (e.g. the aflatoxin monthly export) are
left untouched — never guessed.

Run: microbiology/.venv/bin/python chemistry/scripts/enrich_chem_location.py [year]
"""
from __future__ import annotations

import glob
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sectors  # noqa: E402
from _common import normalise_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent          # chemistry/
CLEAN_DIR = ROOT / "cleaned"
MASTER = ROOT.parent.parent / "data" / "Lims-data-retrived" / "_raw_parquet" / "Samples.parquet"


def load_client_map(master: Path = MASTER) -> dict[str, str]:
    """{normalised-lowercase SampleID -> Client} from the recovery master."""
    m = pd.read_parquet(master, columns=["SampleID", "Client"])
    m["sid"] = m["SampleID"].astype("string").str.strip().str.lower()
    m = m.dropna(subset=["sid"]).drop_duplicates("sid", keep="last")
    return dict(zip(m["sid"], m["Client"]))


def _resolve(client) -> tuple[str | None, str | None, str | None]:
    """Mirror clean_chemistry's municipality/sector/flag derivation for a Client."""
    sec_name, sec_flag = sectors.sector_for(client)
    municipality = normalise_text(client)
    flag = sec_flag
    if sec_flag == "private":
        municipality = "عينة خاصة"
    elif sec_flag in ("unmapped", "no_municipality"):
        municipality = None
        flag = "no_municipality"
    return municipality, sec_name, flag


def enrich_file(path: Path, client_map: dict[str, str]) -> dict:
    """Fill municipality/sector/sector_flag from the master Client for every row
    whose sample_id is in the master. Returns {matched, mapped_to_sector, n}."""
    path = Path(path)
    df = pd.read_parquet(path)
    sids = df["sample_id"].astype("string").str.strip().str.lower()
    muni, sect, flag = list(df["municipality"]), list(df["sector"]), list(df["sector_flag"])
    matched = mapped = 0
    for i, sid in enumerate(sids):
        if pd.isna(sid):
            continue
        client = client_map.get(sid)
        if client is None:
            continue
        matched += 1
        m, s, f = _resolve(client)
        if s is not None:
            mapped += 1
        muni[i], sect[i], flag[i] = m, s, f
    df["municipality"] = pd.array(muni, dtype="string")
    df["sector"] = pd.array(sect, dtype="string")
    df["sector_flag"] = pd.array(flag, dtype="string")
    df.to_parquet(path, index=False)
    return {"matched": matched, "mapped_to_sector": mapped, "n": len(df)}


def main(year: int = 2026) -> int:
    client_map = load_client_map()
    print(f"loaded {len(client_map)} SampleID→Client entries from master")
    total_matched = 0
    for f in sorted(glob.glob(str(CLEAN_DIR / f"chem_*_{year}.parquet"))):
        st = enrich_file(Path(f), client_map)
        total_matched += st["matched"]
        print(f"  {Path(f).name:40} matched {st['matched']:>4}/{st['n']:<4} "
              f"→ sector on {st['mapped_to_sector']}")
    print(f"total matched {total_matched}")
    return 0


if __name__ == "__main__":
    yr = int(sys.argv[1]) if len(sys.argv) > 1 else 2026
    raise SystemExit(main(yr))
