"""Build retrieved-data/explorer.html — a self-contained page to EXPLORE and
EVALUATE the unified historical+live archive (2018-2026) before any adjustment
or merge-to-live. Reads only retrieved-data/ outputs; writes nothing else.

Run: microbiology/.venv/bin/python retrieved-data/scripts/build_explorer.py
"""
from __future__ import annotations
import json
import re
from pathlib import Path
import pandas as pd

OUT = Path(__file__).resolve().parents[1]           # retrieved-data/
DATA = OUT / "data"
SUMMARY = OUT / "conflicts" / "conflicts_summary.json"
UPGRADE = OUT / "upgrade_summary.json"
HTML = OUT / "explorer.html"

PAL = """:root{--green:#0f6a47;--green-2:#014d34;--peri:#3e6d9e;--gold:#5a275e;
--field:#e7e8e0;--panel:#fbfcfa;--panel-2:#f4f6f1;--ink:#1b2320;--muted:#6a736d;--hair:#d5dbd2}"""


def _micro_rows():
    rows = []
    for p in sorted(DATA.glob("micro/micro_*.parquet")):
        y = int(re.search(r"(\d{4})", p.name).group(1))
        df = pd.read_parquet(p)
        src = sorted(set(str(x) for x in df.get("source", pd.Series(dtype=str)).dropna())) or ["?"]
        cov = (df["gso_code_canonical"].notna().mean() * 100) if "gso_code_canonical" in df else 0.0
        conf = int(df["has_conflict"].fillna(False).sum()) if "has_conflict" in df else 0
        rows.append({"year": y, "n": len(df), "source": "/".join(src),
                     "gso": round(cov, 1), "conflicts": conf})
    return rows


def _chem_rows():
    agg = {}
    for p in sorted(DATA.glob("chem/chem_*.parquet")):
        m = re.match(r"chem_(.+)_(\d{4})", p.stem)
        sec, y = m.group(1), int(m.group(2))
        df = pd.read_parquet(p)
        src = sorted(set(str(x) for x in df.get("source", pd.Series(dtype=str)).dropna())) or ["?"]
        conf = int(df["has_conflict"].fillna(False).sum()) if "has_conflict" in df else 0
        a = agg.setdefault(y, {"year": y, "n": 0, "sources": set(), "conflicts": 0, "sections": set()})
        a["n"] += len(df); a["sources"].update(src); a["conflicts"] += conf; a["sections"].add(sec)
    out = []
    for y in sorted(agg):
        a = agg[y]
        out.append({"year": y, "n": a["n"], "source": "/".join(sorted(a["sources"])),
                    "conflicts": a["conflicts"], "n_sections": len(a["sections"])})
    return out


def _tiles(micro, chem, summ):
    tot = sum(r["n"] for r in micro) + sum(r["n"] for r in chem)
    yrs = sorted({r["year"] for r in micro} | {r["year"] for r in chem})
    conf_cats = ("value_conflict", "recovered_no_verdict")
    mc = sum(n for yr in summ.get("micro", {}).values() for c, n in yr.items() if c in conf_cats)
    cc = sum(n for sec in summ.get("chem", {}).values() for yr in sec.values()
             for c, n in yr.items() if c in conf_cats)
    return [("Samples (2018–2026)", f"{tot:,}", "micro + chem, recovered + live"),
            ("Years covered", f"{yrs[0]}–{yrs[-1]}", "2022 absent · 2021 sparse"),
            ("Micro samples", f"{sum(r['n'] for r in micro):,}", "7 year-files"),
            ("Chem samples", f"{sum(r['n'] for r in chem):,}", "8 sections"),
            ("Conflict rows", f"{mc + cc:,}", "recovered-vs-live 2024/25")]


