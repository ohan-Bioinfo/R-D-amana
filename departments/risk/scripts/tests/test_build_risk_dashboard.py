"""Integration test for the risk dashboard builder.

Run: departments/microbiology/.venv/bin/python departments/risk/scripts/tests/test_build_risk_dashboard.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_risk_dashboard as build


def test_build_writes_inlined_report():
    out = build.main()
    assert out.exists(), out
    html = out.read_text(encoding="utf-8")
    assert "__DATA__" not in html, "placeholder not replaced"
    assert "__LOGO__" not in html, "emblem placeholder not replaced"
    assert "data:image/jpeg;base64," in html, "emblem not embedded"
    assert '"total": 39139' in html, "expected total missing"
    assert "Central" in html


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"  ok {fn.__name__}")
    print(f"\n{len(fns)} passed")
