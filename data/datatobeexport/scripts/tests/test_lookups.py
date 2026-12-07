import sys
from pathlib import Path
HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))          # datatobeexport/scripts
from lookups import load_resolvers, normalize     # noqa: E402

REF = HERE.parents[2] / "reference"                # datatobeexport/reference


def test_normalize_arabic_alef():
    assert normalize("  إيشريشيا  كولاي ") == normalize("ايشريشيا كولاي")


def test_sample_type_by_gso():
    r = load_resolvers(REF)
    assert r.resolve_sample_type("L-8") == 45        # Honey (sample_types.csv)
    assert r.resolve_sample_type("l-8") == 45        # case-insensitive
    assert r.resolve_sample_type("ZZ-99") is None    # logged, not raised


def test_chem_section_crosswalk():
    r = load_resolvers(REF)
    assert r.resolve_chem_section("water_analysis") == (3, 9)   # Water Chemistry
    assert r.resolve_chem_section("aflatoxins") == (3, 12)      # Mycotoxin
    assert r.resolve_chem_section("rejected") == (3, None)


def test_micro_section():
    r = load_resolvers(REF)
    assert r.resolve_micro_section() == (4, 14)


def test_unmatched_logged():
    r = load_resolvers(REF)
    r.resolve_sample_type("NOPE")
    assert r.unmatched["sample_type"]["NOPE"] == 1


def test_resolve_test_en_and_ar():
    r = load_resolvers(REF)
    assert r.resolve_test("E.coli O157") is not None
    assert r.resolve_test("  e.coli o157 ") == r.resolve_test("E.coli O157")
    assert r.resolve_test("إيشريشيا كولاي 0157") is not None


def test_resolve_test_miss_is_logged():
    r = load_resolvers(REF)
    assert r.resolve_test("Totally Not A Test") is None
    assert r.unmatched["test"]["Totally Not A Test"] == 1


def test_resolve_test_scoped_by_gso():
    r = load_resolvers(REF)
    # same test name has distinct catalog rows per GSO (C.perfringens: J-8 vs G-3)
    id_j8 = r.resolve_test("C.perfringens", "J-8")
    id_g3 = r.resolve_test("C.perfringens", "G-3")
    assert id_j8 is not None and id_g3 is not None
    assert id_j8 != id_g3                    # scoped to the sample's GSO, not "first wins"
    assert r.resolve_test("C.perfringens") is not None   # name-only fallback still works


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(); print(f"  ok {name}")
    print("lookups: all passed")
