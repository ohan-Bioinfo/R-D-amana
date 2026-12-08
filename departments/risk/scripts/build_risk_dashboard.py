"""Build the Integrated Risk Assessment dashboard.

Computes the sample-level payload (risk_model.build_payload) and inlines it
into the self-contained template, writing one HTML file. No hard-coded
numbers — everything recomputes from the cleaned parquets.

Run: departments/microbiology/.venv/bin/python departments/risk/scripts/build_risk_dashboard.py
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

from risk_model import ROOT, build_payload

TEMPLATE = ROOT / "departments" / "risk" / "app" / "risk_template.html"
EMBLEM = ROOT / "departments" / "risk" / "assets" / "amanah_emblem.jpg"
OUT = ROOT / "departments" / "risk" / "reports" / "risk_dashboard.html"


def _data_uri(path: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def main() -> Path:
    payload = build_payload(ROOT)
    template = TEMPLATE.read_text(encoding="utf-8")
    assert template.count("__DATA__") == 1, "template must contain exactly one __DATA__"
    html = template.replace("__DATA__", json.dumps(payload, ensure_ascii=False))
    html = html.replace("__LOGO__", _data_uri(EMBLEM))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT}  ({OUT.stat().st_size/1024:.0f} KB, {payload['total']} samples, "
          f"{payload['located']} located, {payload['nc_pct']}% NC)")
    return OUT


if __name__ == "__main__":
    main()
