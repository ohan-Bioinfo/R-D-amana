"""Build the R&D landing page (index.html) — the hub linking both labs'
deliverables. Riyadh-emblem branded, bilingual, self-contained (emblem + fonts
inlined so it matches the dashboards/sunbursts exactly and opens offline).

Run:  microbiology/.venv/bin/python build_landing.py
Out:  index.html   (open in a browser; links are relative to the repo root)
"""
from __future__ import annotations
import base64
import json
import math
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FONTS = ROOT / "departments" / "microbiology" / "vendor" / "fonts_inline.css"
LOGO = ROOT / "departments" / "microbiology" / "assets" / "riyadh_emblem.jpg"
OUT = ROOT / "index.html"
GENOME_DATA = ROOT / "departments" / "genome" / "data" / "genome_run1.json"

# Per-genus colours drawn from the dashboard palette, used in the donut,
# legend, AMR bars and isolate ledger so a species reads the same everywhere.
GENUS_COLOR = {
    "ecoli": "#0f6a47", "pseudo": "#3e6d9e", "salmonella": "#5a275e",
    "cronobacter": "#649489", "other": "#b0862e",
}


def _load_genome_data() -> dict:
    """Read the committed WGS Run-1 snapshot (built by
    genome/scripts/build_genome_data.py). Falls back to an empty shape so the
    landing build never fails on a machine without the snapshot."""
    try:
        return json.loads(GENOME_DATA.read_text(encoding="utf-8"))
    except Exception:
        return {"run_label": "Run 1", "status": "pending", "n_samples": 0,
                "n_species": 0, "n_st_assigned": 0, "n_amr_total": 0,
                "median_n50": None, "species": [], "samples": [],
                "stages": [], "databases": []}


def _fmt_bp(n) -> str:
    if not n:
        return "—"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f} Mb"
    if n >= 1_000:
        return f"{n / 1_000:.0f} kb"
    return str(n)


def _g_tiles(d: dict) -> str:
    tiles = [
        ("Isolates sequenced", str(d["n_samples"]), "paired-end · Run 1"),
        ("Species identified", str(d["n_species"]), "MLST + Kraken2"),
        ("MLST STs assigned", f'{d["n_st_assigned"]}/{d["n_samples"]}', "PubMLST schemes"),
        ("AMR genes flagged", str(d["n_amr_total"]), "AMRFinderPlus"),
        ("Median assembly N50", _fmt_bp(d["median_n50"]), "QUAST"),
    ]
    return "\n".join(
        f'<div class="tile"><span class="t-n">{v}</span>'
        f'<span class="t-l">{lb}</span><span class="t-s">{s}</span></div>'
        for lb, v, s in tiles)


def _g_donut(d: dict, size: int = 176, stroke: int = 28) -> str:
    species = d["species"]
    total = sum(s["count"] for s in species) or 1
    r = (size - stroke) / 2
    cx = cy = size / 2
    circ = 2 * math.pi * r
    segs, off = [], 0.0
    for s in species:
        seg = (s["count"] / total) * circ
        col = GENUS_COLOR.get(s["genus"], GENUS_COLOR["other"])
        segs.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r:.2f}" fill="none" stroke="{col}" '
            f'stroke-width="{stroke}" stroke-dasharray="{seg:.2f} {circ - seg:.2f}" '
            f'stroke-dashoffset="{-off:.2f}" transform="rotate(-90 {cx} {cy})"/>')
        off += seg
    inner = (f'<text x="{cx}" y="{cy - 3}" text-anchor="middle" class="d-num">{d["n_samples"]}</text>'
             f'<text x="{cx}" y="{cy + 16}" text-anchor="middle" class="d-lab">isolates</text>')
    return (f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" class="donut" '
            f'role="img" aria-label="Species composition">'
            f'<circle cx="{cx}" cy="{cy}" r="{r:.2f}" fill="none" stroke="var(--panel-2)" '
            f'stroke-width="{stroke}"/>{"".join(segs)}{inner}</svg>')


def _g_legend(d: dict) -> str:
    total = sum(s["count"] for s in d["species"]) or 1
    out = []
    for s in d["species"]:
        col = GENUS_COLOR.get(s["genus"], GENUS_COLOR["other"])
        pct = round(100 * s["count"] / total)
        out.append(
            f'<div class="leg"><span class="dot" style="background:{col}"></span>'
            f'<span class="l-name"><i>{s["short"]}</i></span>'
            f'<span class="l-n">{s["count"]} · {pct}%</span></div>')
    return "\n".join(out)


def _g_amrbars(d: dict) -> str:
    samples = sorted(d["samples"], key=lambda s: -s["amr"])
    mx = max((s["amr"] for s in samples), default=1) or 1
    out = []
    for s in samples:
        col = GENUS_COLOR.get(s["genus"], GENUS_COLOR["other"])
        w = round(100 * s["amr"] / mx)
        out.append(
            f'<div class="bar-row"><span class="b-lab">{s["isolate"]} '
            f'<i>{s["short"]}</i></span><span class="b-track">'
            f'<span class="b-fill" style="width:{w}%;background:{col}"></span></span>'
            f'<span class="b-val">{s["amr"]}</span></div>')
    return "\n".join(out)


def _g_pipe(d: dict) -> str:
    out = []
    for i, st in enumerate(d["stages"]):
        out.append(
            f'<div class="pipe-node"><div class="icon-wrap">{st["icon"]}'
            f'<span class="done">✓</span></div>'
            f'<div class="label">{st["label"]}</div></div>')
        if i < len(d["stages"]) - 1:
            out.append('<div class="pipe-edge"></div>')
    return "".join(out)


def _g_dbrows(d: dict) -> str:
    return "\n".join(
        f'<div class="db"><span class="db-n">{db["name"]}</span>'
        f'<span class="db-d">{db["detail"]}</span>'
        f'<span class="db-r">{db["role"]}</span></div>'
        for db in d["databases"])


def _g_isorows(d: dict) -> str:
    out = []
    for s in d["samples"]:
        col = GENUS_COLOR.get(s["genus"], GENUS_COLOR["other"])
        st = s["st"] if s["st_assigned"] else "novel / —"
        gc = f'{s["gc"]}' if s["gc"] is not None else "—"
        out.append(
            f'<tr><td class="c-iso">{s["isolate"]}</td>'
            f'<td><span class="sp-dot" style="background:{col}"></span><i>{s["short"]}</i></td>'
            f'<td class="c-mono">{st}</td>'
            f'<td class="c-mono">{_fmt_bp(s["total_len"])}</td>'
            f'<td class="c-mono">{_fmt_bp(s["n50"])}</td>'
            f'<td class="c-mono">{s["contigs"] or "—"}</td>'
            f'<td class="c-mono">{gc}</td>'
            f'<td class="c-amr">{s["amr"]}</td></tr>')
    return "\n".join(out)


# ── wet-lab DNA QC ───────────────────────────────────────────────────────────
PURITY_IDEAL = {"r260_280": (1.8, 2.0), "r260_230": (2.0, 2.2)}


def _wl_cell(val, key: str) -> str:
    """Value + green/amber purity dot against the Nanodrop ideal window."""
    if val is None:
        return "—"
    lo, hi = PURITY_IDEAL[key]
    cls = "ok" if lo <= val <= hi else "warn"
    return f'<span class="pd {cls}"></span>{val}'


