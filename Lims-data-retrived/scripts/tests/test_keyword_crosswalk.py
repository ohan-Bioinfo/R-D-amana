import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import keyword_crosswalk as X

def main():
    assert X.result_key_for("heavy_metals", "AS", "الزرنيخ (Arsenic)") == "arsenic"
    assert X.result_key_for("heavy_metals", "Pb", "الرصاص (Lead)") == "lead"
    assert X.result_key_for("heavy_metals", "Cu", "النحاس (Copper)") == "copper"
    assert X.result_key_for("heavy_metals", "Zn", "الزنك (Zinc)") == "zinc"
    assert X.result_key_for("heavy_metals", "Fe", "الحديد (Iron)") == "iron"
    # aflatoxins total has a limit
    assert X.result_key_for("aflatoxins", "total", "الإجمالي") in ("total_ppb", "total")
    # coverage: every heavy_metals row must map (fail loudly if the YAML missed an analyte)
    mapped, total, unmapped = X.coverage("heavy_metals")
    assert not unmapped, f"unmapped heavy_metals analytes: {unmapped}"
    # full coverage on all fixed-panel sections
    for sec in ["aflatoxins", "honey", "water_analysis", "food_chemistry"]:
        mapped, total, unmapped = X.coverage(sec)
        assert not unmapped, f"unmapped {sec} analytes: {unmapped}"
    print("test_keyword_crosswalk OK")

if __name__ == "__main__":
    main()
