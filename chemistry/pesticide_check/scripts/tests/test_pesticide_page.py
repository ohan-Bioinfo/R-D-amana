"""Task 7 tests — the upload/review/approve page + portal link.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_pesticide_page.py
"""
import os
from pathlib import Path
REPO = Path(__file__).resolve().parents[4]
PAGE = REPO / "chemistry" / "reports" / "pesticide-check.html"
LANDING = REPO / "build_landing.py"


def test_page_exists():
    assert PAGE.exists(), f"missing {PAGE}"

def test_page_core_elements():
    html = PAGE.read_text(encoding="utf-8")
    for token in ['dir="rtl"', 'type="file"', 'id="reviewer"',
                  '/api/pesticide/check', '/api/pesticide/approve',
                  'id="verdict-rows"']:
        assert token in html, f"page missing: {token}"

def test_page_filter_chips():
    html = PAGE.read_text(encoding="utf-8")
    for f in ['data-filter="conforming"', 'data-filter="non_conforming"',
              'data-filter="needs_review"']:
        assert f in html, f"page missing filter chip: {f}"

def test_landing_links_page():
    assert "reports/pesticide-check.html" in LANDING.read_text(encoding="utf-8")

def test_page_has_override_control():
    # I5: per-row verdict override with a reason field must exist in the UI.
    html = PAGE.read_text(encoding="utf-8")
    assert 'class="ovr-verdict"' in html and 'class="ovr-reason"' in html


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
