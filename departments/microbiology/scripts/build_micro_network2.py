"""Microbiology POSITIVE constellation — a three-ring dependency-graph view
(ECharts 6, layout:'none' with precomputed ring coordinates, like the npm
dependency example): sector <-> food category <-> pathogen, positive samples
only. Thin curved edges, adjacency highlight on hover, thumbnail minimap.

Same cleaned parquet inputs and helpers as the sunburst builder. Self-contained
output (ECharts + fonts + emblem inlined — no CDN at view time).

Run:  microbiology/.venv/bin/python microbiology/scripts/build_micro_network2.py
Out:  microbiology/reports/microbiology_network2.html
Package: ECharts 6 — https://echarts.apache.org  (v6 needed for `thumbnail`)
"""
from __future__ import annotations
import base64
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
import pandas as pd

from build_classification_table import classify, _val
from build_dashboard_combined import (
    derive_sector_5, normalize_organism, load_test_classification,
)

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor"
OUT = ROOT / "reports" / "microbiology_network2.html"
LOGO = ROOT / "assets" / "riyadh_emblem.jpg"
LIB = VENDOR / "echarts-6.0.0.min.js"


def ring(names, radius, phase=0.0):
    """Evenly spaced (x, y) on a circle; angle 0 = top, counter-clockwise."""
    out = {}
    k = len(names)
    for i, nm in enumerate(names):
        a = phase + 2 * math.pi * i / k
        out[nm] = (round(radius * math.sin(a), 4), round(-radius * math.cos(a), 4))
    return out


def build():
    tc = load_test_classification()
    pathogen_set = {normalize_organism(t) for t in tc["pathogen"]}

    sec_n: Counter = Counter()          # positive samples per sector
    cat_n: Counter = Counter()          # positive samples per category
    org_n: Counter = Counter()          # detections per pathogen
    sc_links: Counter = Counter()       # (sector, category) -> positive samples
    cp_links: Counter = Counter()       # (category, pathogen) -> detections
    positives = 0
    for y in (2024, 2025):
        d = pd.read_parquet(ROOT / "cleaned" / f"data{y}.parquet")
        for r in d.to_dict("records"):
            if r.get("has_pathogen_failure") is not True:
                continue
            inv = r.get("invalid_tests")
            failed = [normalize_organism(t) for t in inv if t] if inv is not None else []
            paths = sorted({t for t in failed if t in pathogen_set})
            if not paths:
                continue
            positives += 1
            sec = derive_sector_5(_val(r.get("municipality")), _val(r.get("sector"))) or "Unspecified"
            cat = classify(r)[0]
            sec_n[sec] += 1
            cat_n[cat] += 1
            sc_links[(sec, cat)] += 1
            for p in paths:
                org_n[p] += 1
                cp_links[(cat, p)] += 1

    # fixed ring layout: pathogens inner, categories middle, sectors outer —
    # each ring ordered by weight so the heavy hubs sit together
    P = {p: xy for p, xy in ring([p for p, _ in org_n.most_common()], 0.30).items()}
    C = {c: xy for c, xy in ring([c for c, _ in cat_n.most_common()], 0.62, phase=math.pi / max(len(cat_n), 1)).items()}
    S = {s: xy for s, xy in ring([s for s, _ in sec_n.most_common()], 0.94).items()}

    def size(n, mx, lo, hi):
        return round(lo + (hi - lo) * (n / mx) ** 0.5, 1)

    nodes = []
    for p, n in org_n.most_common():
        x, yv = P[p]
        nodes.append({"id": f"P·{p}", "name": p, "category": 2, "value": n,
                      "x": x, "y": yv, "symbolSize": size(n, max(org_n.values()), 12, 34)})
    for c, n in cat_n.most_common():
        x, yv = C[c]
        nodes.append({"id": f"C·{c}", "name": c, "category": 1, "value": n,
                      "x": x, "y": yv, "symbolSize": size(n, max(cat_n.values()), 12, 40)})
    for s, n in sec_n.most_common():
        x, yv = S[s]
        nodes.append({"id": f"S·{s}", "name": s, "category": 0, "value": n,
                      "x": x, "y": yv, "symbolSize": size(n, max(sec_n.values()), 14, 44)})

    lmax = max([*sc_links.values(), *cp_links.values()], default=1)

    def edge(a, b, n):
        return {"source": a, "target": b, "value": n,
                "lineStyle": {"width": round(0.5 + 2.6 * (n / lmax) ** 0.5, 2),
                              "opacity": round(0.25 + 0.45 * (n / lmax) ** 0.5, 2)}}

    edges = ([edge(f"S·{s}", f"C·{c}", n) for (s, c), n in sc_links.most_common()]
             + [edge(f"C·{c}", f"P·{p}", n) for (c, p), n in cp_links.most_common()])

    top_pair, top_pair_n = cp_links.most_common(1)[0] if cp_links else (("—", "—"), 0)

    graph = {"nodes": nodes, "links": edges,
             "categories": [{"name": "Sector"}, {"name": "Food category"}, {"name": "Pathogen"}]}

    lib = LIB.read_text(encoding="utf-8").replace("</script>", "<\\/script>")
    fonts = (VENDOR / "fonts_inline.css").read_text(encoding="utf-8")
    logo = ("data:image/jpeg;base64," +
            base64.b64encode(LOGO.read_bytes()).decode("ascii")) if LOGO.exists() else ""

    html = (TEMPLATE
            .replace("__GRAPH__", json.dumps(graph, ensure_ascii=False))
            .replace("__POS__", f"{positives:,}")
            .replace("__NSEC__", str(len(sec_n)))
            .replace("__NCAT__", str(len(cat_n)))
            .replace("__NORG__", str(len(org_n)))
            .replace("__TOPPAIR__", f"{top_pair[0]} × {top_pair[1]}")
            .replace("__TOPPAIR_N__", f"{top_pair_n:,}")
            .replace("__FONTS__", f"<style>{fonts}</style>")
            .replace("__LIB__", f"<script>{lib}</script>")
            .replace("__LOGO__", logo)
            .replace("__STAMP__", datetime.now().strftime("%d %b %Y · %H:%M")))
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT}")
    print(f"  positives={positives}; sectors={len(sec_n)}; categories={len(cat_n)}; "
          f"pathogens={len(org_n)}; edges={len(edges)}; lib={'yes' if lib else 'MISSING'}")


