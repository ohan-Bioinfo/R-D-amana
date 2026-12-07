"""Build retrieved-data/: unify recovered (2018-2023) + live (2024-2026) cleaned
parquets into one schema per lab per year, tagged by source, with a
recovered-vs-live conflict report for 2024/2025.
Spec: docs/superpowers/specs/2026-10-28-retrieved-data-design.md
Run: microbiology/.venv/bin/python retrieved-data/scripts/build_retrieved.py"""
from __future__ import annotations
import json
import re
from pathlib import Path
import pandas as pd

REPO = Path(__file__).resolve().parents[3]   # repo root (retrieved-data now under data/)
OUT = REPO / "data" / "retrieved-data"
RECOV = REPO / "data" / "Lims-data-retrived" / "cleaned_recovery"
VALID = REPO / "data" / "Lims-data-retrived" / "_validation"
MICRO_LIVE = REPO / "departments" / "microbiology" / "cleaned"
CHEM_LIVE = REPO / "departments" / "chemistry" / "cleaned"

MICRO_RECOV_YEARS = [2018, 2019, 2020, 2023]
MICRO_LIVE_YEARS = [2024, 2025, 2026]
CHEM_SECTIONS = ["food_chemistry", "pesticides", "aflatoxins", "heavy_metals",
                 "honey", "water_analysis",
                 # live-only sections (no recovered counterpart → no conflict),
                 # included so the unified set holds ALL live chem data too.
                 "jam", "hormones_antibiotics"]
RECOV_YEARS = [2018, 2019, 2020, 2021, 2023]
LIVE_YEARS = [2024, 2025, 2026]

_R01 = re.compile(r"-r0?1$")


def norm_key(v) -> str:
    if v is None:
        return ""
    try:
        if isinstance(v, float) and pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    s = str(v).strip().lower()
    if s in ("", "nan", "<na>", "nat"):
        return ""
    return _R01.sub("", s)


def micro_key(row: dict) -> str:
    return norm_key(row.get("barcode")) or norm_key(row.get("sample_id"))


def chem_src(section: str, year: int, live: bool) -> Path:
    base = CHEM_LIVE if live else RECOV / "chem"
    return base / f"chem_{section}_{year}.parquet"


def union_concat(frames: list[pd.DataFrame]) -> pd.DataFrame:
    cols: list[str] = []
    for f in frames:
        for c in f.columns:
            if c not in cols:
                cols.append(c)
    return pd.concat([f.reindex(columns=cols) for f in frames], ignore_index=True)


def categorize(recov, live) -> str:
    rv = None if recov is None or pd.isna(recov) else bool(recov)
    lv = None if live is None or pd.isna(live) else bool(live)
    if rv is None and lv is None:
        return "recovered_no_verdict"
    if rv is None:
        return "recovered_no_verdict"      # VR2: recovered has no verdict
    if lv is None:
        return "live_only"                 # live row exists but no verdict
    return "agree" if rv == lv else "value_conflict"


def _valid_map_micro(path: Path) -> dict:
    """{normalized micro key: is_valid} from a micro wide parquet."""
    if not path.exists():
        return {}
    df = pd.read_parquet(path)
    out = {}
    for t in df.itertuples(index=False):
        k = micro_key({"barcode": getattr(t, "barcode", None),
                       "sample_id": getattr(t, "sample_id", None)})
        if k:
            out[k] = getattr(t, "is_valid", None)
    return out


def _valid_map_chem(path: Path) -> dict:
    if not path.exists():
        return {}
    df = pd.read_parquet(path)
    out = {}
    for t in df.itertuples(index=False):
        k = norm_key(getattr(t, "sample_id", None))
        if k:
            out[k] = getattr(t, "is_valid", None)
    return out


def _conflicts(pairs, label_section):
    """pairs: list of (section, year, recov_path, live_path, mapper). Returns
    (rows_df, summary, value_conflict_keyset)."""
    rows, summary, keyset = [], {}, set()
    for section, year, recov_path, live_path, mapper in pairs:
        rmap = mapper(recov_path)
        lmap = mapper(live_path)
        for k in set(rmap) | set(lmap):
            in_r, in_l = k in rmap, k in lmap
            if in_r and in_l:
                cat = categorize(rmap[k], lmap[k])
            elif in_r:
                cat = "recovered_only"
            else:
                cat = "live_only"
            summary[(section, year, cat)] = summary.get((section, year, cat), 0) + 1
            if cat == "value_conflict":
                keyset.add((section, year, k))
            if cat in ("value_conflict", "recovered_no_verdict"):
                rows.append({"sample_key": k, "section": section, "year": year,
                             "field": "is_valid",
                             "recovered_value": rmap.get(k), "live_value": lmap.get(k),
                             "category": cat})
    cols = ["sample_key", "section", "year", "field", "recovered_value", "live_value", "category"]
    return pd.DataFrame(rows, columns=cols), summary, keyset


