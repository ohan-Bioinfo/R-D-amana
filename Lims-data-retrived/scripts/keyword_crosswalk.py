# Recovery (Keyword, Analysis) -> chem schema result_key, per section.
#
# Built by enumerating every distinct (Keyword, Analysis) combo in the split
# recovery results (see crosswalk_report.py) and mapping each to the matching
# `result:` key of chemistry/schemas/chem_<section>.yaml.
#
# Keyword keys are EXACT strings after .strip() — case matters: in water_analysis
# `Ca` is calcium while `ca` is cadmium; `Co` is copper while `CO` is cobalt;
# in aflatoxins `AF` is G1 while `af` is B1.
#
# Extras: analytes present in the recovery that have NO column in the existing
# schema (e.g. gallium, thallium in heavy_metals). They are recognized, reported,
# and flagged — their cells are skipped by the transformer, never guessed.
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_paths as P
import pandas as pd

def _norm(tok):
    return ("" if tok is None else str(tok)).strip()

# section -> { exact Keyword : result_key }
CROSSWALK = {
    "heavy_metals": {
        "AS": "arsenic", "Arsenic": "arsenic",
        "Pb": "lead", "Lead": "lead",
        "Cd": "cadmium", "000": "cadmium",
        "Cu": "copper", "cu": "copper",
        "Zn": "zinc", "Fe": "iron",
        "Ba": "barium", "AFLA": "barium",
        "Be": "beryllium", "0": "beryllium",
        "Hg": "mercury", "hg": "mercury",
        "Ni": "nickel", "Nickel": "nickel",
        "Mn": "manganese", "Manganese": "manganese",
        "Cr": "chromium", "cr": "chromium",
        "U": "uranium", "Uranium": "uranium",
        "Se": "selenium", "Selenium": "selenium",
        "Ag": "silver", "Al": "aluminum",
        "CO": "cobalt", "Rb": "rubidium", "Cs": "cesium", "Sr": "strontium",
    },
    "aflatoxins": {
        "B1": "b1_ppb", "af": "b1_ppb",
        "B2": "b2_ppb", "afla": "b2_ppb",
        "G1": "g1_ppb", "AF": "g1_ppb",
        "G2": "g2_ppb", "AFL": "g2_ppb",
        "AFLAT": "total_ppb", "afl": "total_ppb", "total": "total_ppb",
    },
    "honey": {
        "Glu": "glucose", "fruc": "fructose",
        "inv": "glucose_plus_fructose",
        "Sucr": "sucrose", "suc": "sucrose",
        "Mal": "maltose", "Malt": "maltose",
        "HMF": "hmf", "Hmf": "hmf",
        "Moi": "moisture", "aci": "acidity",
        "Color": "sensory", "Od": "sensory", "Tas": "sensory", "Pu": "sensory",
    },
    "water_analysis": {
        "temp": "temperature", "pH": "ph", "EC": "ec", "TDS": "tds", "DO": "do",
        "turbi": "turbidity", "ft": "free_chlorine", "tc": "total_chlorine",
        "to": "total_hardness", "alka": "total_alkalinity",
        "F": "fluoride", "Fluoride": "fluoride", "flo": "fluoride",
        "Cl": "chloride", "chlo": "chloride",
        "NO3": "nitrate", "nit": "nitrate",
        "NO2": "nitrite", "ni": "nitrite",
        "SO4": "sulphate", "Su": "sulphate",
    },
    "food_chemistry": {
        "Mois": "moisture", "mois": "moisture", "Moisture": "moisture",
        "Ash": "ash", "BR": "concentration",
        "ref": "refractive_index", "Acid": "acidity", "ranc": "rancidity",
        "pH1": "ph", "Per": "peroxide", "ac": "acid_number", "Fat": "fat",
        "TSolid": "total_solids", "TotalSolids": "total_solids",
        "NFS": "total_solids_nonfat",
        "tex": "sensory_texture", "color": "sensory_color",
        "odor": "sensory_smell", "TES": "sensory_taste", "Tas": "sensory_taste",
    },
    # pesticides & veterinary_drugs are long-format; no per-analyte schema keys
}

# section -> set of exact Keywords that are real analytes with no schema column
EXTRAS = {
    "heavy_metals": {"Ga", "Sb", "Th", "Ti", "bo"},
    "honey": {"FG", "E_C", "TSolid", "DIA", "Mel", "insol", "pH_honey"},
    "water_analysis": {
        "Am", "NH3", "NH4", "Ba", "Be", "CO", "CO3", "Ca", "Cd", "Ch", "Co",
        "Ir", "Me", "Mg", "Na", "Ni", "PO4", "Pb", "Pot", "Se", "Si", "TC",
        "TOC", "TSS", "Th", "Ur", "Zi", "alm", "anti", "ars", "bo", "br",
        "ca", "in", "le", "ma", "mag", "moly", "ph", "so", "ta",
    },
    "food_chemistry": {
        "AS", "Arach", "Arch", "CAP", "Color", "Cu", "DrW", "FS", "FU", "Fs",
        "HMF", "Hg", "Ins", "Lino", "NaCl", "NtW", "Od", "Ole", "Pal", "SC",
        "SCh", "SU", "SULF", "Sod", "Ste", "Sul", "Sulfap", "TD", "TVBN",
        "TS", "Tetr", "af", "arachi", "chl", "co2", "ffa", "fu", "myr",
        "nif", "nitr", "nitro", "pro", "sa", "su", "sul", "sulf", "sulfa",
        "sulpht",
    },
}

def result_key_for(section, keyword, analysis=None):
    """schema result_key, or None (unmapped / recognized-extra / long-format)."""
    d = CROSSWALK.get(section, {})
    k = _norm(keyword)
    if k in d:
        return d[k]
    return None  # caller checks extras / records a flag; no silent guessing

def is_extra(section, keyword):
    return _norm(keyword) in EXTRAS.get(section, set())

def coverage(section):
    """(mapped_rows, total_rows, unmapped [(keyword, analysis)...]).
    mapped = rows with a schema key + rows whose analyte is a documented extra."""
    df = pd.read_parquet(P.RAW / "_results_split.parquet")
    d = df[(df.dept == "chem") & (df.section == section)]
    keys = d["Keyword"].map(_norm)
    have_key = keys.isin(set(CROSSWALK.get(section, {})))
    is_xtr = keys.isin(EXTRAS.get(section, set()))
    mapped_mask = have_key | is_xtr
    unmapped = sorted(set(zip(d.loc[~mapped_mask, "Keyword"].fillna("<NA>"),
                              d.loc[~mapped_mask, "Analysis"].fillna("<NA>"))))
    return int(mapped_mask.sum()), len(d), unmapped

def extras_seen(section):
    df = pd.read_parquet(P.RAW / "_results_split.parquet")
    d = df[(df.dept == "chem") & (df.section == section)]
    keys = d["Keyword"].map(_norm)
    return d[keys.isin(EXTRAS.get(section, set()))]