def _g_wl_tiles(d: dict) -> str:
    wl = d.get("wetlab", {})
    n = d["n_samples"]
    tiles = [
        ("DNA extracted", f'{wl.get("n_dna_qc", 0)}/{n}', "Nanodrop QC"),
        ("Libraries prepped", f'{wl.get("n_libraries", 0)}/{n}', "sequencing-ready"),
        ("Median 260/280", str(wl.get("median_260_280", "—")), "protein purity"),
        ("Median library size", f'{int(wl["median_lib_size"])} bp' if wl.get("median_lib_size") else "—", "Q-sep"),
        ("Bench ↔ WGS", f'{n - wl.get("n_mismatch", 0)}/{n}', "species concordant"),
    ]
    return "\n".join(
        f'<div class="tile"><span class="t-n">{v}</span>'
        f'<span class="t-l">{lb}</span><span class="t-s">{s}</span></div>'
        for lb, v, s in tiles)


def _g_wl_rows(d: dict) -> str:
    out = []
    for s in d["samples"]:
        if s.get("dna_conc") is None:
            continue
        col = GENUS_COLOR.get(s["genus"], GENUS_COLOR["other"])
        if s["bench_wgs_match"] is False:
            badge = '<span class="conc bad">⚠ mismatch</span>'
        elif s["bench_wgs_match"] is True:
            badge = '<span class="conc ok">✓ concordant</span>'
        else:
            badge = '<span class="conc na">—</span>'
        out.append(
            f'<tr><td class="c-iso">{s["isolate"]}</td>'
            f'<td><span class="sp-dot" style="background:{col}"></span>{s["bench_organism"] or "—"}</td>'
            f'<td class="c-mono">{s["dna_conc"]}</td>'
            f'<td class="c-mono">{_wl_cell(s["r260_280"], "r260_280")}</td>'
            f'<td class="c-mono">{_wl_cell(s["r260_230"], "r260_230")}</td>'
            f'<td class="c-mono">{s["lib_conc"] if s["lib_conc"] is not None else "—"}</td>'
            f'<td class="c-mono">{int(s["lib_size"]) if s["lib_size"] is not None else "—"}</td>'
            f'<td>{badge}</td></tr>')
    return "\n".join(out)


def _g_wl_alert(d: dict) -> str:
    wl = d.get("wetlab", {})
    ms = wl.get("mismatches") or []
    if not ms:
        return ""
    items = "; ".join(
        f'isolate <b>{m["isolate"]}</b> — bench <i>{m["bench"]}</i> vs WGS <i>{m["wgs"]}</i>'
        for m in ms)
    return (f'<div class="wl-alert"><span class="wl-ico">⚠</span><div>'
            f'<b>Bench vs WGS species discrepancy</b> — {items}. '
            f'Paired with an oversized assembly, this points to a mixed / contaminated '
            f'culture; recommend re-streaking to a single colony and re-extracting.</div></div>')


def _g_wetlab_section(d: dict) -> str:
    """The whole 'Wet-lab DNA QC' section, or '' if no bench data merged."""
    if not d.get("wetlab", {}).get("present"):
        return ""
    return WETLAB_SECTION.replace("__WL_TILES__", _g_wl_tiles(d)) \
                         .replace("__WL_ALERT__", _g_wl_alert(d)) \
                         .replace("__WL_ROWS__", _g_wl_rows(d))


def _inject(html: str, fonts: str, logo: str, vision: str) -> str:
    return (html
            .replace("__FONTS__", f"<style>{fonts}</style>")
            .replace("__LOGO__", logo)
            .replace("__VISION__", vision)
            .replace("__STAMP__", datetime.now().strftime("%d %b %Y · %H:%M")))


def build():
    fonts = FONTS.read_text(encoding="utf-8") if FONTS.exists() else ""
    logo = ("data:image/jpeg;base64," +
            base64.b64encode(LOGO.read_bytes()).decode("ascii")) if LOGO.exists() else ""
            
    vision_file = ROOT / "assets" / "vision2030.png"
    vision = ("data:image/png;base64," +
              base64.b64encode(vision_file.read_bytes()).decode("ascii")) if vision_file.exists() else ""

    rnd_file = ROOT / "assets" / "rnd_header.jpg"
    rnd_img = ("data:image/jpeg;base64," +
               base64.b64encode(rnd_file.read_bytes()).decode("ascii")) if rnd_file.exists() else ""

    pipeline_img = ("data:image/jpeg;base64," +
                    base64.b64encode((ROOT / "departments/genome/pipeline_3d.jpg").read_bytes()).decode("ascii")) if (ROOT / "departments/genome/pipeline_3d.jpg").exists() else ""

    gdata = _load_genome_data()

    # 1) Root hub (index.html) — the two lab gateways.
    root_html = (TEMPLATE.replace("__RND_HEADER_IMG__", rnd_img)
                 .replace("__G_SAMPLES__", str(gdata["n_samples"])))
    OUT.write_text(_inject(root_html, fonts, logo, vision), encoding="utf-8")
    print(f"wrote {OUT}  ({OUT.stat().st_size/1024:.0f} KB; logo={'yes' if logo else 'MISSING'})")

    # 2) One landing page per lab, sharing the hub's <head> (fonts + CSS).
    head = TEMPLATE.split("</head>", 1)[0] + "</head>"
    for lab in LABS:
        if lab["name"] == "Genome":
            body = (GENOME_BODY
                    .replace("__LOGO__", logo)
                    .replace("__N_SAMPLES__", str(gdata["n_samples"]))
                    .replace("__N_SPECIES__", str(gdata["n_species"]))
                    .replace("__N_ST__", f'{gdata["n_st_assigned"]}/{gdata["n_samples"]}')
                    .replace("__N_AMR__", str(gdata["n_amr_total"]))
                    .replace("__MED_N50__", _fmt_bp(gdata["median_n50"]))
                    .replace("__TILES__", _g_tiles(gdata))
                    .replace("__DONUT__", _g_donut(gdata))
                    .replace("__LEGEND__", _g_legend(gdata))
                    .replace("__AMRBARS__", _g_amrbars(gdata))
                    .replace("__PIPE__", _g_pipe(gdata))
                    .replace("__DBROWS__", _g_dbrows(gdata))
                    .replace("__ISOROWS__", _g_isorows(gdata))
                    .replace("__WETLAB_SECTION__", _g_wetlab_section(gdata)))
            out = ROOT / lab["out"]
            out.parent.mkdir(exist_ok=True)
            out.write_text(_inject(head + body, fonts, logo, vision), encoding="utf-8")
            print(f"wrote {out}  ({out.stat().st_size/1024:.0f} KB)")
            continue
        viz = "\n".join(
            '        <a class="viz" href="{2}">\n'
            '          <span class="v-ico">{0}</span>\n'
            '          <div class="v-txt"><div class="v-lb">{1}</div>'
            '<div class="v-sub">{3}</div></div>\n'
            '        </a>'.format(*v) for v in lab["viz"])
        body = (LAB_BODY
                .replace("__ACCENT__", lab["accent"]).replace("__RING__", lab["ring"])
                .replace("__NAME__", lab["name"]).replace("__AR__", lab["ar"])
                .replace("__STAT_N__", lab["stat_n"]).replace("__STAT_U__", lab["stat_u"])
                .replace("__DESC__", lab["desc"]).replace("__DASH__", lab["dash"])
                .replace("__GSO__", lab["gso"]).replace("__REPORT__", lab["report"])
                .replace("__PEST_PORTAL__", PEST_PORTAL if lab.get("pest") else "")
                .replace("__VIZN__", str(len(lab["viz"]))).replace("__VIZ__", viz))
        out = ROOT / lab["out"]
        out.parent.mkdir(exist_ok=True)
        out.write_text(_inject(head + body, fonts, logo, vision), encoding="utf-8")
        print(f"wrote {out}  ({out.stat().st_size/1024:.0f} KB)")


