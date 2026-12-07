"""Build the genomics (WGS Run 1) data snapshot + deliverables for the dashboard.

Reads the bacterial-WGS pipeline outputs under ANALYSIS_DIR and:
  1) computes a compact summary snapshot  -> genome/data/genome_run1.json
  2) copies the big deliverables into     -> genome/reports/   (git-ignored)
       - the WGS Surveillance Report
       - each sample's MultiQC report (the "QC Explore")
  3) generates a styled QC-Explore index  -> genome/reports/qc/index.html

The committed JSON snapshot is what build_landing.py reads to render the page,
so the landing build never depends on the (out-of-repo) pipeline tree. Re-run
this script after a new sequencing run to refresh both the numbers and reports.

Run:  python genome/scripts/build_genome_data.py
      (stdlib only — no venv needed)
"""
from __future__ import annotations
import csv
import json
import shutil
from pathlib import Path

# Pipeline results live outside the repo on the lab server.
ANALYSIS_DIR = Path("/home/lab/storage/analysis")
WETLAB_XLSX = ANALYSIS_DIR / "wetLab" / "DNA-QC_Isolates.xlsx"
REPO = Path(__file__).resolve().parents[3]          # …/Data-Analysis-Muhannad
GENOME = REPO / "departments" / "genome"
DATA_OUT = GENOME / "data" / "genome_run1.json"
REPORTS_OUT = GENOME / "reports"
QC_OUT = REPORTS_OUT / "qc"

# MLST scheme → (full species, short label, genus key for grouping/colour).
SCHEME_SPECIES = {
    "ecoli_achtman_4": ("Escherichia coli", "E. coli", "ecoli"),
    "paeruginosa":     ("Pseudomonas aeruginosa", "P. aeruginosa", "pseudo"),
    "salmonella":      ("Salmonella enterica", "Salmonella", "salmonella"),
    "cronobacter":     ("Cronobacter spp.", "Cronobacter", "cronobacter"),
}

# Pipeline stages, in order — all completed for Run 1.
STAGES = [
    ("Read QC", "🧫"), ("Assembly", "🧩"), ("Annotation", "🏷️"),
    ("Taxonomy", "🧬"), ("AMR · Plasmid", "🛡️"), ("Typing · MLST", "🔖"),
    ("Phylogeny", "🌿"), ("Pangenome", "🧮"),
]

# Reference databases used for taxonomic / diversity assignment.
DATABASES = [
    ("Kraken2", "standard_16gb · 2023-06-05", "k-mer taxonomic classification"),
    ("Bracken", "species re-estimation", "abundance from Kraken2"),
    ("GTDB-Tk", "r220 reference", "genome-based taxonomy"),
    ("Mash", "RefSeq sketches", "containment screen"),
    ("PubMLST", "per-species schemes", "sequence typing"),
]


# Bench "Microorganism" (Arabic) → (English label, genus key) for the
# bench-vs-WGS concordance check. Matched by substring to tolerate spelling.
BENCH_ORGANISM = [
    ("كولاي", "E. coli", "ecoli"),
    ("سالمونيلا", "Salmonella", "salmonella"),
    ("سودوموناس", "Pseudomonas", "pseudo"),
    ("كرونوباكتر", "Cronobacter", "cronobacter"),
]
# Nanodrop purity ideals (used only for the dashboard's green/amber dots).
PURITY_IDEAL = {"r260_280": (1.8, 2.0), "r260_230": (2.0, 2.2)}


def _bench_organism(arabic: str):
    s = str(arabic or "")
    for needle, label, genus in BENCH_ORGANISM:
        if needle in s:
            return label, genus
    return None, None


def _isolate_key(sample_id: str):
    """Last 3-digit group of an ID — the stable join key across the bench
    sheet's source prefixes (M-FFV / M-RM / B-UBOT …) and the pipeline."""
    import re
    m = re.search(r"(\d{3})\b", str(sample_id))
    return m.group(1) if m else None