def _row_table(rows, cols):
    head = "".join(f"<th>{c[1]}</th>" for c in cols)
    body = ""
    for r in rows:
        body += "<tr>" + "".join(
            f'<td class="{"src-rec" if c[0]=="source" and "recovered" in str(r[c[0]]) else ""}">{r[c[0]]}</td>'
            for c in cols) + "</tr>"
    return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def _conflict_table(summ):
    rows = ""
    for sec in sorted(summ.get("chem", {})):
        for y in sorted(summ["chem"][sec]):
            d = summ["chem"][sec][y]
            vc, nv = d.get("value_conflict", 0), d.get("recovered_no_verdict", 0)
            if vc == 0 and nv == 0:
                continue
            rows += (f'<tr><td>chem · {sec}</td><td>{y}</td>'
                     f'<td class="vc">{vc}</td><td class="nv">{nv}</td>'
                     f'<td>{d.get("agree",0)}</td></tr>')
    for y in sorted(summ.get("micro", {})):
        d = summ["micro"][y]
        rows += (f'<tr><td>micro</td><td>{y}</td>'
                 f'<td class="vc">{d.get("value_conflict",0)}</td>'
                 f'<td class="nv">{d.get("recovered_no_verdict",0)}</td>'
                 f'<td>{d.get("agree",0)}</td></tr>')
    return (f'<table><thead><tr><th>Lab · section</th><th>Year</th>'
            f'<th>Value conflict</th><th>No verdict (VR2)</th><th>Agree</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>')


def _note() -> str:
    """Status note, driven by upgrade_summary.json so the numbers can't go stale.
    Before the lift runs: describe it as pending. After: show achieved coverage."""
    if UPGRADE.exists():
        up = json.loads(UPGRADE.read_text()).get("micro", {})
        spans = ", ".join(
            f'{y} {round(d["gso_before"]*100)}%&rarr;{round(d["gso_after"]*100)}%'
            for y, d in sorted(up.items()))
        return (
            '<div class="note"><b>Historical GSO lift &mdash; applied (aside, live untouched):</b> '
            'the learned 2024 name-map was run additively over the recovered micro years '
            '(every code the recovery already had is preserved; only uncoded rows were filled, '
            'and nothing is guessed): ' + spans + '. Names the map cannot resolve are listed in '
            '<code>gaps/gso_uncoded.csv</code> for user-supplied overrides. <b>Still pending:</b> '
            'chem <b>no-verdict</b> rows need per-test limit tables to settle <code>is_valid</code>. '
            'All changes land only in this archive.</div>')
    return (
        '<div class="note"><b>What to evaluate &amp; adjust (historical-upgrade, queued):</b> '
        'historical GSO coverage is low (~17%); the learned-map pass is designed to lift it '
        'additively. Chem <b>no-verdict</b> rows need per-test limit tables to settle '
        '<code>is_valid</code>. None of this touches the live dashboards.</div>')


def build() -> Path:
    summ = json.loads(SUMMARY.read_text()) if SUMMARY.exists() else {"micro": {}, "chem": {}}
    micro, chem = _micro_rows(), _chem_rows()
    tiles = "".join(f'<div class="tile"><span class="t-n">{v}</span>'
                    f'<span class="t-l">{lb}</span><span class="t-s">{s}</span></div>'
                    for lb, v, s in _tiles(micro, chem, summ))
    micro_tbl = _row_table(micro, [("year", "Year"), ("source", "Source"),
                                    ("n", "Samples"), ("gso", "GSO %"), ("conflicts", "Conflict rows")])
    chem_tbl = _row_table(chem, [("year", "Year"), ("source", "Source"),
                                  ("n", "Samples"), ("n_sections", "Sections"), ("conflicts", "Conflict rows")])
    html = TEMPLATE.replace("__PAL__", PAL).replace("__TILES__", tiles) \
        .replace("__MICRO__", micro_tbl).replace("__CHEM__", chem_tbl) \
        .replace("__CONFLICTS__", _conflict_table(summ)).replace("__NOTE__", _note())
    HTML.write_text(html, encoding="utf-8")
    print(f"wrote {HTML}  ({HTML.stat().st_size/1024:.0f} KB)")
    return HTML