TEMPLATE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>R&amp;D · أمانة منطقة الرياض — مختبرات أمانة منطقة الرياض</title>
__FONTS__
<style>
:root{
  --green:#0f6a47; --green-2:#014d34; --green-3:#649489;
  --peri:#3e6d9e; --peri-2:#70a5d9;
  --gold:#5a275e; --gold-light:#d9aede;
  --field:#e7e8e0; --panel:#fbfcfa; --panel-2:#f4f6f1;
  --ink:#1b2320; --muted:#6a736d; --hair:#d5dbd2;
  --accent:#5a275e; --accent-line:rgba(90,39,94, 0.4); --tint:rgba(90,39,94, 0.12);
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--field);color:var(--ink);
  font-family:'IBM Plex Sans Arabic','Space Grotesk',system-ui,sans-serif;
  -webkit-font-smoothing:antialiased}
body{min-height:100vh;display:flex;flex-direction:column;
  background-image:
    radial-gradient(120% 80% at 50% -10%, #eef1ea 0%, var(--field) 58%),
    radial-gradient(50% 50% at 100% 0%, rgba(90,39,94,.06), transparent 60%);}
.wrap{width:100%;max-width:1080px;margin:0 auto;padding:0 28px 40px;flex:1}
a{color:inherit;text-decoration:none}

/* ── hero ─────────────────────────────────────────────── */
header.hero{padding:44px 4px 26px;position:relative}
.brandline{display:flex;align-items:center;gap:16px}
.emblem{width:64px;height:64px;border-radius:50%;flex:0 0 auto;
  background:#fff center/92% no-repeat;
  box-shadow:0 0 14px rgba(90,39,94,0.15), 0 3px 10px -4px rgba(0,60,40,.35), inset 0 0 0 1px var(--hair)}
.brandline .ar{font-family:'Tajawal',sans-serif;font-weight:700;font-size:17px;
  color:var(--gold);direction:rtl;line-height:1.3}
.brandline .ar small{display:block;font-weight:500;color:var(--muted);font-size:13px}
.wordmark{margin:22px 0 0;display:flex;align-items:flex-end;gap:18px;flex-wrap:wrap}
.wordmark h1{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:76px;
  letter-spacing:-2px;margin:0;line-height:.9;
  background:linear-gradient(180deg,#014d34,#5a275e);-webkit-background-clip:text;
  background-clip:text;-webkit-text-fill-color:transparent}
.wordmark .amp{color:var(--gold)}
.wordmark .sub{font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:12.5px;
  letter-spacing:3px;text-transform:uppercase;color:var(--muted);padding-bottom:9px}
.rule{height:2px;width:130px;margin:20px 0 0;
  background:linear-gradient(90deg,var(--gold),var(--green-3) 60%,transparent)}
.lede{font-family:'Space Grotesk',sans-serif;font-size:19px;font-weight:500;line-height:1.4;
  max-width:56ch;margin:18px 2px 0;letter-spacing:-.2px;color:var(--ink)}
.lede b{color:var(--gold)}
.lede .ar{font-family:'Tajawal',sans-serif;direction:rtl;color:var(--muted);
  font-size:15.5px;display:block;margin-top:6px}

    /* ── the two labs ─────────────────────────────────────── */
    .labs { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 22px; margin-top: 34px; }
    .hero { display: flex; align-items: center; justify-content: space-between; gap: 32px; flex-wrap: wrap; }
    .hero-content { flex: 1 1 400px; }
    .hero-image { flex: 1 1 400px; text-align: center; }
    .hero-image img { width: 100%; max-width: 500px; border-radius: 24px; box-shadow: 0 16px 50px -12px rgba(27,35,32,0.25); border:1px solid var(--hair); }
    @media(max-width:760px){.labs{grid-template-columns:1fr}
      .wordmark h1{font-size:58px}
      .hero { flex-direction: column; text-align: center; gap: 24px; }
      .brandline { justify-content: center; }
      .wordmark { justify-content: center; }
      .rule { margin: 20px auto 0; }
      .lede { margin: 18px auto 0; }
    }


.lab{position:relative;background:var(--panel);border:1px solid var(--hair);
  border-radius:20px;padding:26px 26px 20px;overflow:hidden;
  backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);
  transition:transform .25s cubic-bezier(.2,.7,.2,1),box-shadow .25s,border-color .25s;
  will-change:transform}
.lab::before{content:"";position:absolute;inset:0 0 auto 0;height:3px;
  background:linear-gradient(90deg,var(--accent),transparent 70%)}
.lab:hover{transform:translateY(-4px);box-shadow:0 24px 50px -20px rgba(27,35,32,.28);
  border-color:var(--accent-line)}
.lab.micro{--accent:var(--gold);--accent2:var(--green-3);--accent-line:rgba(90,39,94,0.5);
  --tint:rgba(90,39,94,.12)}
.lab.chem{--accent:var(--peri-2);--accent2:var(--peri);--accent-line:rgba(112,165,217,0.5);
  --tint:rgba(62,109,158,.15)}
.lab.genome{--accent:var(--gold);--accent2:var(--gold-light);--accent-line:rgba(90,39,94,0.5);
  --tint:rgba(90,39,94,.15)}

.lab-top{display:flex;align-items:center;gap:18px}
.emblem-shield{width:76px;height:76px;border-radius:20px;flex:0 0 auto;position:relative;
  background:linear-gradient(135deg, rgba(15,106,71,0.4), rgba(90,39,94,0.25));
  border:1px solid var(--hair);display:grid;place-items:center;
  box-shadow:0 8px 24px -6px rgba(27,35,32,0.18);transition:transform .3s, box-shadow .3s}
.lab:hover .emblem-shield{transform:scale(1.05);box-shadow:0 12px 30px -4px rgba(90,39,94,0.3)}
.emblem-shield .emblem-img{width:46px;height:46px;border-radius:50%;background:#fff center/90% no-repeat;
  box-shadow:0 0 10px rgba(27,35,32,0.15);border:1px solid var(--gold)}
.emblem-shield .badge-ico{position:absolute;bottom:-4px;right:-4px;font-size:16px;background:var(--field);
  border:1px solid var(--hair);border-radius:50%;padding:2px 4px}

.names .kicker{font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:2px;
  text-transform:uppercase;color:var(--accent);font-weight:600}
.names h2{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:23px;
  margin:3px 0 1px;letter-spacing:-.4px;color:var(--ink)}
.names .ar{font-family:'Tajawal',sans-serif;font-weight:700;font-size:15px;
  color:var(--muted);direction:rtl}

.stat{display:flex;align-items:baseline;gap:8px;margin:16px 2px 2px}
.stat .n{font-family:'IBM Plex Mono',monospace;font-weight:500;font-size:26px;
  letter-spacing:-1px;color:var(--accent)}
.stat .u{font-size:12px;color:var(--muted)}
.desc{color:var(--muted);font-size:13px;line-height:1.5;margin:6px 2px 0;min-height:38px}

.entries{margin-top:16px;border-top:1px dashed var(--hair);padding-top:6px}
.entry{display:flex;align-items:center;gap:12px;padding:12px 12px;border-radius:12px;
  transition:background .16s,padding .16s;cursor:pointer}
.entry:hover,.entry:focus-visible{background:var(--tint);outline:none;padding-inline-start:16px}
.entry:focus-visible{box-shadow:inset 0 0 0 2px var(--accent)}
.entry.disabled{opacity:.6;cursor:not-allowed;pointer-events:none}
.entry.disabled .arrow{opacity:.35}
.entry .ico{width:34px;height:34px;border-radius:9px;flex:0 0 auto;display:grid;place-items:center;
  background:var(--panel-2);border:1px solid var(--hair);color:var(--accent)}
.entry .txt{flex:1;min-width:0}
.entry .lb{display:block;font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:14.5px;color:var(--ink)}
.entry .sub{display:block;margin-top:2px;font-size:11.5px;color:var(--muted);
  font-family:'IBM Plex Mono',monospace;letter-spacing:.2px}
.entry .arrow{color:var(--accent);font-size:16px;transition:transform .18s;opacity:.55}
.entry:hover .arrow{transform:translateX(4px);opacity:1}

footer{border-top:1px solid var(--hair)}
.foot-in{max-width:1080px;margin:0 auto;padding:16px 28px;display:flex;gap:16px;
  align-items:center;flex-wrap:wrap;color:var(--muted);
  font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.4px}
.foot-in .ar{font-family:'Tajawal',sans-serif;direction:rtl;color:var(--gold)}
.foot-in .sp{margin-inline-start:auto}
.foot-in .signout{color:var(--gold);transition:color .15s}
.foot-in .signout:hover,.foot-in .signout:focus-visible{color:var(--ink);outline:none;text-decoration:underline}

/* motion */
@keyframes rise{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
.hero,.labs>.lab{animation:rise .6s cubic-bezier(.2,.7,.2,1) both}
.labs>.lab:nth-child(1){animation-delay:.10s}
.labs>.lab:nth-child(2){animation-delay:.20s}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}

/* ══ root card → gateway to the per-lab hub ══ */
.card-dests{display:flex;flex-wrap:wrap;gap:7px;margin-top:2px}
.dest{font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--muted);
  background:var(--panel-2);border:1px solid var(--hair);border-radius:999px;padding:5px 11px}
