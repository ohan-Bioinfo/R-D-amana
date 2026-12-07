"""Microbiology POSITIVE network — a bipartite circular graph (ECharts) of the
pathogen-positive samples only: food category <-> pathogen, one edge per
(detection) pair, weighted by how many positive samples carried it.

Same cleaned parquet inputs and helpers as the sunburst builder. Self-contained
output (ECharts + fonts + emblem inlined — no CDN at view time).

Run:  microbiology/.venv/bin/python microbiology/scripts/build_micro_network.py
Out:  microbiology/reports/microbiology_network.html
Package: ECharts 5 — https://echarts.apache.org
"""
from __future__ import annotations
import base64
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
import pandas as pd

from build_classification_table import classify, _val  # noqa: F401  (_val kept for parity)
from build_dashboard_combined import normalize_organism, load_test_classification

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor"
OUT = ROOT / "reports" / "microbiology_network.html"
LOGO = ROOT / "assets" / "riyadh_emblem.jpg"
LIB = VENDOR / "echarts-5.5.1.min.js"


def build():
    tc = load_test_classification()
    pathogen_set = {normalize_organism(t) for t in tc["pathogen"]}

    cat_n: Counter = Counter()          # positive samples per category
    org_n: Counter = Counter()          # positive detections per pathogen
    links: Counter = Counter()          # (category, pathogen) -> detections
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
            cat = classify(r)[0]
            cat_n[cat] += 1
            for p in paths:
                org_n[p] += 1
                links[(cat, p)] += 1

    # graph payload — node size scales with sqrt(count) so the big hubs don't
    # swallow the circle; edges keep their raw count for the tooltip
    cmax = max(cat_n.values(), default=1)
    omax = max(org_n.values(), default=1)
    lmax = max(links.values(), default=1)

    def size(n, mx, lo, hi):
        return round(lo + (hi - lo) * (n / mx) ** 0.5, 1)

    nodes = (
        [{"id": f"C·{c}", "name": c, "category": 0, "value": n,
          "symbolSize": size(n, cmax, 14, 46)} for c, n in cat_n.most_common()]
        + [{"id": f"P·{p}", "name": p, "category": 1, "value": n,
            "symbolSize": size(n, omax, 14, 40)} for p, n in org_n.most_common()]
    )
    edges = [{"source": f"C·{c}", "target": f"P·{p}", "value": n,
              "lineStyle": {"width": round(0.8 + 4.2 * (n / lmax) ** 0.5, 2),
                            "opacity": round(0.25 + 0.55 * (n / lmax) ** 0.5, 2)}}
             for (c, p), n in links.most_common()]

    top_pair, top_pair_n = links.most_common(1)[0] if links else (("—", "—"), 0)

    graph = {"nodes": nodes, "links": edges,
             "categories": [{"name": "Food category"}, {"name": "Pathogen"}]}

    lib = LIB.read_text(encoding="utf-8").replace("</script>", "<\\/script>")
    fonts = (VENDOR / "fonts_inline.css").read_text(encoding="utf-8")
    logo = ("data:image/jpeg;base64," +
            base64.b64encode(LOGO.read_bytes()).decode("ascii")) if LOGO.exists() else ""

    html = (TEMPLATE
            .replace("__GRAPH__", json.dumps(graph, ensure_ascii=False))
            .replace("__POS__", f"{positives:,}")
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
    print(f"  positives={positives}; categories={len(cat_n)}; pathogens={len(org_n)}; "
          f"edges={len(edges)}; top={top_pair[0]}×{top_pair[1]} n={top_pair_n}; "
          f"lib={'yes' if lib else 'MISSING'}; logo={'yes' if logo else 'MISSING'}")


TEMPLATE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>أمانة منطقة الرياض · Culture Web — Microbiology (ECharts network)</title>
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
#web{width:100%;height:760px}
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
    <span class="en">Culture Web — Microbiology</span>
  </div>
  <span class="tag"><span class="pkg">rendered with <b>ECharts</b> · Apache</span><br>RIYADH MUNICIPALITY · R&amp;D</span>
</header>

<div class="lede">Only the <span class="r">pathogen-positive</span> samples — <b>__POS__</b> of them — wired into one web: which <b>food category</b> grows which <b>pathogen</b>, and how often.</div>
<div class="sub">Bipartite circular network (Apache <b>ECharts</b>, graph series). Green nodes are food categories, purple nodes are pathogens; node size = positive samples, edge width = shared detections. Drag to rearrange, scroll to zoom, hover an edge for the count. <span class="ar">شبكة العينات الموجبة للممراضات — اسحب للتحريك ومرّر للتكبير.</span></div>

<div class="statline">
  <span class="st hot">Pathogen-positive <b>__POS__</b> samples</span>
  <span class="st">Food categories <b>__NCAT__</b></span>
  <span class="st">Pathogens <b>__NORG__</b></span>
  <span class="st hot">Strongest link <b><bdi>__TOPPAIR__</bdi></b> (__TOPPAIR_N__)</span>
  <span class="st ar">شبكة الموجبات الممرضة · ٢٠٢٤–٢٠٢٥</span>
</div>

<div class="web-card">
  <div class="web-cap">
    <span class="hint">positive samples only · category ↔ pathogen <span class="ar">الفئة الغذائية ↔ الممراض</span></span>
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
const chart = echarts.init(document.getElementById('web'));
chart.setOption({
  // brand kit: category = green, pathogen = bright purple (2026-08-31)
  color: ['#0f6a47', '#5a275e'],
  tooltip: {
    backgroundColor: 'rgba(27,35,32,.94)', borderWidth: 0,
    textStyle: {color: '#f4f6f1', fontSize: 12.5, fontFamily: "'IBM Plex Sans Arabic',sans-serif"},
    formatter(p) {
      if (p.dataType === 'edge')
        return `<b>${p.data.source.slice(2)}</b> × <b>${p.data.target.slice(2)}</b><br>${p.data.value.toLocaleString()} positive detections`;
      const kind = p.data.category === 0 ? 'food category' : 'pathogen';
      return `<b>${p.name}</b><br>${p.value.toLocaleString()} positive samples · ${kind}`;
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
    name: 'Positive web',
    type: 'graph',
    layout: 'circular',
    left: '11%', right: '9%', top: '8%', bottom: '19%',  // keep rotated labels inside the card
    circular: {rotateLabel: true},
    data: GRAPH.nodes,
    links: GRAPH.links,
    categories: GRAPH.categories,
    roam: true,
    scaleLimit: {min: 0.5, max: 4},
    label: {
      show: true, position: 'right',
      // long category names would overflow the card — truncate the label only,
      // the tooltip still carries the full name (2026-08-31)
      formatter: p => p.name.length > 26 ? p.name.slice(0, 24) + '…' : p.name,
      color: '#1b2320', fontSize: 11.5,
      fontFamily: "'IBM Plex Sans Arabic','Space Grotesk',sans-serif"
    },
    itemStyle: {borderColor: '#fbfdfa', borderWidth: 1.5},
    lineStyle: {color: 'source', curveness: 0.28},
    emphasis: {focus: 'adjacency', lineStyle: {opacity: 0.9},
               label: {fontWeight: 700}}
  }]
});
window.addEventListener('resize', () => chart.resize());
</script>
</body></html>"""


if __name__ == "__main__":
    build()
