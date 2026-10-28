"""Fixed-panel chem sections store each analyte as a <x>_value column (with an
optional <x>_limit_value). This maps every value column to a human test name
(resolved against the tests catalog at build time) and its paired limit column.
Column lists verified against chemistry/cleaned/chem_<section>_2025.parquet."""


def _pairs(section_cols, names):
    """names: {value_col: test_name}. Pairs each with <base>_limit_value if listed."""
    limitset = set(section_cols)
    out = []
    for value_col, test_name in names.items():
        base = value_col[:-len("_value")]
        limit_col = f"{base}_limit_value"
        out.append((test_name, value_col, limit_col if limit_col in limitset else None))
    return out


_WATER_COLS = ["temperature_value", "ph_value", "ec_value", "tds_value", "do_value",
    "turbidity_value", "free_chlorine_value", "total_chlorine_value", "total_hardness_value",
    "total_alkalinity_value", "fluoride_value", "chloride_value", "nitrate_value",
    "nitrite_value", "sulphate_value"]
_WATER_NAMES = {"temperature_value": "Temperature", "ph_value": "pH", "ec_value": "Electrical Conductivity",
    "tds_value": "Total Dissolved Solids", "do_value": "Dissolved Oxygen", "turbidity_value": "Turbidity",
    "free_chlorine_value": "Free Chlorine", "total_chlorine_value": "Total Chlorine",
    "total_hardness_value": "Total Hardness", "total_alkalinity_value": "Total Alkalinity",
    "fluoride_value": "Fluoride", "chloride_value": "Chloride", "nitrate_value": "Nitrate",
    "nitrite_value": "Nitrite", "sulphate_value": "Sulphate"}

_HM_METALS = ["silver", "aluminum", "arsenic", "barium", "beryllium", "cadmium", "cobalt", "chromium",
    "cesium", "copper", "iron", "manganese", "nickel", "lead", "rubidium", "selenium", "strontium",
    "uranium", "mercury", "vanadium", "zinc", "calcium", "potassium", "magnesium", "sodium"]
_HM_NAMES = {f"{m}_value": m.capitalize() for m in _HM_METALS}
_HM_ALL = [f"{m}_value" for m in _HM_METALS] + [f"{m}_limit_value" for m in _HM_METALS]

_FOOD_NAMES = {"moisture_value": "Moisture", "ash_value": "Ash", "concentration_value": "Concentration",
    "refractive_index_value": "Refractive Index", "acidity_value": "Acidity", "rancidity_value": "Rancidity",
    "ph_value": "pH", "peroxide_value": "Peroxide Value", "acid_number_value": "Acid Number",
    "fat_value": "Fat", "total_solids_value": "Total Solids", "total_solids_nonfat_value": "Total Solids Non-Fat"}
_FOOD_ALL = list(_FOOD_NAMES) + [c.replace("_value", "_limit_value") for c in _FOOD_NAMES]

_HONEY_NAMES = {"glucose_value": "Glucose", "fructose_value": "Fructose",
    "glucose_plus_fructose_value": "Glucose + Fructose", "sucrose_value": "Sucrose",
    "maltose_value": "Maltose", "hmf_value": "HMF", "concentration_value": "Concentration",
    "moisture_value": "Moisture", "acidity_value": "Acidity"}
_HONEY_ALL = list(_HONEY_NAMES) + [c.replace("_value", "_limit_value") for c in _HONEY_NAMES]

_AFLA_NAMES = {"total_ppb_value": "Total Aflatoxins", "g2_ppb_value": "Aflatoxin G2",
    "g1_ppb_value": "Aflatoxin G1", "b2_ppb_value": "Aflatoxin B2", "b1_ppb_value": "Aflatoxin B1"}
_AFLA_ALL = list(_AFLA_NAMES) + ["limit_ppb_value"]

PANELS = {
    "water_analysis": _pairs(_WATER_COLS, _WATER_NAMES),         # no limit cols in water
    "heavy_metals": _pairs(_HM_ALL, _HM_NAMES),
    "food_chemistry": _pairs(_FOOD_ALL, _FOOD_NAMES),
    "honey": _pairs(_HONEY_ALL, _HONEY_NAMES),
    "aflatoxins": _pairs(_AFLA_ALL, _AFLA_NAMES),
}