.enter{margin-top:16px;display:flex;align-items:center;gap:8px;
  font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:14px;color:var(--accent)}
.enter .arrow{transition:transform .18s}
.lab:hover .enter .arrow,.lab:focus-visible .enter .arrow{transform:translateX(5px)}
.lab:focus-visible{outline:none;box-shadow:0 0 0 3px var(--accent-line)}

/* ══ per-lab landing page ══ */
body.labpage{--accent:var(--gold);--accent2:var(--green-3);--accent-line:rgba(90,39,94,0.5);--tint:rgba(90,39,94,.12)}
body.labpage.chem{--accent:var(--peri-2);--accent2:var(--peri);--accent-line:rgba(112,165,217,0.5);--tint:rgba(62,109,158,.15)}
body.labpage.genome{--accent:var(--gold);--accent2:var(--gold-light);--accent-line:rgba(90,39,94,0.5);--tint:rgba(90,39,94,.15)}
.crumb{display:flex;align-items:center;gap:9px;margin:30px 2px 0;
  font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--muted)}
.crumb a{color:var(--accent);font-weight:600}
.crumb a:hover,.crumb a:focus-visible{text-decoration:underline;outline:none}
.crumb .sep{opacity:.5}
.lab-hero{display:flex;align-items:center;gap:22px;margin:20px 2px 0;flex-wrap:wrap}
.lab-hero .h-txt{min-width:220px}
.lab-hero .kicker{font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:2px;
  text-transform:uppercase;color:var(--accent);font-weight:600}
.lab-hero h1{font-family:'Space Grotesk',sans-serif;font-weight:700;
  font-size:clamp(30px,7vw,46px);letter-spacing:-1.5px;margin:3px 0 2px;line-height:.95;color:var(--ink)}
.lab-hero .ar{font-family:'Tajawal',sans-serif;font-weight:700;font-size:16px;
  color:var(--muted);direction:rtl}
.lab-hero .h-stat{margin-left:auto;text-align:right}
.lab-hero .h-stat .n{font-family:'IBM Plex Mono',monospace;font-weight:500;
  font-size:clamp(24px,6vw,32px);letter-spacing:-1px;color:var(--accent);display:block}
.lab-hero .h-stat .u{font-size:12px;color:var(--muted)}
@media(max-width:620px){.lab-hero .h-stat{margin-left:0;text-align:left;width:100%}}
.lab-desc{color:var(--muted);font-size:14px;line-height:1.55;max-width:64ch;margin:16px 2px 0}
.portals{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-top:24px}
@media(max-width:820px){.portals{grid-template-columns:1fr 1fr}}
@media(max-width:520px){.portals{grid-template-columns:1fr}}
.portal{display:flex;flex-direction:column;gap:11px;padding:22px 22px 18px;border-radius:18px;
  background:var(--panel);border:1px solid var(--hair);position:relative;overflow:hidden;min-height:158px;
  backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);
  transition:transform .22s cubic-bezier(.2,.7,.2,1),box-shadow .22s,border-color .22s}
.portal::before{content:"";position:absolute;inset:0 0 auto 0;height:3px;
  background:linear-gradient(90deg,var(--accent),transparent 70%)}
.portal:hover,.portal:focus-visible{transform:translateY(-4px);
  box-shadow:0 22px 46px -20px rgba(27,35,32,.28);border-color:var(--accent-line);outline:none}
.portal .p-ico{width:46px;height:46px;border-radius:12px;display:grid;place-items:center;font-size:22px;
  background:var(--panel-2);border:1px solid var(--hair);color:var(--accent)}
.portal .p-lb{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:19px;letter-spacing:-.3px;color:var(--ink)}
.portal .p-sub{font-size:12.5px;color:var(--muted);line-height:1.45;flex:1}
.portal .p-go{font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--accent);
  letter-spacing:.5px;display:flex;align-items:center;gap:6px}
.portal .p-go .arrow{transition:transform .18s}
.portal:hover .p-go .arrow,.portal:focus-visible .p-go .arrow{transform:translateX(4px)}
.section-head{display:flex;align-items:baseline;gap:12px;margin:36px 2px 0;flex-wrap:wrap}
.section-head h3{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:14px;
  letter-spacing:1px;text-transform:uppercase;color:var(--accent);margin:0}
.section-head .sh-sub{font-size:12px;color:var(--muted)}
.viz-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;margin-top:14px}
.viz{display:flex;align-items:center;gap:12px;padding:13px 14px;border-radius:12px;
  background:var(--panel);border:1px solid var(--hair);backdrop-filter:blur(10px);
  transition:transform .16s,background .16s,border-color .16s}
.viz:hover,.viz:focus-visible{transform:translateY(-2px);border-color:var(--accent-line);
  background:var(--tint);outline:none}
.viz .v-ico{width:34px;height:34px;border-radius:9px;display:grid;place-items:center;flex:0 0 auto;
  background:var(--panel-2);border:1px solid var(--hair);color:var(--accent)}
