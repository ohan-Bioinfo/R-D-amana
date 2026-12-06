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

### Importing the EU snapshot

The EU database is a rate-limited SPA whose own UI **exports to `.xlsx`** — so EU
data enters as a file, exactly like GSO (PDF → CSV):

```bash
# export the EU MRLs from the EU Pesticides DB UI, then:
microbiology/.venv/bin/python chemistry/pesticide_check/scripts/build_eu_mrl.py <eu_export.xlsx> 2026-12
# -> writes reference_db/eu_mrl.parquet; the checker picks it up automatically.
```

Headers are matched by alias (Pesticide/Substance, Product/Commodity, MRL). **Caveat:**
EU names specific products ("Apples") where GSO uses Codex groups ("Pome fruits");
grow `gso_commodity_map.csv` to bridge both as EU data lands. UK (phase 3) is a
scrape-only register and follows the same snapshot pattern.