def parse_wetlab(xlsx: Path = WETLAB_XLSX) -> dict:
    """Parse DNA-QC_Isolates.xlsx (two stacked tables) into {isolate#: fields}.
    Needs openpyxl (present in the micro venv); returns {} and warns if absent."""
    if not xlsx.exists():
        print(f"  wet-lab: {xlsx} not found — skipping")
        return {}
    try:
        from openpyxl import load_workbook
    except ImportError:
        print("  wet-lab: openpyxl unavailable — run with the micro venv to include DNA QC")
        return {}

    def _num(v):
        try:
            return round(float(v), 3)
        except (TypeError, ValueError):
            return None

    wb = load_workbook(xlsx, data_only=True, read_only=True)
    ws = wb[wb.sheetnames[0]]
    out: dict[str, dict] = {}
    for row in ws.iter_rows(values_only=True):
        if len(row) < 6:
            continue
        sid = row[1]
        if not isinstance(sid, str):
            continue
        key = _isolate_key(sid)
        # bench reference controls ("11 → ATCC …") have no A-Z start → skip.
        if not key or not sid[:1].isalpha():
            continue
        label, genus = _bench_organism(row[2])
        rec = out.setdefault(key, {"bench_id": sid.strip(),
                                   "bench_organism": label, "bench_genus": genus})
        if "dna_conc" not in rec:          # first table = Nanodrop
            rec["dna_conc"] = _num(row[3])
            rec["r260_280"] = _num(row[4])
            rec["r260_230"] = _num(row[5])
        else:                               # second table = library prep
            rec["lib_conc"] = _num(row[3])
            rec["lib_size"] = _num(row[4])
    wb.close()
    print(f"  wet-lab: parsed {len(out)} isolates from DNA QC sheet")
    return out


def _quast_stats(sample_dir: Path) -> dict:
    """Pull N50 / total length / contigs / GC from a sample's QUAST report.tsv."""
    tsv = sample_dir / "02_assembly" / "quast" / "report.tsv"
    out = {"n50": None, "total_len": None, "contigs": None, "gc": None}
    if not tsv.exists():
        return out
    rows = {}
    for line in tsv.read_text(encoding="utf-8", errors="replace").splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            rows[k.strip()] = v.strip()
    def num(key, cast):
        try:
            return cast(rows[key])
        except (KeyError, ValueError):
            return None
    out["n50"] = num("N50", int)
    out["total_len"] = num("Total length", int)
    out["contigs"] = num("# contigs", int)
    out["gc"] = num("GC (%)", float)
    return out


