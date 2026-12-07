from pathlib import Path
import sys
import pandas as pd

REPO = Path(__file__).resolve().parents[3]            # .../Data-Analysis-Muhannad (folder lives under data/)
RECOV = REPO / "data" / "Lims-data-retrived"
RAW = RECOV / "_raw_parquet"
CLEANED = RECOV / "cleaned_recovery"
VALID = RECOV / "_validation"
EXTRACT = RECOV / "_extract"           # staging for years pulled for the live dashboards
WORKBOOK = RECOV / "LIMS_Recovery_Master.xlsx"

DELIVER_YEARS = [2018, 2019, 2020, 2021, 2023]
VALIDATE_YEARS = [2024, 2025]
# Years extracted/cleaned to feed straight into the LIVE dashboards (partial
# year-to-date allowed). Kept separate from DELIVER/VALIDATE so the Phase-1
# deliverables and reconciliation set are untouched. Output lands in _extract/.
EXTRACT_YEARS = [2026]

def add_repo_scripts():
    for p in (REPO / "departments" / "microbiology" / "scripts", REPO / "departments" / "chemistry" / "scripts"):
        s = str(p)
        if s not in sys.path:
            sys.path.insert(0, s)

def raw(sheet: str) -> pd.DataFrame:
    return pd.read_parquet(RAW / f"{sheet}.parquet")
