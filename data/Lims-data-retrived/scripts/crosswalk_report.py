import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyword_crosswalk as X

FIXED = ["heavy_metals", "aflatoxins", "honey", "water_analysis", "food_chemistry"]

def main():
    bad = False
    for sec in FIXED:
        mapped, total, unmapped = X.coverage(sec)
        extra = X.extras_seen(sec)
        n_extra = len(extra)
        print(f"{sec}: mapped {mapped}/{total} rows, extra-schema rows {n_extra}, unmapped {len(unmapped)}")
        for kw, an in unmapped:
            print(f"  UNMAPPED: {kw!r} / {an!r}")
        if n_extra:
            top = (extra.groupby(["Keyword", "Analysis"]).size()
                   .sort_values(ascending=False).head(15))
            for (kw, an), n in top.items():
                print(f"  extra: {kw!r} / {an!r}  x{n}")
        if unmapped:
            bad = True
    print("RESULT:", "FAIL — unmapped analytes remain" if bad else "OK — full coverage")

if __name__ == "__main__":
    main()