TEMPLATE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>أمانة منطقة الرياض · Culture Constellation — Microbiology (ECharts graph)</title>
__FONTS__
__LIB__
<style>
:root{
  /* Riyadh Region Municipality brand kit (Bran-name.pdf, re-sampled from the
     carved pages 2026-08-30): green #0f6a47 · sage #649489 · light blue
     #70a5d9 · navy #23315f · purple #431a44. The kit is a cool palette —
     no orange/gold exists in any brand graphic. */
  --green:#0f6a47; --green-2:#014d34; --green-tint:#e2efea; --green-line:#b5d2c6;
  --peri:#70a5d9; --peri-2:#3e6d9e; --navy:#23315f; --purple:#431a44;
  --white:#f7f8f5; --field:#e7e8e0; --panel:#fbfcfa; --panel-2:#f4f6f1;
  --ink:#1b2320; --muted:#6a736d; --hair:#d5dbd2; --accent:#5a275e;
  --c0:#0f6a47; --c1:#649489; --c2:#5a275e; --c3:#70a5d9; --c4:#23315f;
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--field);color:var(--ink);
  font-family:'IBM Plex Sans Arabic','Space Grotesk',system-ui,sans-serif;font-size:14px;-webkit-font-smoothing:antialiased}
body{min-height:100vh;background-image:radial-gradient(120% 80% at 50% -10%,#eef1ea,var(--field) 58%)}
.wrap{max-width:1320px;margin:0 auto;padding:0 26px 48px}
header.mast{display:flex;align-items:center;gap:18px;padding:20px 2px 16px;border-bottom:2px solid var(--green);position:relative}
header.mast::after{content:"";position:absolute;left:0;bottom:-2px;width:130px;height:2px;background:linear-gradient(90deg,var(--accent),transparent)}
.mast .emblem{width:66px;height:66px;border-radius:50%;flex:0 0 auto;background:#fff center/90% no-repeat;box-shadow:0 3px 10px -4px rgba(0,60,40,.4),inset 0 0 0 1px var(--green-line)}
.mast .tblock{display:flex;flex-direction:column;gap:2px;min-width:0}
.mast .ar{font-family:'Tajawal','IBM Plex Sans Arabic',sans-serif;font-weight:700;font-size:20px;color:var(--green);direction:rtl;line-height:1.15}
.mast .en{font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:12px;letter-spacing:2.5px;text-transform:uppercase;color:var(--ink)}
.mast .tag{font-family:'IBM Plex Mono',monospace;font-size:10.5px;color:var(--muted);letter-spacing:1px;margin-inline-start:auto;text-align:end;line-height:1.5}
.pkg{display:inline-flex;align-items:center;gap:6px;background:var(--panel);border:1px solid var(--hair);border-radius:999px;padding:3px 10px;font-family:'IBM Plex Mono',monospace;font-size:10.5px;color:var(--peri-2)}
.pkg b{color:var(--ink)}
.lede{font-family:'Space Grotesk',sans-serif;font-size:20px;font-weight:500;line-height:1.35;max-width:62ch;margin:20px 2px 4px;letter-spacing:-.2px}
.lede b{color:var(--green)} .lede .r{color:var(--c2)}
.sub{color:var(--muted);font-size:12.5px;margin:0 2px 6px;max-width:64ch}
.sub .ar{font-family:'Tajawal',sans-serif;direction:rtl;unicode-bidi:isolate}
.statline{display:flex;gap:8px 22px;flex-wrap:wrap;align-items:center;margin:10px 2px 14px;
  padding:9px 14px;background:var(--panel);border:1px solid var(--hair);border-radius:12px;
  font-size:12.5px;color:var(--muted)}
.statline .st b{color:var(--green-2);font-family:'IBM Plex Mono',monospace;font-weight:600}
.statline .st.hot b{color:var(--c2)}
.statline .st.ar{font-family:'Tajawal',sans-serif;direction:rtl;margin-inline-start:auto}
.web-card{position:relative;padding:14px;border-radius:18px;border:1px solid var(--hair);
  background:radial-gradient(circle at 50% 46%,#fbfdfb 0%,#eef2ec 62%,#e2e8e0 100%)}
.web-cap{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:2px 6px 10px;flex-wrap:wrap}
.web-cap .hint{font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--muted);letter-spacing:.3px}
.web-cap .hint .ar{font-family:'Tajawal',sans-serif;direction:rtl}
#web{width:100%;height:780px}
footer{margin-top:24px;display:flex;gap:16px;align-items:center;color:var(--muted);font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.4px;flex-wrap:wrap;border-top:1px solid var(--hair);padding-top:14px}
footer a{color:var(--peri-2)}
.footer-note .ar{font-family:'Tajawal',sans-serif;direction:rtl}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
</style></head>
<body><div class="wrap">
<header class="mast">
  <div class="emblem" style="background-image:url('__LOGO__')"></div>
  <div class="tblock">
    <span class="ar">أمانة منطقة الرياض · مختبر الأحياء الدقيقة</span>
    <span class="en">Culture Constellation — Microbiology</span>
  </div>
  <span class="tag"><span class="pkg">rendered with <b>ECharts 6</b> · Apache</span><br>RIYADH MUNICIPALITY · R&amp;D</span>
</header>

<div class="lede">The same <span class="r">__POS__</span> pathogen-positive samples, laid out as a dependency sky: <b>sector</b> on the outer ring, <b>food category</b> in the middle, <b>pathogen</b> at the core.</div>
<div class="sub">Fixed-coordinate graph (Apache <b>ECharts 6</b>, layout none — the npm-dependency style). Node size = positive samples, edge width = shared detections. Hover a node to light up its neighbourhood; drag empty space to pan, scroll to zoom, and use the thumbnail to navigate. <span class="ar">كوكبة الموجبات الممرضة — القطاع ↔ الفئة ↔ الممراض.</span></div>

<div class="statline">
  <span class="st hot">Pathogen-positive <b>__POS__</b> samples</span>
  <span class="st">Sectors <b>__NSEC__</b></span>
  <span class="st">Food categories <b>__NCAT__</b></span>
  <span class="st">Pathogens <b>__NORG__</b></span>
  <span class="st hot">Strongest link <b><bdi>__TOPPAIR__</bdi></b> (__TOPPAIR_N__)</span>
  <span class="st ar">كوكبة الموجبات · ٢٠٢٤–٢٠٢٥</span>
</div>

<div class="web-card">
  <div class="web-cap">
    <span class="hint">positive samples only · sector ↔ category ↔ pathogen <span class="ar">القطاع ↔ الفئة الغذائية ↔ الممراض</span></span>
  </div>
  <div id="web"></div>
</div>

<footer>
  <span>__STAMP__</span>
  <span class="footer-note">أمانة منطقة الرياض — <span class="ar">البحث والتطوير</span></span>
  <span style="margin-inline-start:auto"><a href="../index.html">← Microbiology portal</a></span>
</footer>
</div>

<script>
const GRAPH = __GRAPH__;
const KIND = ['sector', 'food category', 'pathogen'];
const chart = echarts.init(document.getElementById('web'));
chart.setOption({
  // brand kit: sector = navy, category = green, pathogen = bright purple (2026-08-31)
  color: ['#23315f', '#0f6a47', '#5a275e'],
  tooltip: {
    backgroundColor: 'rgba(27,35,32,.94)', borderWidth: 0,
    textStyle: {color: '#f4f6f1', fontSize: 12.5, fontFamily: "'IBM Plex Sans Arabic',sans-serif"},
    formatter(p) {
      if (p.dataType === 'edge')
        return `<b>${p.data.source.slice(2)}</b> × <b>${p.data.target.slice(2)}</b><br>${p.data.value.toLocaleString()} positive detections`;
      return `<b>${p.name}</b><br>${p.value.toLocaleString()} positive samples · ${KIND[p.data.category]}`;
    }
  },
  legend: [{
    data: GRAPH.categories.map(c => c.name),
    top: 0, right: 4, itemWidth: 14, itemHeight: 14,
    textStyle: {color: '#6a736d', fontFamily: "'Space Grotesk',sans-serif", fontSize: 12}
  }],
  animationDurationUpdate: 1500,
  animationEasingUpdate: 'quinticInOut',
  series: [{
    name: 'Positive constellation',
    type: 'graph',
    layout: 'none',           // ring coordinates precomputed in the builder
    data: GRAPH.nodes,
    edges: GRAPH.links,
    categories: GRAPH.categories,
    roam: true,
    roamTrigger: 'global',
    zoom: 0.92,
    label: {
      show: true, fontSize: 11, color: '#1b2320',
      fontFamily: "'IBM Plex Sans Arabic','Space Grotesk',sans-serif",
      // label side follows the node's ring position so text never crosses the graph
      formatter: p => p.name.length > 26 ? p.name.slice(0, 24) + '…' : p.name,
      position: 'inside'
    },
    itemStyle: {borderColor: '#fbfdfa', borderWidth: 1.5},
    lineStyle: {color: 'source', curveness: 0.3},
    emphasis: {focus: 'adjacency', label: {fontWeight: 700}},
    labelLayout: p => ({x: p.rect.x + p.rect.width / 2 + (GRAPH.nodes[p.dataIndex].x >= 0 ? 1 : -1) * (GRAPH.nodes[p.dataIndex].symbolSize / 2 + 6),
                        y: p.rect.y + p.rect.height / 2,
                        align: GRAPH.nodes[p.dataIndex].x >= 0 ? 'left' : 'right',
                        verticalAlign: 'middle'})
  }],
  thumbnail: {
    width: '17%', height: '17%', right: 12, bottom: 12,
    windowStyle: {color: 'rgba(112,165,217,0.30)', borderColor: 'rgba(35,49,95,0.65)', opacity: 1}
  }
});
window.addEventListener('resize', () => chart.resize());
</script>
</body></html>"""


if __name__ == "__main__":
    build()