.viz .v-txt{min-width:0}
.viz .v-lb{font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:13.5px;color:var(--ink)}
.viz .v-sub{font-size:11px;color:var(--muted);font-family:'IBM Plex Mono',monospace;margin-top:2px}
body.labpage .portal,body.labpage .viz{animation:rise .5s cubic-bezier(.2,.7,.2,1) both}
body.labpage .portals>.portal:nth-child(2){animation-delay:.06s}
body.labpage .portals>.portal:nth-child(3){animation-delay:.12s}
</style></head>
<body>
<div class="wrap">
  <header class="hero">
    <div class="hero-content">
      <div class="brandline">
        <div class="emblem" style="background-image:url('__LOGO__')"></div>
        <div class="ar">أمانة منطقة الرياض<small>البحث والتطوير · مختبرات أمانة منطقة الرياض</small></div>
      </div>
      <div class="wordmark">
        <h1>R<span class="amp">&amp;</span>D</h1>
        <span class="sub">Research &amp; Development — Riyadh Municipality Labs</span>
      </div>
      <div class="rule"></div>
      <p class="lede">Analytics hub for Riyadh Municipality laboratories. Select a laboratory to explore its
        <b>dashboard</b>, <b>GSO guidelines</b>, <b>analytical reports</b>, and <b>interactive visualisations</b>.
        <span class="ar">المنصة التحليلية المتكاملة لمختبرات أمانة منطقة الرياض — استعرض اللوحات التفاعلية والتقارير.</span>
      </p>
    </div>
    <div class="hero-image">
      <img src="__RND_HEADER_IMG__" alt="Riyadh Municipality R&D Labs" />
    </div>
  </header>

  <main class="labs">
    <!-- Microbiology -->
    <a class="lab micro" href="departments/microbiology/index.html">
      <div class="lab-top">
        <div class="emblem-shield micro">
          <div class="emblem-img" style="background-image:url('__LOGO__')"></div>
          <span class="badge-ico">🧫</span>
        </div>
        <div class="names">
          <div class="kicker">مختبرات أمانة منطقة الرياض</div>
          <h2>Microbiology</h2>
          <div class="ar">الأحياء الدقيقة</div>
        </div>
      </div>
      <div class="stat"><span class="n">26,171</span><span class="u">samples · 5 sectors · 2024–2026</span></div>
      <div class="desc">Pathogen &amp; indicator screening across Riyadh's sectors — compliance, severity, and the organism behind each failure.</div>
      <div class="entries">
        <div class="card-dests">
          <span class="dest">▦ Dashboard</span>
          <span class="dest">📋 GSO &amp; Quality</span>
          <span class="dest">📄 Report</span>
          <span class="dest">◐ Sunburst (D3)</span>
        </div>
        <div class="enter">Enter lab <span class="arrow">→</span></div>
      </div>
    </a>

    <!-- Chemistry -->
    <a class="lab chem" href="departments/chemistry/index.html">
      <div class="lab-top">
        <div class="emblem-shield chem">
          <div class="emblem-img" style="background-image:url('__LOGO__')"></div>
          <span class="badge-ico">🧪</span>
        </div>
        <div class="names">
          <div class="kicker">مختبرات أمانة منطقة الرياض</div>
          <h2>Chemistry</h2>
          <div class="ar">الكيمياء</div>
        </div>
      </div>
      <div class="stat"><span class="n">16,153</span><span class="u">records · 8 sections · 2024–2026</span></div>
      <div class="desc">Heavy metals, pesticides, aflatoxins, water &amp; more — limit exceedances and the analyte that failed each assay.</div>
      <div class="entries">
        <div class="card-dests">
          <span class="dest">▦ Dashboard</span>
          <span class="dest">📋 GSO &amp; Quality</span>
          <span class="dest">📄 Report</span>
          <span class="dest">◐ Sunburst (D3)</span>
        </div>
        <div class="enter">Enter lab <span class="arrow">→</span></div>
      </div>
    </a>

    <!-- Genome -->
    <a class="lab genome" href="departments/genome/index.html">
      <div class="lab-top">
        <div class="emblem-shield genome">
          <div class="emblem-img" style="background-image:url('__LOGO__')"></div>
          <span class="badge-ico">🧬</span>
        </div>
        <div class="names">
          <div class="kicker">مختبرات أمانة منطقة الرياض</div>
          <h2>Genome</h2>
          <div class="ar">الجينوم</div>
        </div>
      </div>
      <div class="stat"><span class="n">__G_SAMPLES__</span><span class="u">isolates · WGS Run 1 · 2025</span></div>
      <div class="desc">Bacterial whole-genome surveillance — assembly, taxonomy, AMR &amp; plasmids, MLST typing and phylogeny. Targeted metagenomics planned next.</div>
      <div class="entries">
        <div class="card-dests">
          <span class="dest">🧬 WGS Run 1</span>
          <span class="dest">⚙️ Run pipeline</span>
          <span class="dest">🛡️ AMR &amp; Plasmids</span>
          <span class="dest">🔖 MLST Typing</span>
          <span class="dest">📄 Surveillance Report</span>
          <span class="dest">🔬 Metagenomics (Soon)</span>
        </div>
        <div class="enter">Enter lab <span class="arrow">→</span></div>
      </div>
    </a>
  </main>

  <!-- risk-card: keep headline in sync with risk_model.build_payload (total/sectors) -->
  <a class="risk-link" href="/departments/risk/reports/risk_dashboard.html"
     style="display:flex;align-items:center;justify-content:space-between;gap:14px;margin-top:22px;
     padding:18px 22px;border-radius:18px;background:var(--panel);border:1px solid var(--hair);
     border-left:4px solid #e5484d;text-decoration:none;color:inherit">
    <div>
      <div style="font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:2px;
        text-transform:uppercase;color:#e5484d;font-weight:600">Integrated · decision support</div>
      <div style="font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:20px;
        letter-spacing:-.4px;margin-top:3px">Risk Assessment &amp; Sampling Strategy</div>
      <div style="font-size:12.5px;color:var(--muted);margin-top:2px">39,139 samples · micro × chem · 5 sectors
        — where risk concentrates &amp; where to sample next. <span class="ar">تقييم المخاطر والتخطيط للعينات</span></div>
    </div>
    <span style="font-family:'Space Grotesk',sans-serif;font-weight:700;color:#e5484d;white-space:nowrap">Open →</span>
  </a>

  <a class="retrieved-link" href="/data/retrieved-data/explorer.html"
     style="display:flex;align-items:center;justify-content:space-between;gap:14px;margin-top:22px;
     padding:18px 22px;border-radius:18px;background:var(--panel);border:1px solid var(--hair);
     border-left:4px solid var(--gold);text-decoration:none;color:inherit">
    <div>
      <div style="font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:2px;
        text-transform:uppercase;color:var(--gold);font-weight:600">Archive · aside from live</div>
      <div style="font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:20px;
        letter-spacing:-.4px;margin-top:3px">Historical · Retrieved Data</div>
      <div style="font-size:12.5px;color:var(--muted);margin-top:2px">Unified 2018–2026 (recovered + live)
        — explore, evaluate &amp; adjust before any merge.</div>
    </div>
    <span style="font-family:'Space Grotesk',sans-serif;font-weight:700;color:var(--gold);white-space:nowrap">Open →</span>
  </a>

</div>

<footer>
  <div class="foot-in">
    <span class="ar">أمانة منطقة الرياض · البحث والتطوير</span>
    <span>self-contained · opens in any browser</span>
    <a class="sp signout" href="/logout">Sign out →</a>
    <img src="__VISION__" alt="Saudi Vision 2030" style="height:32px; object-fit:contain; opacity:0.85;" />
    <span>build __STAMP__</span>
  </div>
</footer>
</body></html>"""


LAB_BODY = r"""<body class="labpage__ACCENT__">
<div class="wrap">
  <header class="hero" style="padding-bottom:6px">
    <div class="brandline">
      <div class="emblem" style="background-image:url('__LOGO__')"></div>
      <div class="ar">أمانة منطقة الرياض<small>البحث والتطوير · مختبرات أمانة منطقة الرياض</small></div>
    </div>
  </header>

  <nav class="crumb"><a href="../index.html">← R&amp;D</a><span class="sep">/</span><span>__NAME__</span></nav>

  <section class="lab-hero">
    <div class="emblem-shield __RING__" style="width:84px; height:84px">
      <div class="emblem-img" style="width:52px; height:52px; background-image:url('__LOGO__')"></div>
      <span class="badge-ico" style="font-size:18px">۞</span>
    </div>
    <div class="h-txt">
      <div class="kicker">مختبرات أمانة منطقة الرياض</div>
      <h1>__NAME__</h1>
      <div class="ar">__AR__</div>
    </div>
    <div class="h-stat"><span class="n">__STAT_N__</span><span class="u">__STAT_U__</span></div>
  </section>
  <p class="lab-desc">__DESC__</p>

  <div class="portals">
    <a class="portal" href="__DASH__">
      <div class="p-ico">▦</div>
      <div class="p-lb">Dashboard</div>
      <div class="p-sub">Interactive decision board — year/section filters, Riyadh map, KPI strips, per-tab charts.</div>
      <div class="p-go">Open <span class="arrow">→</span></div>
    </a>
    <a class="portal" href="__GSO__">
      <div class="p-ico">📋</div>
      <div class="p-lb">GSO &amp; Quality</div>
      <div class="p-sub">GSO 1016 mapping guideline, sortable category table, and the data-quality audit.</div>
      <div class="p-go">Open <span class="arrow">→</span></div>
    </a>
    <a class="portal" href="__REPORT__">
      <div class="p-ico">📄</div>
      <div class="p-lb">Report</div>
      <div class="p-sub">Statistics, GSO challenges, numerical ledger, and the enhancement roadmap.</div>
      <div class="p-go">Open <span class="arrow">→</span></div>
    </a>
