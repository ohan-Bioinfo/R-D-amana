import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import section_map as S

def main():
    assert S.classify_category("السموم الفطرية (Aflatoxins)") == ("chem", "aflatoxins")
    assert S.classify_category("ميكروبيولوجي الأغذية (Food Microbiology)  ") == ("micro", "food_micro")
    assert S.classify_category(" الأدوية البيطرية ( Veterinary Drugs )") == ("chem", "veterinary_drugs")
    assert S.classify_category("الفحوصات الخاصة (Special Test)") == ("nonanalytical", "special_test")
    # all three pesticide locales collapse to one section
    for c in ["المبيدات (Pesticides /GSO) ", "المبيدات (Pesticides /UK) ", "المبيدات (Pesticides /EU) "]:
        assert S.classify_category(c) == ("chem", "pesticides"), c
    try:
        S.classify_category("totally unknown category")
        raise SystemExit("expected KeyError")
    except KeyError:
        pass
    print("test_section_map OK")

if __name__ == "__main__":
    main()