TEMPLATE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Historical · Retrieved Data — explore &amp; evaluate</title>
<style>__PAL__
*{box-sizing:border-box}body{margin:0;background:var(--field);color:var(--ink);
font-family:'Space Grotesk',system-ui,-apple-system,'Segoe UI',sans-serif;
background-image:radial-gradient(120% 80% at 50% -10%,#eef1ea,var(--field) 58%);padding:0 0 60px}
.wrap{max-width:1040px;margin:0 auto;padding:0 24px}
header{padding:46px 2px 8px}.kick{font-family:'IBM Plex Mono',monospace;font-size:10.5px;
letter-spacing:2px;text-transform:uppercase;color:var(--gold);font-weight:600}
h1{font-weight:700;font-size:clamp(28px,6vw,42px);letter-spacing:-1.3px;margin:6px 0 4px}
.sub{color:var(--muted);font-size:14px;max-width:70ch;line-height:1.5}
.crumb{margin:26px 2px 0;font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--muted)}
.crumb a{color:var(--green);font-weight:600;text-decoration:none}.crumb a:hover{text-decoration:underline}
.tiles{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin-top:22px}
@media(max-width:820px){.tiles{grid-template-columns:repeat(2,1fr)}}
.tile{background:var(--panel);border:1px solid var(--hair);border-radius:15px;padding:16px;
display:flex;flex-direction:column;gap:3px;position:relative;overflow:hidden}
.tile::before{content:"";position:absolute;inset:0 auto 0 0;width:3px;background:var(--green);opacity:.7}
.t-n{font-family:'IBM Plex Mono',monospace;font-weight:500;font-size:24px;letter-spacing:-1px}
.t-l{font-weight:600;font-size:12.5px;margin-top:3px}.t-s{font-size:10.5px;color:var(--muted);font-family:'IBM Plex Mono',monospace}
h2{font-size:13px;letter-spacing:1px;text-transform:uppercase;color:var(--gold);margin:40px 0 0}
.sh{font-size:12px;color:var(--muted);margin:2px 0 10px}
table{width:100%;border-collapse:collapse;font-size:13px;background:var(--panel);
border:1px solid var(--hair);border-radius:12px;overflow:hidden;margin-top:6px}
th{text-align:left;padding:10px 13px;background:var(--panel-2);color:var(--muted);
font-family:'IBM Plex Mono',monospace;font-size:10.5px;letter-spacing:.6px;text-transform:uppercase}
td{padding:9px 13px;border-top:1px solid var(--panel-2);font-variant-numeric:tabular-nums}
td.src-rec{color:var(--gold);font-weight:600}td.vc{color:#9a2f1c;font-weight:600}td.nv{color:var(--peri);font-weight:600}
.note{background:var(--panel);border:1px solid var(--hair);border-left:3px solid var(--gold);
border-radius:12px;padding:15px 17px;margin-top:14px;font-size:13px;line-height:1.55}
.note b{color:var(--ink)}
footer{margin-top:44px;color:var(--muted);font-family:'IBM Plex Mono',monospace;font-size:11px;text-align:center}
</style></head><body><div class="wrap">
<nav class="crumb"><a href="/">← R&amp;D hub</a> / Historical · Retrieved Data</nav>
<header><div class="kick">Retrieved archive · aside from live</div>
<h1>Historical · Retrieved Data</h1>
<p class="sub">Unified 2018–2026 archive (recovered historical + live), kept separate from the live
dashboards for exploration, evaluation, and adjustment before any merge. Conflicts are recovered-vs-live
disagreements on the overlap years 2024/2025.</p></header>
<div class="tiles">__TILES__</div>
<h2>Microbiology — samples by year</h2><div class="sh">source, count, GSO coverage, conflict-flagged rows</div>__MICRO__
<h2>Chemistry — samples by year</h2><div class="sh">aggregated across 8 sections</div>__CHEM__
<h2>Recovered-vs-live conflicts (2024/2025)</h2>
<div class="sh">value conflict = both have a verdict and disagree · no-verdict (VR2) = recovered has no DB verdict</div>__CONFLICTS__
__NOTE__
<footer>أمانة منطقة الرياض · البحث والتطوير — retrieved-data explorer · regenerate with build_explorer.py</footer>
</div></body></html>"""


if __name__ == "__main__":
    build()
