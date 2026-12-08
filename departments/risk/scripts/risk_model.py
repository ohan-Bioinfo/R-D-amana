"""Integrated risk-assessment aggregation + model.

Reads the existing cleaned parquets (microbiology + chemistry), reduces them
to UNIQUE PHYSICAL SAMPLES (chemistry is deduplicated across assay sections),
maps the five Arabic branch sectors to English, and returns a single JSON
payload for the dashboard. No HTML here — see build_risk_dashboard.py.

Run tests: departments/microbiology/.venv/bin/python departments/risk/scripts/tests/test_risk_model.py
"""
from __future__ import annotations

import glob
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]  # scripts->risk->departments->repo root

# The five municipal branch sectors, Arabic -> English. Anything else
# (null, future "Special"/unmapped) is UNASSIGNED, never a sixth sector.
SECTOR_EN: dict[str, str] = {
    "فرع أمانة في المنطقة الوسطى": "Central",
    "فرع أمانة في الشرق": "East",
    "فرع أمانة في الشمال": "North",
    "فرع أمانة في الغرب": "West",
    "فرع أمانة في الجنوب": "South",
}


def nc_pct(nc: int, known: int) -> float:
    """Non-compliance rate over verdict-known samples; 0.0 if none known."""
    return round(100 * nc / known, 1) if known else 0.0


def priority(nc_p: float, cov: float, max_nc: float, max_cov: float) -> float:
    """Next-cycle priority = 0.5*risk + 0.5*gap, each normalised. 0.0 if no spread."""
    if not max_nc or not max_cov:
        return 0.0
    risk = nc_p / max_nc
    gap = 1 - (cov / max_cov)
    return 0.5 * risk + 0.5 * gap


def _with_priority(sectors: list[dict]) -> list[dict]:
    """Return sectors with a `priority` field added (computed across the set)."""
    max_nc = max((s["nc_pct"] for s in sectors), default=0.0)
    max_cov = max((s["cov"] for s in sectors), default=0.0)
    out = []
    for s in sectors:
        out.append({**s, "priority": round(priority(s["nc_pct"], s["cov"], max_nc, max_cov), 4)})
    return out


def blind_spots(sectors: list[dict], thresh: float = 0.2) -> list:
    """English names of sectors whose micro share is below `thresh` (micro-deficient)."""
    return [s["en"] for s in sectors if s["total"] and s["micro"] / s["total"] < thresh]


def allocate(sectors: list[dict], target: int) -> dict:
    """Distribute `target` samples across sectors proportional to priority."""
    total = sum(s["priority"] for s in sectors)
    if not total:
        return {}
    return {s["en"]: round(target * s["priority"] / total) for s in sectors}


def _first_nonnull(series):
    nn = series.dropna()
    return nn.iloc[0] if len(nn) else None


def collapse_chem(df: pd.DataFrame) -> pd.DataFrame:
    """Reduce chemistry section-rows to one row per unique sample.

    non-compliant if ANY section failed; known if ANY section has a verdict.
    Preserves `year` (min) when present.
    """
    agg = {
        "sector": ("sector", _first_nonnull),
        "nc": ("is_valid", lambda s: bool((s == False).any())),  # noqa: E712
        "known": ("is_valid", lambda s: bool(s.notna().any())),
    }
    if "year" in df.columns:
        agg["year"] = ("year", "min")
    return df.groupby("sample_id", dropna=False).agg(**agg).reset_index()


def _year_from_name(path: str) -> int | None:
    m = re.search(r"(\d{4})", Path(path).name)
    return int(m.group(1)) if m else None


def load_samples(root: Path = ROOT) -> pd.DataFrame:
    """Unified unique-sample frame: sample_id, dept, en, nc, known, year."""
    frames = []

    # microbiology: already one row per sample
    for p in glob.glob(str(root / "departments" / "microbiology" / "cleaned" / "data[0-9][0-9][0-9][0-9].parquet")):
        df = pd.read_parquet(p)
        yr = df["year"] if "year" in df.columns else _year_from_name(p)
        frames.append(pd.DataFrame({
            "sample_id": df.get("sample_id"),
            "dept": "micro",
            "en": df["sector"].map(SECTOR_EN) if "sector" in df.columns else None,
            "nc": df["is_valid"] == False,  # noqa: E712
            "known": df["is_valid"].notna(),
            "year": yr,
        }))

    # chemistry: many section files -> collapse to unique samples
    chem_parts = []
    for p in glob.glob(str(root / "departments" / "chemistry" / "cleaned" / "chem_*_[0-9][0-9][0-9][0-9].parquet")):
        df = pd.read_parquet(p)
        keep = df[["sample_id", "sector", "is_valid"]].copy()
        keep = keep[keep["sample_id"].notna()]  # a unique sample needs a key
        keep["year"] = _year_from_name(p)
        chem_parts.append(keep)
    if chem_parts:
        chem = collapse_chem(pd.concat(chem_parts, ignore_index=True))
        frames.append(pd.DataFrame({
            "sample_id": chem["sample_id"],
            "dept": "chem",
            "en": chem["sector"].map(SECTOR_EN),
            "nc": chem["nc"],
            "known": chem["known"],
            "year": chem["year"],
        }))

    return pd.concat(frames, ignore_index=True)


def _bucket(df: pd.DataFrame) -> dict:
    known = int(df["known"].sum())
    nc = int(df["nc"].sum())
    return {
        "total": int(len(df)),
        "micro": int((df["dept"] == "micro").sum()),
        "chem": int((df["dept"] == "chem").sum()),
        "nc": nc,
        "known": known,
        "nc_pct": nc_pct(nc, known),
    }


def build_payload(root: Path = ROOT) -> dict:
    df = load_samples(root)
    located = df[df["en"].notna()]
    unassigned = df[df["en"].isna()]

    sectors = []
    for en, d in located.groupby("en"):
        b = _bucket(d)
        ar = next((k for k, v in SECTOR_EN.items() if v == en), en)
        sectors.append({"ar": ar, "en": en, "cov": round(100 * len(d) / len(located), 1), **b})
    sectors = _with_priority(sectors)
    sectors.sort(key=lambda s: -s["total"])

    years = []
    for yr, d in df[df["year"].notna()].groupby("year"):
        years.append({"year": int(yr), **{k: v for k, v in _bucket(d).items() if k != "micro" or True}})
    years.sort(key=lambda y: y["year"])

    known = int(df["known"].sum())
    nc = int(df["nc"].sum())
    return {
        "total": int(len(df)),
        "micro": int((df["dept"] == "micro").sum()),
        "chem": int((df["dept"] == "chem").sum()),
        "located": int(len(located)),
        "unlocated": int(len(unassigned)),
        "nc_total": nc,
        "known": known,
        "nc_pct": nc_pct(nc, known),
        "sectors": sectors,
        "blind_spots": blind_spots(sectors),
        "unassigned": _bucket(unassigned),
        "years": years,
    }


if __name__ == "__main__":
    import json
    print(json.dumps(build_payload(), ensure_ascii=False, indent=1))
