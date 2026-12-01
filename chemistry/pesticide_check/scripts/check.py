"""Strict-comparison conformity rules engine.

Pure and deterministic: given a measured concentration and the (already matched)
substance + commodity, decide conforming / non_conforming / needs_review against
the GSO 382:2021 reference. No network, no LLM. Every verdict carries the rule it
was decided by and the MRL provenance.

Rule order (spec §7): needs_review (either match missing) -> nd -> prohibited ->
numeric MRL -> default 0.01 for an unlisted (substance, commodity).
"""
from __future__ import annotations
import os
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_mrl_db import SOURCE, VERSION, OUT_PARQUET  # noqa: E402


class ReferenceIndex:
    """(substance, commodity) -> reference row, built from the Task 1 parquet."""

    def __init__(self, df: pd.DataFrame):
        self._by_key: dict[tuple[str, str], dict] = {}
        for row in df.to_dict("records"):
            self._by_key[(row["substance"], row["commodity"])] = row

    @classmethod
    def from_parquet(cls, path: Path = OUT_PARQUET) -> "ReferenceIndex":
        return cls(pd.read_parquet(path))

    def lookup(self, substance: str, commodity: str) -> dict | None:
        return self._by_key.get((substance, commodity))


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

    if row is not None and bool(row.get("is_prohibited")):
        return _verdict("non_conforming", "prohibited",
                        reason="prohibited substance detected (presence forbidden)")

    if row is not None:
        mrl = _num(row.get("mrl_mgkg"))
        remark = (row.get("remark") or "")
        if mrl is None:                      # row exists but no usable numeric limit
            return _verdict("needs_review", "unparseable-mrl", remark=remark,
                            reason="GSO row has no usable numeric MRL", needs_review=True)
        verdict = "non_conforming" if (conc_ppm is not None and conc_ppm > mrl) else "conforming"
        note = " (limit at the detection level)" if row.get("is_lod") else ""
        return _verdict(verdict, "mrl", mrl_value=mrl, remark=remark,
                        reason=f"{conc_ppm} vs MRL {mrl} mg/kg{note}")

    # matched substance+commodity but no GSO row -> policy default
    verdict = "non_conforming" if (conc_ppm is not None and conc_ppm > default_mrl) else "conforming"
    return _verdict(verdict, "default-0.01", mrl_value=default_mrl,
                    reason=f"no GSO MRL for this pair; default {default_mrl} mg/kg applied")