def conflicts_chem():
    pairs = [(s, y, VALID / f"chem_{s}_{y}.parquet",
              CHEM_LIVE / f"chem_{s}_{y}.parquet", _valid_map_chem)
             for s in CHEM_SECTIONS for y in (2024, 2025)]
    return _conflicts(pairs, label_section=True)


def conflicts_micro():
    pairs = [("micro", y, VALID / f"micro_wide_{y}.parquet",
              MICRO_LIVE / f"data{y}.parquet", _valid_map_micro)
             for y in (2024, 2025)]
    df, summary, keyset = _conflicts(pairs, label_section=False)
    # collapse summary/keyset to (year, cat) / (year, key) for the micro API
    summ2 = {}
    for (s, y, c), v in summary.items():
        summ2[(y, c)] = summ2.get((y, c), 0) + v
    keys2 = {(y, k) for (s, y, k) in keyset}
    return df, summ2, keys2


def _tag(df, year, source):
    df = df.copy()
    df["year"] = year
    df["source"] = source
    return df


def unify_micro(conflict_keys: set) -> dict:
    raw = {}
    for y in MICRO_RECOV_YEARS:
        p = RECOV / "micro" / f"micro_wide_{y}.parquet"
        if p.exists():
            raw[y] = _tag(pd.read_parquet(p), y, "recovered")
    for y in MICRO_LIVE_YEARS:
        p = MICRO_LIVE / f"data{y}.parquet"
        if p.exists():
            raw[y] = _tag(pd.read_parquet(p), y, "live")
    # global union column order across all years
    big = union_concat(list(raw.values()))
    cols = list(big.columns)
    out = {}
    for y, df in raw.items():
        f = df.reindex(columns=cols)
        hc = []
        for t in f.itertuples(index=False):
            d = {"barcode": getattr(t, "barcode", None), "sample_id": getattr(t, "sample_id", None)}
            hc.append((y, micro_key(d)) in conflict_keys)
        f["has_conflict"] = hc
        out[y] = f
    return out


def unify_chem(conflict_keys: set) -> dict:
    out = {}
    for section in CHEM_SECTIONS:
        raw = {}
        for y in RECOV_YEARS:
            p = RECOV / "chem" / f"chem_{section}_{y}.parquet"
            if p.exists():
                raw[y] = _tag(pd.read_parquet(p), y, "recovered")
        for y in LIVE_YEARS:
            p = CHEM_LIVE / f"chem_{section}_{y}.parquet"
            if p.exists():
                raw[y] = _tag(pd.read_parquet(p), y, "live")
        if not raw:
            continue
        cols = list(union_concat(list(raw.values())).columns)
        for y, df in raw.items():
            f = df.reindex(columns=cols)
            keys = [norm_key(getattr(t, "sample_id", None)) for t in f.itertuples(index=False)]
            f["has_conflict"] = [(section, y, k) in conflict_keys for k in keys]
            out[(section, y)] = f
    return out


def _summary_to_json(micro_summary, chem_summary) -> dict:
    def pack(summ, keyed_by_section):
        d = {}
        for key, v in summ.items():
            if keyed_by_section:
                s, y, c = key
                d.setdefault(s, {}).setdefault(str(y), {})[c] = v
            else:
                y, c = key
                d.setdefault(str(y), {})[c] = v
        return d
    return {"micro": pack(micro_summary, False), "chem": pack(chem_summary, True)}


def write_all():
    (OUT / "data" / "micro").mkdir(parents=True, exist_ok=True)
    (OUT / "data" / "chem").mkdir(parents=True, exist_ok=True)
    (OUT / "conflicts").mkdir(parents=True, exist_ok=True)

    cdf_m, csum_m, ckeys_m = conflicts_micro()
    cdf_c, csum_c, ckeys_c = conflicts_chem()

    for y, f in unify_micro(ckeys_m).items():
        f.to_parquet(OUT / "data" / "micro" / f"micro_{y}.parquet", index=False)
    for (s, y), f in unify_chem(ckeys_c).items():
        f.to_parquet(OUT / "data" / "chem" / f"chem_{s}_{y}.parquet", index=False)

    cdf_m.to_parquet(OUT / "conflicts" / "conflicts_micro.parquet", index=False)
    cdf_c.to_parquet(OUT / "conflicts" / "conflicts_chem.parquet", index=False)
    summary = _summary_to_json(csum_m, csum_c)
    (OUT / "conflicts" / "conflicts_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


_CONFLICT_CATS = ("value_conflict", "recovered_no_verdict")


def conflict_totals(summary) -> tuple[int, int]:
    """(micro, chem) counts of the rows written to the conflict report —
    value_conflict + recovered_no_verdict only (not the full joined total)."""
    micro = sum(n for yr in summary["micro"].values()
                for c, n in yr.items() if c in _CONFLICT_CATS)
    chem = sum(n for sec in summary["chem"].values() for yr in sec.values()
               for c, n in yr.items() if c in _CONFLICT_CATS)
    return micro, chem


def main() -> int:
    summary = write_all()
    mc, cc = conflict_totals(summary)
    print(f"retrieved-data built. conflict rows (value_conflict+recovered_no_verdict): "
          f"micro={mc} chem={cc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
