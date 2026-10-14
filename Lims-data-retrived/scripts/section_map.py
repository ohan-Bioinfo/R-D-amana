# Curated Category -> (department, section). The DB's analysiscategories.department
# column is WRONG (files Aflatoxins and Special Test under "Sampling"), so we map
# explicitly. Keys are the Category string .strip()'d.
SECTION_MAP = {
    "ميكروبيولوجي الأغذية (Food Microbiology)": ("micro", "food_micro"),
    "ميكروبيولوجي المياه (Water Microbiology)": ("micro", "water_micro"),
    "SWABS (المسحات)": ("micro", "swabs"),
    "عينة مايكروبايولوجي مرفوضة": ("micro", "rejected"),
    "micro tril": ("micro", "food_micro"),
    "كيمياء الأغذية (Food Chemistry)": ("chem", "food_chemistry"),
    "كيمياء المياه (Water Chemistry / GSO,WHO)": ("chem", "water_analysis"),
    "تحليل العسل (Honey Analysis / GSO)": ("chem", "honey"),
    "المبيدات (Pesticides /GSO)": ("chem", "pesticides"),
    "المبيدات (Pesticides /UK)": ("chem", "pesticides"),
    "المبيدات (Pesticides /EU)": ("chem", "pesticides"),
    "المعادن الثقيلة (Heavy Metals)": ("chem", "heavy_metals"),
    "السموم الفطرية (Aflatoxins)": ("chem", "aflatoxins"),
    "الأدوية البيطرية ( Veterinary Drugs )": ("chem", "veterinary_drugs"),
    "عينه كيمياء مرفوضة": ("chem", "rejected"),
    "الفحوصات الخاصة (Special Test)": ("nonanalytical", "special_test"),
    "عينة مرفوضة": ("nonanalytical", "rejected_generic"),
    "لم يتم استقبال العينة": ("nonanalytical", "not_received"),
}

def classify_category(raw_category):
    key = ("" if raw_category is None else str(raw_category)).strip()
    return SECTION_MAP[key]  # KeyError on unknown — intentional