__PEST_PORTAL__
  </div>

  <div class="section-head">
    <h3>Visualisations</h3>
    <span class="sh-sub">zoomable · self-contained</span>
  </div>
  <div class="viz-grid">
__VIZ__
  </div>
</div>

<footer>
  <div class="foot-in">
    <span class="ar">أمانة منطقة الرياض · البحث والتطوير</span>
    <span>self-contained · opens in any browser</span>
    <a class="sp signout" href="../index.html">← Back to R&amp;D</a>
    <img src="__VISION__" alt="Saudi Vision 2030" style="height:32px; object-fit:contain; opacity:0.85;" />
    <span>build __STAMP__</span>
</footer>
</body></html>"""


GENOME_BODY = r"""<body class="labpage genome">
<style>
/* ── analysis-program cards ─────────────────────────────── */
.prog-grid{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:20px}
@media(max-width:720px){.prog-grid{grid-template-columns:1fr}}
.prog{position:relative;background:var(--panel);border:1px solid var(--hair);border-radius:20px;
  padding:24px 24px 20px;overflow:hidden;transition:transform .22s cubic-bezier(.2,.7,.2,1),box-shadow .22s,border-color .22s}
.prog::before{content:"";position:absolute;inset:0 0 auto 0;height:3px;
  background:linear-gradient(90deg,var(--accent),transparent 70%)}
.prog:hover{transform:translateY(-4px);box-shadow:0 24px 50px -22px rgba(27,35,32,.3);border-color:var(--accent-line)}
.prog.soon{border-style:dashed;background:linear-gradient(180deg,var(--panel),var(--panel-2))}
.prog.soon::before{background:linear-gradient(90deg,var(--muted),transparent 70%);opacity:.5}
.prog-top{display:flex;align-items:center;gap:13px}
.prog .p-ico{width:50px;height:50px;border-radius:14px;display:grid;place-items:center;font-size:25px;flex:0 0 auto;
  background:var(--panel-2);border:1px solid var(--hair);color:var(--accent)}
.prog h4{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:19px;letter-spacing:-.4px;margin:0;color:var(--ink)}
.prog .p-ar{font-family:'Tajawal',sans-serif;font-weight:700;font-size:13px;color:var(--muted);direction:rtl}
.tag{position:absolute;top:18px;right:18px;padding:4px 11px;border-radius:999px;
  font-family:'IBM Plex Mono',monospace;font-size:9.5px;font-weight:600;letter-spacing:1.3px;text-transform:uppercase;
  display:flex;align-items:center;gap:6px}
.tag.live{background:rgba(15,106,71,.1);color:var(--green);border:1px solid rgba(15,106,71,.25)}
.tag.wait{background:rgba(106,115,109,.12);color:var(--muted);border:1px solid rgba(106,115,109,.3)}
.tag.live::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--green);animation:pulse 2s infinite}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(15,106,71,.55)}70%{box-shadow:0 0 0 6px rgba(15,106,71,0)}100%{box-shadow:0 0 0 0 rgba(15,106,71,0)}}
.prog .p-sub{color:var(--muted);font-size:13px;line-height:1.5;margin:14px 0 0}
.mini{display:flex;gap:18px;margin:16px 0 2px;flex-wrap:wrap}
.mini .m{display:flex;flex-direction:column}
.mini .m-n{font-family:'IBM Plex Mono',monospace;font-weight:500;font-size:22px;letter-spacing:-1px;color:var(--accent)}
.mini .m-l{font-size:10.5px;color:var(--muted);letter-spacing:.3px}
.prog .links{display:flex;gap:8px;flex-wrap:wrap;margin-top:18px}
.plink{display:inline-flex;align-items:center;gap:7px;padding:9px 13px;border-radius:11px;
  font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:12.5px;color:#fff;background:var(--green-2);
  transition:transform .15s,background .15s}
.plink.alt{background:var(--accent)}
.plink:hover{transform:translateY(-2px)}
.prog.soon .mini .m-n{color:var(--muted)}

/* ── stat tiles ─────────────────────────────────────────── */
.tiles{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin-top:16px}
@media(max-width:860px){.tiles{grid-template-columns:repeat(2,1fr)}}
@media(max-width:420px){.tiles{grid-template-columns:1fr}}
.tile{background:var(--panel);border:1px solid var(--hair);border-radius:15px;padding:16px 16px 14px;
  display:flex;flex-direction:column;gap:3px;position:relative;overflow:hidden}
.tile::before{content:"";position:absolute;inset:0 auto 0 0;width:3px;background:var(--accent);opacity:.7}
.tile .t-n{font-family:'IBM Plex Mono',monospace;font-weight:500;font-size:27px;letter-spacing:-1px;color:var(--ink)}
.tile .t-l{font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:12.5px;color:var(--ink);margin-top:3px}
.tile .t-s{font-size:10.5px;color:var(--muted);font-family:'IBM Plex Mono',monospace}

/* ── charts row ─────────────────────────────────────────── */
.charts{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:16px}
@media(max-width:780px){.charts{grid-template-columns:1fr}}
.chart-card{background:var(--panel);border:1px solid var(--hair);border-radius:18px;padding:20px 22px}
.chart-card .cc-h{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:13px;letter-spacing:.4px;
  color:var(--ink);margin:0 0 4px}
.chart-card .cc-s{font-size:11px;color:var(--muted);font-family:'IBM Plex Mono',monospace;margin-bottom:14px}
.donut-wrap{display:flex;align-items:center;gap:18px;flex-wrap:wrap}
.donut{flex:0 0 auto}
.donut .d-num{font-family:'IBM Plex Mono',monospace;font-size:30px;font-weight:500;fill:var(--ink);letter-spacing:-1px}
.donut .d-lab{font-family:'Space Grotesk',sans-serif;font-size:11px;fill:var(--muted);letter-spacing:.5px}
.legend{flex:1;min-width:150px;display:flex;flex-direction:column;gap:9px}
.leg{display:flex;align-items:center;gap:9px;font-size:13px}
.leg .dot{width:11px;height:11px;border-radius:3px;flex:0 0 auto}
.leg .l-name{flex:1}.leg .l-name i{font-style:italic}
.leg .l-n{font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--muted)}
.bars{display:flex;flex-direction:column;gap:9px}
.bar-row{display:flex;align-items:center;gap:10px;font-size:12px}
.bar-row .b-lab{flex:0 0 112px;color:var(--ink);font-family:'IBM Plex Mono',monospace;font-size:11px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar-row .b-lab i{font-style:italic;color:var(--muted)}
.bar-row .b-track{flex:1;height:10px;border-radius:6px;background:var(--panel-2);overflow:hidden}
.bar-row .b-fill{display:block;height:100%;border-radius:6px}
.bar-row .b-val{flex:0 0 auto;font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--ink);width:22px;text-align:right}

/* ── pipeline strip ─────────────────────────────────────── */
.pipeline{display:flex;align-items:flex-start;justify-content:space-between;width:100%;
  padding:18px 6px 6px;overflow-x:auto;gap:4px}
