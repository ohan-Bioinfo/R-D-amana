"""Pesticide-name and commodity matching.

The only "intelligent" part of the agent — and deliberately conservative: a match
is auto-applied ONLY on an exact normalized hit or a curated alias. Fuzzy results
are *suggestions* a human confirms; they are never auto-applied (spec §6). An
unmatched term yields matched=None with ranked suggestions so the row becomes
needs-review rather than a guess.
"""
from __future__ import annotations
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))  # chemistry/scripts/_common
from _common import normalise_text  # noqa: E402
from rapidfuzz import process, fuzz  # noqa: E402

REF_DIR = Path(__file__).resolve().parents[1] / "reference"

# Arabic letter folding so spelling/diacritic variants collapse to one key.
_AR_FOLD = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه",
    "ء": "", "ـ": "",
})
_TASHKEEL = re.compile(r"[ً-ْ]")
_PAREN = re.compile(r"\(.*?\)")
_NONWORD = re.compile(r"[^\w؀-ۿ]+")


def _fold(s: str) -> str:
    return _TASHKEEL.sub("", s.translate(_AR_FOLD))


def normalize_name(s: str) -> str:
    """Casefold + Arabic-fold + drop parenthetical residue-definition tails +
    collapse punctuation/whitespace. Used as the match key for substances."""
    s = normalise_text(s) or ""
    s = _PAREN.sub(" ", s.lower())
    s = _fold(s)
    return _NONWORD.sub(" ", s).strip()


def normalize_commodity(s: str) -> str:
    """Like normalize_name but keeps parenthetical qualifiers (they distinguish
    commodities, e.g. 'Edible offal (mammalian)')."""
    s = normalise_text(s) or ""
    s = _fold(s.lower())
    return _NONWORD.sub(" ", s).strip()


def _result(matched, score, suggestions):
    return {"matched": matched, "score": score, "suggestions": suggestions}


def _suggest(key: str, norm_to_orig: dict[str, str], limit: int = 5):
    hits = process.extract(key, list(norm_to_orig.keys()), scorer=fuzz.WRatio, limit=limit)
    return [(norm_to_orig[k], float(sc)) for k, sc, _ in hits]


def match_substance(raw: str, choices: list[str], aliases: dict[str, str]) -> dict:
    key = normalize_name(raw)
    norm_to_orig = {normalize_name(c): c for c in choices}
    if key in aliases:                       # curated alias (keyed by normalized form)
        return _result(aliases[key], 100, [])
    if key in norm_to_orig:                  # exact normalized hit
        return _result(norm_to_orig[key], 100, [])
    return _result(None, 0, _suggest(key, norm_to_orig))   # suggestion-only


def match_commodity(sample_category: str, sample_name: str,
                    choices: list[str], cmap: dict[str, str]) -> dict:
    cands = [c for c in (sample_name, sample_category) if c]
    norm_to_orig = {normalize_commodity(c): c for c in choices}
    for raw in cands:                        # exact normalized hit on a GSO commodity
        key = normalize_commodity(raw)
        if key in norm_to_orig:
            return _result(norm_to_orig[key], 100, [])
    for raw in cands:                        # curated keyword map (keyword contained)
        key = normalize_commodity(raw)
        for kw, gso in cmap.items():
            if kw and kw in key:
                return _result(gso, 100, [])
    key = normalize_commodity(cands[0]) if cands else ""
    return _result(None, 0, _suggest(key, norm_to_orig))


def _load_two_col(path: Path, key_norm) -> dict[str, str]:
    import csv
    out: dict[str, str] = {}
    if not path.exists():
        return out
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.reader(fh):
            if len(row) < 2 or not row[0].strip() or row[0].strip().lower() in ("uploaded", "keyword"):
                continue
            out[key_norm(row[0])] = row[1].strip()
    return out


def load_aliases(path: Path = REF_DIR / "pesticide_aliases.csv") -> dict[str, str]:
    return _load_two_col(path, normalize_name)


def load_commodity_map(path: Path = REF_DIR / "gso_commodity_map.csv") -> dict[str, str]:
    return _load_two_col(path, normalize_commodity)


def load_crosswalk(path: Path = REF_DIR / "gso_eu_commodity_crosswalk.csv") -> list[tuple[str, str]]:
    """GSO<->EU commodity equivalences: (gso_commodity, eu_commodity) pairs. Used so an
    EU-source fallback can be reached under the EU's own name for the same commodity."""
    import csv
    pairs: list[tuple[str, str]] = []
    if not Path(path).exists():
        return pairs
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.reader(fh):
            if len(row) < 2 or not row[0].strip() or row[0].strip().lower() == "gso_commodity":
                continue
            pairs.append((row[0].strip(), row[1].strip()))
    return pairs