def _amr_count(sample_dir: Path) -> int:
    """Count AMR (element type == AMR) hits in a sample's AMRFinderPlus TSV."""
    hits = 0
    amr_dir = sample_dir / "05_amr_plasmid" / "amr"
    if not amr_dir.is_dir():
        return 0
    for tsv in amr_dir.glob("*.amrfinder.tsv"):
        with tsv.open(encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.reader(fh, delimiter="\t")
            header = next(reader, None)
            if not header:
                continue
            try:
                et = header.index("Element type")
            except ValueError:
                et = 8
            for row in reader:
                if len(row) > et and row[et].strip().upper() == "AMR":
                    hits += 1
    return hits


def _parse_taxonomy(analysis_dir: Path) -> list[dict]:
    """Read taxonomy_summary.tsv. Only the first three columns are stable
    (the MLST allele list below spills across tabs), so index positionally:
    [0]=sample, [1]=mlst_scheme, [2]=mlst_st."""
    tsv = analysis_dir / "results" / "summary" / "taxonomy_summary.tsv"
    samples = []
    if not tsv.exists():
        return samples
    lines = tsv.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines[1:]:
        cols = line.split("\t")
        if len(cols) < 3 or not cols[0].strip():
            continue
        sample, scheme, st = cols[0].strip(), cols[1].strip(), cols[2].strip()
        species, short, genus = SCHEME_SPECIES.get(
            scheme, (scheme or "Unidentified", scheme or "—", "other"))
        samples.append({"sample": sample, "scheme": scheme, "st": st,
                        "species": species, "short": short, "genus": genus})
    return samples


def collect_data(analysis_dir: Path = ANALYSIS_DIR) -> dict:
    """Parse the pipeline outputs into the compact snapshot dict."""
    tax = _parse_taxonomy(analysis_dir)
    results = analysis_dir / "results"
    wet = parse_wetlab()
    samples = []
    for t in tax:
        sdir = results / t["sample"]
        q = _quast_stats(sdir)
        st_assigned = t["st"] not in ("", "-", "ND", "NA")
        # short isolate id, e.g. M-FFV-26-09-321_S10_L001 -> 321
        iso = t["sample"].split("_")[0].split("-")[-1]
        row = {
            "sample": t["sample"], "isolate": iso,
            "species": t["species"], "short": t["short"], "genus": t["genus"],
            "scheme": t["scheme"], "st": t["st"], "st_assigned": st_assigned,
            "n50": q["n50"], "total_len": q["total_len"],
            "contigs": q["contigs"], "gc": q["gc"],
            "amr": _amr_count(sdir),
            # wet-lab DNA QC (null until merged in)
            "bench_id": None, "bench_organism": None, "bench_genus": None,
            "dna_conc": None, "r260_280": None, "r260_230": None,
            "lib_conc": None, "lib_size": None, "bench_wgs_match": None,
        }
        w = wet.get(iso)
        if w:
            row.update({k: w.get(k) for k in (
                "bench_id", "bench_organism", "bench_genus",
                "dna_conc", "r260_280", "r260_230", "lib_conc", "lib_size")})
            if w.get("bench_genus"):
                row["bench_wgs_match"] = (w["bench_genus"] == t["genus"])
        samples.append(row)

    species_counts: dict[str, dict] = {}
    for s in samples:
        e = species_counts.setdefault(
            s["short"], {"short": s["short"], "species": s["species"],
                         "genus": s["genus"], "count": 0})
        e["count"] += 1
    species = sorted(species_counts.values(), key=lambda e: (-e["count"], e["short"]))

    n50s = sorted(s["n50"] for s in samples if s["n50"])
    median_n50 = n50s[len(n50s) // 2] if n50s else None

    def _median(vals):
        v = sorted(x for x in vals if x is not None)
        return v[len(v) // 2] if v else None

    wl = [s for s in samples if s["dna_conc"] is not None]
    wetlab = {
        "present": bool(wl),
        "n_dna_qc": len(wl),
        "n_libraries": sum(1 for s in samples if s["lib_conc"] is not None),
        "median_260_280": _median(s["r260_280"] for s in samples),
        "median_lib_size": _median(s["lib_size"] for s in samples),
        "n_mismatch": sum(1 for s in samples if s["bench_wgs_match"] is False),
        "mismatches": [
            {"isolate": s["isolate"], "bench": s["bench_organism"], "wgs": s["short"]}
            for s in samples if s["bench_wgs_match"] is False],
    }

    return {
        "run_label": "Run 1",
        "status": "complete",
        "n_samples": len(samples),
        "n_species": len(species),
        "n_st_assigned": sum(1 for s in samples if s["st_assigned"]),
        "n_amr_total": sum(s["amr"] for s in samples),
        "median_n50": median_n50,
        "species": species,
        "samples": samples,
        "stages": [{"label": l, "icon": i} for l, i in STAGES],
        "databases": [{"name": n, "detail": d, "role": r} for n, d, r in DATABASES],
        "wetlab": wetlab,
    }


# ── deliverable copying ──────────────────────────────────────────────────────

def _copy_if_changed(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    if dst.exists() and dst.stat().st_size == src.stat().st_size:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def copy_reports(data: dict, analysis_dir: Path = ANALYSIS_DIR) -> dict:
    """Copy the surveillance report + per-sample MultiQC into genome/reports/.
    Returns per-sample QC link info for the index."""
    results = analysis_dir / "results"
    REPORTS_OUT.mkdir(parents=True, exist_ok=True)

    report_src = results / "report" / "bacterial_wgs_report.html"
    copied = _copy_if_changed(report_src, REPORTS_OUT / "wgs_surveillance_report.html")
    print(f"  surveillance report: {'copied' if copied else 'up-to-date / missing'}")

    qc_links = []
    for s in data["samples"]:
        mq = results / s["sample"] / "01_qc" / "multiqc" / "multiqc_report.html"
        if not mq.exists():
            continue
        dst = QC_OUT / f"{s['sample']}_multiqc.html"
        _copy_if_changed(mq, dst)
        qc_links.append({"sample": s["sample"], "isolate": s["isolate"],
                         "species": s["species"], "short": s["short"],
                         "href": f"{s['sample']}_multiqc.html"})
    print(f"  MultiQC reports: {len(qc_links)} present")
    return {"qc_links": qc_links}


def write_qc_index(data: dict, qc_links: list[dict]) -> None:
    """Generate the QC-Explore landing page (served under genome/reports/qc/)."""
    cards = "\n".join(
        f'''    <a class="qc" href="{l['href']}">
      <span class="qc-iso">{l['isolate']}</span>
      <span class="qc-txt"><b>{l['sample']}</b><em>{l['species']}</em></span>
      <span class="qc-go">MultiQC →</span>
    </a>''' for l in qc_links)
    html = QC_INDEX_TEMPLATE.replace("__N__", str(len(qc_links))).replace("__CARDS__", cards)
    QC_OUT.mkdir(parents=True, exist_ok=True)
    (QC_OUT / "index.html").write_text(html, encoding="utf-8")
    print(f"  wrote QC index ({len(qc_links)} samples)")


QC_INDEX_TEMPLATE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QC Explore · WGS Run 1 — R&amp;D</title>
<style>
:root{--green:#0f6a47;--green-2:#014d34;--accent:#5a275e;--accent-line:rgba(90,39,94,.4);
  --field:#e7e8e0;--panel:#fbfcfa;--panel-2:#f4f6f1;--ink:#1b2320;--muted:#6a736d;--hair:#d5dbd2}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;background:var(--field);color:var(--ink);
  font-family:'Space Grotesk',system-ui,-apple-system,'Segoe UI',sans-serif;
  background-image:radial-gradient(120% 80% at 50% -10%,#eef1ea,var(--field) 58%);padding:0 0 48px}
.wrap{max-width:900px;margin:0 auto;padding:0 24px}
header{padding:48px 4px 8px}
.kick{font-family:'IBM Plex Mono',monospace;font-size:10.5px;letter-spacing:2px;text-transform:uppercase;
  color:var(--accent);font-weight:600}
h1{font-weight:700;font-size:clamp(28px,6vw,40px);letter-spacing:-1.2px;margin:6px 0 4px}
.sub{color:var(--muted);font-size:14px;max-width:60ch;line-height:1.5}
.crumb{margin:28px 4px 0;font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--muted)}
.crumb a{color:var(--accent);font-weight:600;text-decoration:none}
.crumb a:hover{text-decoration:underline}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;margin-top:22px}
.qc{display:flex;align-items:center;gap:14px;padding:15px 16px;border-radius:14px;background:var(--panel);
  border:1px solid var(--hair);text-decoration:none;color:inherit;
  transition:transform .16s,border-color .16s,box-shadow .16s}
.qc:hover{transform:translateY(-3px);border-color:var(--accent-line);
  box-shadow:0 16px 34px -18px rgba(27,35,32,.3)}
.qc-iso{flex:0 0 auto;width:46px;height:46px;border-radius:12px;display:grid;place-items:center;
  font-family:'IBM Plex Mono',monospace;font-weight:600;font-size:15px;color:var(--accent);
  background:var(--panel-2);border:1px solid var(--hair)}
.qc-txt{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}
.qc-txt b{font-size:12.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.qc-txt em{font-style:italic;font-size:12px;color:var(--muted)}
.qc-go{font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--accent);letter-spacing:.4px}
footer{margin-top:40px;color:var(--muted);font-family:'IBM Plex Mono',monospace;font-size:11px;
  text-align:center;padding:0 24px}
</style></head>
<body>
<div class="wrap">
  <nav class="crumb"><a href="/genome/index.html">← Genome</a> / QC Explore</nav>
  <header>
    <div class="kick">Whole-Genome Sequencing · Run 1</div>
    <h1>QC Explore</h1>
    <p class="sub">Interactive MultiQC reports — one per isolate. Read quality, adapter content,
      duplication, and per-base statistics from FastQC, aggregated by MultiQC. __N__ samples.</p>
  </header>
  <div class="grid">
__CARDS__
  </div>
</div>
<footer>أمانة منطقة الرياض · البحث والتطوير — WGS QC · MultiQC</footer>
</body></html>"""


def main() -> None:
    print(f"Reading pipeline outputs from {ANALYSIS_DIR}")
    data = collect_data(ANALYSIS_DIR)
    print(f"  {data['n_samples']} samples · {data['n_species']} species · "
          f"{data['n_st_assigned']} STs assigned · {data['n_amr_total']} AMR hits")
    DATA_OUT.parent.mkdir(parents=True, exist_ok=True)
    DATA_OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  wrote {DATA_OUT.relative_to(REPO)}")
    qc = copy_reports(data, ANALYSIS_DIR)
    write_qc_index(data, qc["qc_links"])
    print("done.")


if __name__ == "__main__":
    main()