.pipe-node{display:flex;flex-direction:column;align-items:center;gap:11px;position:relative;flex:1;text-align:center;min-width:92px}
.pipe-node .icon-wrap{width:58px;height:58px;border-radius:18px;background:linear-gradient(135deg,var(--panel),var(--panel-2));
  border:1px solid var(--accent-line);display:grid;place-items:center;font-size:25px;color:var(--accent);
  box-shadow:0 10px 22px -10px rgba(90,39,94,.3);position:relative;z-index:2;transition:transform .2s,box-shadow .2s}
.pipe-node .icon-wrap .done{position:absolute;bottom:-5px;right:-5px;width:19px;height:19px;border-radius:50%;
  background:var(--green);color:#fff;font-size:11px;display:grid;place-items:center;border:2px solid var(--field)}
.pipe-node:hover .icon-wrap{transform:translateY(-4px) scale(1.05);box-shadow:0 16px 30px -8px rgba(90,39,94,.4);border-color:var(--accent)}
.pipe-node .label{font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:12.5px;color:var(--ink);letter-spacing:-.2px}
.pipe-edge{flex:0 0 auto;width:clamp(14px,3vw,38px);height:3px;border-radius:2px;margin-top:28px;position:relative;
  background:linear-gradient(90deg,var(--accent-line),var(--accent));opacity:.8}
.pipe-edge::after{content:"";position:absolute;right:-2px;top:-3px;border-top:4px solid transparent;
  border-bottom:4px solid transparent;border-left:6px solid var(--accent)}

/* ── databases ──────────────────────────────────────────── */
.dblist{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-top:16px}
.db{background:var(--panel);border:1px solid var(--hair);border-radius:14px;padding:15px 16px;display:flex;flex-direction:column;gap:3px}
.db .db-n{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:15px;color:var(--accent)}
.db .db-d{font-family:'IBM Plex Mono',monospace;font-size:11.5px;color:var(--ink)}
.db .db-r{font-size:11.5px;color:var(--muted);line-height:1.4}

/* ── isolate ledger ─────────────────────────────────────── */
.iso-wrap{margin-top:16px;border:1px solid var(--hair);border-radius:16px;overflow:hidden;background:var(--panel)}
.iso-scroll{overflow-x:auto}
.iso-table{width:100%;border-collapse:collapse;font-size:13px;min-width:620px}
.iso-table thead th{text-align:left;padding:12px 14px;background:var(--panel-2);color:var(--muted);
  font-family:'IBM Plex Mono',monospace;font-size:10.5px;letter-spacing:.8px;text-transform:uppercase;font-weight:600;
  border-bottom:1px solid var(--hair);white-space:nowrap}
.iso-table tbody td{padding:11px 14px;border-bottom:1px solid var(--panel-2)}
.iso-table tbody tr:last-child td{border-bottom:none}
.iso-table tbody tr:hover{background:var(--tint)}
.iso-table td i{font-style:italic}
.iso-table .c-iso{font-family:'IBM Plex Mono',monospace;font-weight:600;color:var(--accent)}
.iso-table .c-mono{font-family:'IBM Plex Mono',monospace;color:var(--ink)}
.iso-table .c-amr{font-family:'IBM Plex Mono',monospace;font-weight:600;color:var(--ink);text-align:center}
.iso-table .sp-dot{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:7px;vertical-align:middle}

/* ── wet-lab DNA QC ─────────────────────────────────────── */
.pd{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;vertical-align:middle}
.pd.ok{background:var(--green)}
.pd.warn{background:#c98a1a}
.conc{font-family:'IBM Plex Mono',monospace;font-size:10px;font-weight:600;letter-spacing:.3px;
  padding:3px 9px;border-radius:999px;white-space:nowrap}
.conc.ok{background:rgba(15,106,71,.1);color:var(--green);border:1px solid rgba(15,106,71,.25)}
.conc.bad{background:rgba(154,47,28,.1);color:#9a2f1c;border:1px solid rgba(154,47,28,.3)}
.conc.na{color:var(--muted)}
.wl-alert{display:flex;gap:12px;align-items:flex-start;margin-top:16px;padding:15px 17px;border-radius:14px;
  background:rgba(154,47,28,.07);border:1px solid rgba(154,47,28,.28);color:var(--ink);font-size:13px;line-height:1.5}
.wl-alert .wl-ico{font-size:19px;line-height:1.2;flex:0 0 auto}
.wl-alert i{font-style:italic}
.pd-key{font-size:12px;color:var(--muted);margin-top:10px}
.pd-key i{font-style:italic}
.g-sec{margin-top:40px}
</style>
<div class="wrap">
  <header class="hero" style="padding-bottom:6px">
    <div class="brandline">
      <div class="emblem" style="background-image:url('__LOGO__')"></div>
      <div class="ar">أمانة منطقة الرياض<small>البحث والتطوير · مختبرات سلامة الغذاء</small></div>
    </div>
  </header>
  <nav class="crumb"><a href="../index.html">← R&amp;D</a><span class="sep">/</span><span>Genome</span></nav>
  <section class="lab-hero">
    <div class="emblem-shield genome" style="width:84px;height:84px">
      <div class="emblem-img" style="width:52px;height:52px;background-image:url('__LOGO__')"></div>
      <span class="badge-ico" style="font-size:18px">🧬</span>
    </div>
    <div class="h-txt">
      <div class="kicker">Laboratory · مختبر</div>
      <h1>Genome</h1>
      <div class="ar">الجينوم</div>
    </div>
    <div class="h-stat"><span class="n">__N_SAMPLES__</span><span class="u">isolates · WGS Run 1 complete</span></div>
  </section>
  <p class="lab-desc">Surveillance genomics for Riyadh Municipality food-safety isolates. Run 1 delivered
    whole-genome sequencing of <b>__N_SAMPLES__ bacterial isolates</b> end-to-end — assembly, taxonomy,
    antimicrobial-resistance &amp; plasmid profiling, MLST typing, phylogeny and pangenome. Targeted
    metagenomics (16S / ITS) is the next program.</p>

  <!-- the two analysis programs -->
  <div class="section-head"><h3>Analysis Programs</h3><span class="sh-sub">two sequencing modalities</span></div>
  <div class="prog-grid">
    <div class="prog">
      <span class="tag live">Run 1 · Active</span>
      <div class="prog-top">
        <div class="p-ico">🧬</div>
        <div><h4>Whole-Genome Sequencing</h4><div class="p-ar">تسلسل الجينوم الكامل</div></div>
      </div>
      <p class="p-sub">Shotgun WGS of bacterial isolates — de-novo assembly, species ID, AMR/plasmid/virulence,
        MLST &amp; phylogenetic surveillance.</p>
      <div class="mini">
        <div class="m"><span class="m-n">__N_SAMPLES__</span><span class="m-l">isolates</span></div>
        <div class="m"><span class="m-n">__N_SPECIES__</span><span class="m-l">species</span></div>
        <div class="m"><span class="m-n">__N_AMR__</span><span class="m-l">AMR genes</span></div>
      </div>
      <div class="links">
        <a class="plink" href="reports/wgs_surveillance_report.html">📄 Surveillance Report</a>
        <a class="plink alt" href="reports/qc/index.html">🔬 QC Explore</a>
      </div>
    </div>
    <div class="prog soon">
      <span class="tag wait">Upcoming</span>
      <div class="prog-top">
        <div class="p-ico">🧫</div>
        <div><h4>Targeted Metagenomics</h4><div class="p-ar">الميتاجينوم المستهدف</div></div>
      </div>
      <p class="p-sub">Amplicon marker-gene profiling — 16S rRNA &amp; ITS community analysis from reads to
        ASVs, taxonomy and alpha/beta diversity.</p>
      <div class="mini">
        <div class="m"><span class="m-n">—</span><span class="m-l">samples</span></div>
        <div class="m"><span class="m-n">16S · ITS</span><span class="m-l">markers</span></div>
        <div class="m"><span class="m-n">DADA2</span><span class="m-l">pipeline</span></div>
      </div>
      <div class="links"><span class="plink" style="background:var(--muted);cursor:default">Pipeline in preparation</span></div>
    </div>
  </div>

  <!-- WGS Run 1 status -->
  <div class="section-head g-sec"><h3>Run 1 · Whole-Genome Sequencing</h3><span class="sh-sub">bacterial isolate surveillance · 2025</span></div>
  <div class="tiles">
__TILES__
  </div>

  <div class="charts">
    <div class="chart-card">
      <div class="cc-h">Species composition</div>
      <div class="cc-s">by MLST scheme · Kraken2 confirmed</div>
      <div class="donut-wrap">
        __DONUT__
        <div class="legend">
__LEGEND__
        </div>
      </div>
    </div>
    <div class="chart-card">
      <div class="cc-h">AMR genes per isolate</div>
      <div class="cc-s">AMRFinderPlus · element type = AMR</div>
      <div class="bars">
__AMRBARS__
      </div>
    </div>
  </div>

  <!-- pipeline strip -->
  <div class="section-head g-sec"><h3>Pipeline</h3><span class="sh-sub">all stages complete for Run 1</span></div>
  <div class="pipeline">
__PIPE__
  </div>

  <!-- databases -->
  <div class="section-head g-sec"><h3>Reference &amp; Diversity Databases</h3><span class="sh-sub">taxonomic assignment &amp; typing</span></div>
  <div class="dblist">
__DBROWS__
  </div>

  <!-- isolate ledger -->
  <div class="section-head g-sec"><h3>Isolate Ledger</h3><span class="sh-sub">__N_SAMPLES__ isolates · assembly &amp; typing</span></div>
  <div class="iso-wrap"><div class="iso-scroll">
    <table class="iso-table">
      <thead><tr><th>Isolate</th><th>Species</th><th>MLST ST</th><th>Genome</th><th>N50</th><th>Contigs</th><th>GC %</th><th>AMR</th></tr></thead>
      <tbody>
__ISOROWS__
      </tbody>
    </table>
  </div></div>
__WETLAB_SECTION__
  <!-- reports & explore -->
  <div class="section-head g-sec"><h3>Reports &amp; Explore</h3><span class="sh-sub">deep-dive deliverables</span></div>
  <div class="portals" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr));margin-top:16px">
    <a class="portal" href="run.html" style="border-color:var(--gold);box-shadow:inset 0 0 0 1px rgba(176,138,46,.25)">
      <div class="p-ico">⚙️</div>
      <div class="p-lb">Run pipeline</div>
      <div class="p-sub">Launch the bacterial WGS pipeline on a new batch of reads — pick the folder, name the batch, watch it run live. No terminal needed.</div>
      <div class="p-go">Open <span class="arrow">→</span></div>
    </a>
    <a class="portal" href="reports/wgs_surveillance_report.html">
      <div class="p-ico">📄</div>
      <div class="p-lb">WGS Surveillance Report</div>
      <div class="p-sub">Full bacterial WGS surveillance report — per-isolate assembly, taxonomy, AMR, plasmids, virulence &amp; typing.</div>
      <div class="p-go">Open <span class="arrow">→</span></div>
    </a>
    <a class="portal" href="reports/qc/index.html">
      <div class="p-ico">🔬</div>
      <div class="p-lb">QC Explore · MultiQC</div>
      <div class="p-sub">Interactive MultiQC quality reports, one per isolate — read quality, adapters, duplication and per-base stats.</div>
      <div class="p-go">Open <span class="arrow">→</span></div>
    </a>
    <div class="portal uc" style="border-style:dashed">
      <div class="p-ico">🌿</div>
      <div class="p-lb">Phylogeny &amp; Pangenome</div>
      <div class="p-sub">ParSNP SNP trees &amp; core-genome pangenome (E. coli, Pseudomonas) — interactive views coming soon.</div>
      <div class="p-go" style="color:var(--muted)">In preparation</div>
    </div>
  </div>
</div>
<footer>
  <div class="foot-in">
    <span class="ar">أمانة منطقة الرياض · البحث والتطوير</span>
    <span>self-contained · opens in any browser</span>
    <a class="sp signout" href="../index.html">← Back to R&amp;D</a>
    <img src="__VISION__" alt="Saudi Vision 2030" style="height:32px; object-fit:contain; opacity:0.85;" />
    <span>build __STAMP__</span>
  </div>
</footer>
</body></html>"""


WETLAB_SECTION = r"""
  <div class="section-head g-sec"><h3>Wet-lab DNA QC</h3><span class="sh-sub">bench extraction, purity &amp; library prep</span></div>
  <div class="tiles">
__WL_TILES__
  </div>
  __WL_ALERT__
  <div class="iso-wrap" style="margin-top:16px"><div class="iso-scroll">
    <table class="iso-table">
      <thead><tr><th>Isolate</th><th>Organism · bench</th><th>DNA ng/µL</th><th>260/280</th><th>260/230</th><th>Lib ng/µL</th><th>Lib size</th><th>Bench ↔ WGS</th></tr></thead>
      <tbody>
__WL_ROWS__
      </tbody>
    </table>
  </div></div>
  <p class="pd-key">Purity dots — <span class="pd ok"></span> within ideal (260/280 ≈ 1.8–2.0, 260/230 ≈ 2.0–2.2) &nbsp;·&nbsp; <span class="pd warn"></span> outside. Source: <i>DNA-QC_Isolates.xlsx</i>.</p>
"""


PEST_PORTAL = """    <a class="portal" href="reports/pesticide-check.html">
      <div class="p-ico">🧪</div>
      <div class="p-lb">Pesticide Check</div>
      <div class="p-sub">Upload LC/GC-MS/MS results — each residue auto-checked against GSO 382:2021 MRLs; review &amp; approve.</div>
      <div class="p-go">Open <span class="arrow">→</span></div>
    </a>"""

LABS = [
    dict(
        out="departments/genome/index.html", accent=" genome", ring="genome",
        name="Genome", ar="الجينوم",
        stat_n="", stat_u="", desc="", dash="", gso="", report="", viz=[]
    ),

    dict(
        out="departments/microbiology/index.html", accent="", ring="micro",
        name="Microbiology", ar="الأحياء الدقيقة",
        stat_n="26,171", stat_u="samples · 5 sectors · 2024–2026",
        desc="Pathogen &amp; indicator screening across Riyadh's sectors — compliance, "
             "severity, and the organism behind each failure.",
        dash="reports/microbiology_dashboard.html",
        gso="reports/microbiology_dashboard.html#tab=gso&focus=1",
        report="reports/microbiology_comprehensive_report.html",
        viz=[
            ("◐", "Sunburst · D3", "reports/microbiology_sunburst2.html", "D3 · sunburst-chart"),
            ("◍", "Positive Web · ECharts", "reports/microbiology_network.html", "ECharts · graph"),
            ("◈", "Constellation · ECharts 6", "reports/microbiology_network2.html", "ECharts 6 · graph"),
        ],
    ),
    dict(
        out="departments/chemistry/index.html", accent=" chem", ring="chem",
        name="Chemistry", ar="الكيمياء",
        stat_n="16,153", stat_u="records · 8 sections · 2024–2026",
        desc="Heavy metals, pesticides, aflatoxins, water &amp; more — limit exceedances "
             "and the analyte that failed each assay.",
        dash="reports/chemistry_dashboard.html",
        gso="reports/chemistry_dashboard.html#tab=gso&focus=1",
        report="reports/chemistry_comprehensive_report.html",
        pest=True,
        viz=[
            ("◐", "Sunburst · D3", "reports/chemistry_sunburst2.html", "D3 · sunburst-chart"),
        ],
    ),
]


if __name__ == "__main__":
    build()
