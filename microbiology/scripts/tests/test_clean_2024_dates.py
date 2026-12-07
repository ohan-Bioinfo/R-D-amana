"""Date-extraction fallback for 2026 RE-DD-MM-YY.xlsx daily files whose in-sheet
banner was left as an unfilled template (00/00/YYYY).

Run: microbiology/.venv/bin/python microbiology/scripts/tests/test_clean_2024_dates.py
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import clean_2024 as C  # noqa: E402


def test_re_filename_date():
    # RE-DD-MM-YY.xlsx (and trailing-underscore variant) must parse from filename
    assert C.parse_date_from_filename("RE-15-01-26.xlsx") == date(2026, 1, 15)
    assert C.parse_date_from_filename("RE-17-02-26_.xlsx") == date(2026, 2, 17)
    assert C.parse_date_from_filename("RE-05-03-26.xlsx") == date(2026, 3, 5)


def test_existing_filename_patterns_still_work():
    assert C.parse_date_from_filename("280724.xlsx") == date(2024, 7, 28)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok {fn.__name__}")
    print(f"\n{len(fns)} passed")
