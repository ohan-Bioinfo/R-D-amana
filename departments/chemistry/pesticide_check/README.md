# Pesticide-Residue MRL Conformity Agent (v1.1 — stateless)

Upload an Excel of pesticide-residue results (LC-MS/MS & GC-MS/MS) and get a
per-result **conforming / non-conforming / needs-review** verdict against the
approved **GSO 382:2021** MRLs, instantly, in the browser. Deterministic rules
engine — no LLM, no network in the decision path.

**Standalone & stateless by design:** no LIMS integration, no reading of the
historical chemistry data, and **nothing is persisted** — results live only in
the browser (refresh = clean slate; download a CSV to keep a copy). The *only*
thing that survives a request is the curated **learning**: when a specialist
confirms a name/commodity match it is appended to `reference/*.csv` so future
predictions improve, and a "Remember & re-check" re-runs the same file with the
new mapping applied.

- **Design spec:** `docs/superpowers/specs/2026-12-01-pesticide-mrl-conformity-agent-design.md`
- **Plan:** `docs/superpowers/plans/2026-12-01-pesticide-mrl-agent.md`

## Layout

```
chemistry/pesticide_check/
  reference/
    gso_382_2021_mrl.csv       # GSO 382:2021 master table (Category,Substance,Commodity,MRL,Remark)
    pesticide_aliases.csv      # curated: uploaded name -> GSO substance (grows on approval)
    gso_commodity_map.csv      # curated: sample keyword -> GSO commodity group (grows on approval)
  scripts/
    build_mrl_db.py            # reference CSV -> reference_db/gso_mrl_2021.parquet
    match.py                   # name/commodity normalize + alias + fuzzy suggestions
    check.py                   # rules engine + stateless batch runner + learn + CLI (check / learn)
    tests/                     # plain-python assert tests (run with the venv python)
  reference_db/gso_mrl_2021.parquet   # built reference (5,350 rows)
pesticide_bridge.py            # repo-root stdlib bridge: server.py -> venv CLI
chemistry/reports/pesticide-check.html   # the upload / results / download page (stateless)
```

## Build / run

```bash
# (one-time) build the reference parquet from the CSV
microbiology/.venv/bin/python chemistry/pesticide_check/scripts/build_mrl_db.py

# run the dashboard; open /chemistry/reports/pesticide-check.html
PORT=8080 /usr/bin/python3 server.py
```

Dependencies live in `microbiology/.venv`: pandas, openpyxl, pyarrow, **rapidfuzz**
(`microbiology/.venv/bin/python -m pip install rapidfuzz`). The server itself is
stdlib-only and shells to the venv via `pesticide_bridge.py`.

## Decision rules (strict comparison)

1. Not detected → **conforming**.
2. Prohibited substance (infant-food list) detected → **non-conforming**.
3. MRL found: `concentration > MRL` → **non-conforming**; `≤ MRL` → **conforming**.
4. No MRL for the (substance, commodity) pair → default **0.01 mg/kg** applied.
5. Pesticide or commodity not matched to GSO → **needs-review** (never guessed).

Units: lab ppm ≡ GSO mg/kg. Every verdict records the MRL value, source
(`GSO 382:2021`), version (`2021`), remark, and the rule applied.

## Tests

```bash
for t in chemistry/pesticide_check/scripts/tests/test_*.py; do
  microbiology/.venv/bin/python "$t" || break
done
```

## Sources & hierarchy

Limits come from a priority-ordered stack of **dated local snapshots** (never a
live query — a verdict must stay reproducible against a fixed version):

1. **GSO 382:2021** — Middle East, primary (`reference_db/gso_mrl_2021.parquet`).
2. **EU — Reg. (EC) 396/2005** — fallback (`reference_db/eu_mrl.parquet`, optional).
3. **default 0.01 mg/kg** — when neither source lists the (substance, commodity) pair.

`ReferenceIndex` takes the sources in order and returns the first hit, so GSO
overrides EU for the same pair. Every verdict records which source supplied the
MRL (shown as a pill in the results table and in the CSV).

### The EU snapshot (shipped)

`reference_db/eu_mrl.parquet` is a dated snapshot of the **official EU open-data
MRL dataset** (299,303 currently-applicable limits, 667 substances × 304 products,
version `v3.0-2026-12`). Source: the European Commission SANTE datalake —

```
https://api.datalake.sante.service.ec.europa.eu/sante/pesticides/pesticide-residues-mrls-download?language_code=EN&format=csv&api-version=v3.0
```

It's a large (~150 MB) slow download that includes historical regulation versions;
`build_eu_mrl.py` ingests it and keeps only `applicability_text == "Applicable"`:

```bash
# download the CSV once (slow; ~12 min), then:
microbiology/.venv/bin/python chemistry/pesticide_check/scripts/build_eu_mrl.py <eu_download.csv> v3.0-<yyyy-mm>
# -> rewrites reference_db/eu_mrl.parquet; the checker auto-loads it as the fallback.
```

The importer auto-detects the datalake NDJSON/CSV (fields `pesticide_residue_name`,
`product_name`, `mrl_value_only`, `mrl_lod`) and also accepts a generic
Pesticide/Product/MRL export. To refresh, re-download and re-run with a new version
tag. **Caveat:** EU names specific products ("Watermelons", "Kumquats") while GSO
uses Codex groups ("Citrus fruits"); EU is consulted when the matched commodity name
exists in the EU set. Grow `gso_commodity_map.csv` (and, later, a GSO↔EU commodity
crosswalk) to widen EU coverage. UK (phase 3) follows the same snapshot pattern.
