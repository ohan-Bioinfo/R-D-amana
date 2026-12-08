"""Page tests — stateless upload/results tool with reference panel + pipeline figure.
Run: microbiology/.venv/bin/python chemistry/pesticide_check/scripts/tests/test_pesticide_page.py
"""
from pathlib import Path
REPO = next(a for a in Path(__file__).resolve().parents if (a / "server.py").exists())
# page lives beside its own package (resilient to the departments/ layout)
PAGE = Path(__file__).resolve().parents[3] / "reports" / "pesticide-check.html"
LANDING = REPO / "build_landing.py"


def test_page_exists():
    assert PAGE.exists(), f"missing {PAGE}"

def test_page_core_elements():
    html = PAGE.read_text(encoding="utf-8")
    for token in ['dir="rtl"', 'type="file"', '/api/pesticide/check',
                  '/api/pesticide/learn', 'id="verdict-rows"', 'id="downloadBtn"']:
        assert token in html, f"page missing: {token}"

def test_page_filter_chips():
    html = PAGE.read_text(encoding="utf-8")
    for f in ['data-filter="conforming"', 'data-filter="non_conforming"',
              'data-filter="needs_review"']:
        assert f in html, f"page missing filter chip: {f}"

def test_page_reference_panel():
    html = PAGE.read_text(encoding="utf-8")
    assert 'id="reference"' in html and "GSO 382:2021" in html

def test_page_shows_both_sources_with_logos():
    html = PAGE.read_text(encoding="utf-8")
    assert "GSO 382:2021" in html and "EU" in html          # Middle East + EU sources
    assert html.count('class="src-logo"') >= 2              # a logo mark per source

def test_page_pipeline_figure():
    assert 'class="pipeline"' in PAGE.read_text(encoding="utf-8")

def test_page_is_stateless_no_approval():
    # approval/audit UI was removed in the stateless redesign
    html = PAGE.read_text(encoding="utf-8")
    assert 'id="reviewer"' not in html and 'ovr-verdict' not in html

def test_landing_links_page():
    assert "reports/pesticide-check.html" in LANDING.read_text(encoding="utf-8")


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nPASS  {len(tests)} tests")


if __name__ == "__main__":
    main()
