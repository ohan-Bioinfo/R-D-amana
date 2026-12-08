function startDashboard(PAYLOAD) {
const COLS = {};
PAYLOAD.data.cols.forEach((c, i) => { COLS[c] = i; });
const ROWS = PAYLOAD.data.rows;
const FACETS = PAYLOAD.facets;
// Fill the masthead build stamp from the payload (the standalone report used to
// stamp it into the HTML at build time; the app reads it from the payload).
const _bs = document.getElementById('build-stamp');
if (_bs && PAYLOAD.generated_at) _bs.textContent = PAYLOAD.generated_at;

// Severity = 'none' was dropped at data-load (user direction 2026-06-14).
// Only the 3 actual severity tiers remain. Colors picked for strong visual
// separation: bright yellow → orange → deep red, so each tier is obvious
// even in stacked bars at small sizes.
const SEVERITY_COLOR = {
  indicator_only: '#70a5d9',   // kit light blue — lowest severity
  pathogen:       '#5a275e',   // kit bright purple — single pathogen
  multi_pathogen: '#431a44'    // kit dark purple — most serious
};
const SEVERITY_ORDER = ['indicator_only', 'pathogen', 'multi_pathogen'];
// Per-year accent colours (brand kit 2026-08-27: light blue / brand green).
// Any year not listed here falls back to the darker brand blue — covers
// future years without code changes. Keep keys as numeric type so
// state.years (which stores numbers) can index this dict.
const YEAR_COLOR = { 2024: '#70a5d9', 2025: '#0f6a47' };
const YEAR_COLOR_DEFAULT = '#3e6d9e';
const yearColor = y => YEAR_COLOR[y] || YEAR_COLOR_DEFAULT;
const yearBadgeClass = y => 'y' + String(y).slice(2);   // 2023 → 'y23', 2024 → 'y24', 2025 → 'y25'
const DOW_LABELS = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
const PLOTLY_CONFIG = { responsive: true, scrollZoom: true, displayModeBar: 'hover',
  displaylogo: false, doubleClick: 'reset',
  modeBarButtonsToRemove: ['lasso2d', 'select2d', 'autoScale2d', 'toggleSpikelines'] };

// Human-readable labels for raw internal codes that appear in filter chips
// and chart axes. Keys must match the raw values stored in the payload.
const SEVERITY_LABEL = {
  indicator_only: 'Indicator only',
  pathogen:       'Pathogen',
  multi_pathogen: 'Multi-pathogen',
};
const SAMPLE_TYPE_LABEL = {
  produce:             'Fruit & Vegetables',
  dairy:               'Dairy',
  sauce_condiment:     'Sauces & Condiments',
  prepared_meal:       'Ready-to-Eat Meals',
  raw_meat:            'Raw Meat & Poultry',
  cooked_meat_poultry: 'Cooked Meat & Poultry',
  fish:                'Fish & Seafood',
  egg:                 'Egg & Egg Products',
  cereals:             'Cereals & Legumes',
  sweets_bakery:       'Sweets & Bakery',
  beverage:            'Beverages',
  water:               'Drinking Water',
  swab:                'Environmental Swabs',
  animal_feed:         'Animal Feed',
  fats_oils:           'Fats & Oils',
  other:               'Other / Unclassified',
};

// Reverse lookup so chart clicks on human-readable labels can resolve back
// to the raw state values used by the filter chips.
const LABEL_TO_RAW = {};
Object.entries(SEVERITY_LABEL).forEach(([k, v]) => LABEL_TO_RAW[v] = k);
Object.entries(SAMPLE_TYPE_LABEL).forEach(([k, v]) => LABEL_TO_RAW[v] = k);

// Pre-compute pathogen/indicator sets so filter logic is O(1) per row.
const PATHOGEN_SET = new Set(FACETS.test_classes.pathogen);
const INDICATOR_SET = new Set(FACETS.test_classes.indicator);
const EXCLUDE = FACETS.exclude_constants;
const TBC_SET = new Set(EXCLUDE.tbc_names);
const YM_SET = new Set(EXCLUDE.yeast_mould_names);
const RAW_MEAT_TYPES = new Set(EXCLUDE.raw_meat_sample_types);
const ANIMAL_FEED_TYPES = new Set(EXCLUDE.animal_feed_sample_types);

// Special token used inside the microbe chip set to mean "any indicator failure".
const INDICATOR_TOKEN = '__INDICATOR__';

const state = {
  years: new Set(),               // empty = all years
  date_from: FACETS.date_min,
  date_to: FACETS.date_max,
  compliance: new Set(),
  sector: new Set(),
  severity: new Set(),
  gso_category: new Set(),
  microbe: new Set(),             // Set of pathogen names + optional INDICATOR_TOKEN; empty = no constraint
  min_vol: 1,                     // Min Facility/Chain volume threshold (1 = no constraint)
  pathogen_only: false,
  repeat_only: false,
  exclude_raw_meat: false,        // restored 2026-06-18: meat-sample noise distorts pathogen rates
  show_facility: true,            // Toggle establishment/facility names visibility
};

const COMPLIANCE_OPTIONS = ['Compliant', 'Non-compliant', 'Unknown'];

function buildChips(parentId, items, stateKey, valueMap, labelMap) {
  const parent = document.getElementById(parentId);
  parent.innerHTML = '';
  items.forEach(it => {
    const el = document.createElement('div');
    el.className = 'chip';
    const v = valueMap ? valueMap(it) : it;
    el.textContent = labelMap ? (labelMap[it] || it) : it;
    el.dataset.value = v;
    el.title = it;  // raw value as tooltip so long labels stay discoverable
    const _cn = document.createElement('span');   // live-count badge (2026-08-27)
    _cn.className = 'chip-n';
    el.appendChild(_cn);
    el.addEventListener('click', () => {
      el.classList.toggle('active');
      if (state[stateKey].has(v)) state[stateKey].delete(v);
      else state[stateKey].add(v);
      applyFilters();
    });
    parent.appendChild(el);
  });
}

// Live count badge inside a filter chip; zero-count chips dim. (2026-08-27)
function setChipCount(el, n) {
  let b = el.querySelector('.chip-n');
  if (!b) { b = document.createElement('span'); b.className = 'chip-n'; el.appendChild(b); }
  b.textContent = n.toLocaleString();
  el.classList.toggle('chip-zero', n === 0);
}

// Cross-filter: a chart click toggles the SAME state Set the manual chips use,
// then re-syncs that dimension's chip so the UI matches, then re-renders.
function crossFilter(parentId, stateKey, value) {
  if (value == null || value === '') return;
  const set = state[stateKey];
  const raw = LABEL_TO_RAW[value] || value;
  const v = (stateKey === 'years') ? parseInt(raw, 10) : raw;
  if (set.has(v)) set.delete(v); else set.add(v);
  const parent = document.getElementById(parentId);
  if (parent) parent.querySelectorAll('.chip').forEach(el => {
    const cv = (stateKey === 'years') ? parseInt(el.dataset.value, 10) : el.dataset.value;
    if (cv === v) el.classList.toggle('active', set.has(v));
  });
  applyFilters();
}

// Encode the non-default parts of `state` into a compact URL-hash body.
function serializeState() {
  const p = [];
  const setParam = (k, s) => { if (s && s.size) p.push(k + '=' + Array.from(s).map(encodeURIComponent).join(',')); };
  setParam('y', state.years); setParam('comp', state.compliance); setParam('sec', state.sector);
  setParam('sev', state.severity); setParam('gso', state.gso_category); setParam('mic', state.microbe);
  if (state.pathogen_only) p.push('path=1');
  if (state.repeat_only) p.push('rep=1');
  if (state.exclude_raw_meat) p.push('xmeat=1');
  if (state.date_from && state.date_from !== FACETS.date_min) p.push('df=' + encodeURIComponent(state.date_from));
  if (state.date_to && state.date_to !== FACETS.date_max) p.push('dt=' + encodeURIComponent(state.date_to));
  if (state.min_vol > 1) p.push('mv=' + state.min_vol);
  if (window.__activeTab && window.__activeTab !== 'overview') p.push('tab=' + window.__activeTab);
  return p.join('&');
}

// Push `state` INTO the DOM controls (inverse of the click handlers). Used after
// deserializeState and after a bookmark sets state programmatically.
function syncAllChips() {
  const map = { f_year:'years', f_compliance:'compliance', f_sector:'sector',
                f_severity:'severity', f_gso_category:'gso_category', f_microbe:'microbe' };
  Object.entries(map).forEach(([pid, key]) => {
    const parent = document.getElementById(pid); if (!parent) return;
    parent.querySelectorAll('.chip').forEach(el => {
      const v = (key === 'years') ? parseInt(el.dataset.value, 10) : el.dataset.value;
      el.classList.toggle('active', state[key].has(v));
    });
  });
  document.getElementById('f_date_from').value = state.date_from;
  document.getElementById('f_date_to').value = state.date_to;
  const pt = document.getElementById('t_pathogen'); if (pt) pt.classList.toggle('active', state.pathogen_only);
  const rp = document.getElementById('t_repeat'); if (rp) rp.classList.toggle('active', state.repeat_only);
  const xm = document.getElementById('x_raw_meat'); if (xm) xm.classList.toggle('active', state.exclude_raw_meat);
  const mvEl = document.getElementById('f_min_vol');
  if (mvEl) { mvEl.value = state.min_vol; const mvl = document.getElementById('val_min_vol'); if (mvl) mvl.textContent = String(state.min_vol); }
}

// One-click preset views. Each clears state, sets its combo, syncs UI, re-renders.
function applyBookmark(name) {
  state.years.clear(); state.compliance.clear(); state.sector.clear();
  state.severity.clear(); state.gso_category.clear(); state.microbe.clear();
  state.pathogen_only = false; state.repeat_only = false; state.exclude_raw_meat = false;
  state.min_vol = 1;
  state.date_from = FACETS.date_min; state.date_to = FACETS.date_max;
  if (name === 'path2025') { state.years.add(2025); state.pathogen_only = true; }
  else if (name === 'central') { state.sector.add('Central'); }
  else if (name === 'noncomp') { state.compliance.add('Non-compliant'); }
  else if (name === 'rte') { state.gso_category.add('Ready to Eat Foods'); }
  document.body.classList.remove('nav-open');   // quick views live in the sidebar drawer
  syncAllChips();
  applyFilters();
}

function hashString(s) {
  let h = 0;
  for (let i = 0; i < String(s || '').length; i++) h = (Math.imul(31, h) + String(s).charCodeAt(i)) | 0;
  return Math.abs(h);
}

function toggleFacilityNames() {
  state.show_facility = !state.show_facility;
  const btn = document.getElementById('btn_toggle_facility');
  if (btn) {
    btn.classList.toggle('active', state.show_facility);
    btn.textContent = state.show_facility ? 'إظهار أسماء المنشآت (Show Names)' : 'إخفاء أسماء المنشآت (Hide Names)';
    btn.style.background = state.show_facility ? 'var(--gold-200)' : 'var(--sand-200)';
    btn.style.color = state.show_facility ? 'var(--gold-800)' : 'var(--muted)';
  }
  applyFilters();
  if (typeof renderModalTable === 'function' && document.getElementById('records_modal') && document.getElementById('records_modal').style.display !== 'none') {
    renderModalTable();
  }
}

// Copy the current shareable view link (URL + hash) to the clipboard.
function copyViewLink() {
  const url = location.href;
  const done = () => { const b = document.getElementById('btn_copy_link');
    const t = b.textContent; b.textContent = 'copied ✓'; setTimeout(() => b.textContent = t, 1500); };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(url).then(done).catch(() => window.prompt('Copy this view link:', url));
  } else {
    const i = document.createElement('input'); i.value = url; document.body.appendChild(i);
    i.select(); try { document.execCommand('copy'); done(); } catch (_) { window.prompt('Copy this view link:', url); }
    document.body.removeChild(i);
  }
}

// Restore `state` from a URL-hash body. Unknown tokens are ignored (never throw).
function deserializeState(hash) {
  if (!hash || hash === '#') return;
  const params = new URLSearchParams(hash.replace(/^#/, ''));
  const load = (key, sk, valid, cast) => {
    const raw = params.get(key); if (!raw) return;
    raw.split(',').forEach(v0 => { const v = decodeURIComponent(v0);
      if (valid && !valid.has(cast ? cast(v) : v)) return;
      state[sk].add(cast ? cast(v) : v); });
  };
  load('y', 'years', new Set((FACETS.years || []).map(Number)), v => parseInt(v, 10));
  load('comp', 'compliance', new Set(COMPLIANCE_OPTIONS));
  load('sec', 'sector', new Set(FACETS.sectors || []));
  load('sev', 'severity', new Set(FACETS.severity || []));
  load('gso', 'gso_category', new Set(FACETS.gso_categories || []));
  const mic = params.get('mic');
  if (mic) mic.split(',').forEach(v0 => { const v = decodeURIComponent(v0);
    if (v === INDICATOR_TOKEN || PATHOGEN_SET.has(v) || INDICATOR_SET.has(v)) state.microbe.add(v); });
  if (params.get('path') === '1') state.pathogen_only = true;
  if (params.get('rep') === '1') state.repeat_only = true;
  if (params.get('xmeat') === '1') state.exclude_raw_meat = true;
  const df = params.get('df'); if (df) state.date_from = decodeURIComponent(df);
  const dt = params.get('dt'); if (dt) state.date_to = decodeURIComponent(dt);
  const mv = params.get('mv'); if (mv) state.min_vol = Math.max(1, parseInt(mv, 10) || 1);
  syncAllChips();
  const _tab = params.get('tab');
  if (_tab && document.querySelector('.tabpanel[data-tab="' + _tab + '"]')) showTab(_tab);
  // GSO-only focus view: hide the multi-tab chrome, show just GSO & Quality.
  if (params.get('focus')) {
    document.body.classList.add('focus-gso');
    showTab('gso');
  }
}

document.getElementById('f_date_from').value = FACETS.date_min;
document.getElementById('f_date_to').value = FACETS.date_max;
document.getElementById('f_date_from').addEventListener('change', e => {
  state.date_from = e.target.value; applyFilters();
});
document.getElementById('f_date_to').addEventListener('change', e => {
  state.date_to = e.target.value; applyFilters();
});

buildChips('f_year',          FACETS.years.map(y => String(y)), 'years', v => parseInt(v, 10));
buildChips('f_compliance',    COMPLIANCE_OPTIONS,                'compliance');
buildChips('f_sector',        FACETS.sectors,                    'sector');
buildChips('f_severity',      FACETS.severity,                   'severity', null, SEVERITY_LABEL);
buildChips('f_gso_category',  FACETS.gso_categories || [],       'gso_category');

document.querySelectorAll('#bookmark_bar [data-bm]').forEach(b =>
  b.addEventListener('click', () => applyBookmark(b.dataset.bm)));
document.getElementById('btn_copy_link').addEventListener('click', copyViewLink);

// Microbe chips: one per pathogen (frequency-ordered) + a final
// 'Indicator' chip representing the whole indicator class. OR semantics — selecting
// multiple chips keeps samples that match ANY of them.
// Live count badges are refreshed on every applyFilters with the microbe group
// itself EXCLUDED from the scope, so other organisms' counts stay visible while
// one is selected (consistent with the other chip groups, 2026-08-27).
// A sample counts once per organism it failed.
function refreshMicrobeChipCounts(rowsScope) {
  const live = new Map();
  let indAny = 0;
  for (const r of rowsScope) {
    const seen = new Set();
    let hasInd = false;
    for (const t of (r[COLS.failed_tests] || [])) {
      if (!seen.has(t)) {
        seen.add(t);
        live.set(t, (live.get(t) || 0) + 1);
      }
      if (INDICATOR_SET.has(t)) hasInd = true;
    }
    if (hasInd) indAny++;
  }
  document.querySelectorAll('#f_microbe .chip').forEach(el => {
    const name = el.dataset.value;
    const n = name === INDICATOR_TOKEN ? indAny : (live.get(name) || 0);
    setChipCount(el, n);
    el.title = n === 0
      ? 'No failures of this organism in the current view — clicking returns 0 rows.'
      : n.toLocaleString() + ' samples failed this organism in the current view.';
  });
}

(function buildMicrobeChips() {
  const parent = document.getElementById('f_microbe');
  parent.innerHTML = '';
  function addChipGroup(label, chips, accentColor) {
    const header = document.createElement('div');
    header.style.width = '100%';
    header.style.fontSize = '10px';
    header.style.textTransform = 'uppercase';
    header.style.letterSpacing = '0.5px';
    header.style.color = accentColor;
    header.style.fontWeight = '600';
    header.style.marginTop = '6px';
    header.textContent = label;
    parent.appendChild(header);
    chips.forEach(p => {
      const el = document.createElement('div');
      el.className = 'chip';
      // Label is the organism name; the live count lives in the badge span
      // (updated by refreshMicrobeChipCounts on every filter change).
      el.textContent = p.name;
      setChipCount(el, p.count);
      el.dataset.value = p.name;
      // Tooltip uses only our data
      el.title = p.count === 0
        ? 'No failures of this organism in the current view — clicking returns 0 rows.'
        : `${p.count} samples failed this organism in the current view.`;
      el.addEventListener('click', () => {
        el.classList.toggle('active');
        if (state.microbe.has(p.name)) state.microbe.delete(p.name);
        else state.microbe.add(p.name);
        applyFilters();
      });
      parent.appendChild(el);
    });
  }
  addChipGroup('Pathogens', FACETS.pathogen_chips, '#431a44');
  addChipGroup('Indicators (each individually clickable)', FACETS.indicator_chips || [], '#3e6d9e');
  // 'Indicator (any)' meta-chip — OR across all indicators
  const indSection = document.createElement('div');
  indSection.style.width = '100%';
  indSection.style.fontSize = '10px';
  indSection.style.textTransform = 'uppercase';
  indSection.style.letterSpacing = '0.5px';
  indSection.style.color = '#3e6d9e';
  indSection.style.fontWeight = '600';
  indSection.style.marginTop = '6px';
  indSection.textContent = 'Class meta-chip';
  parent.appendChild(indSection);
  const ind = document.createElement('div');
  ind.className = 'chip';
  ind.textContent = 'Any indicator-class failure';
  ind.dataset.value = INDICATOR_TOKEN;
  ind.title = 'Shortcut: samples with at least one indicator failure (Total Bacterial Count, Coliforms, Enterobacteriaceae, Yeasts & Moulds)';
  ind.addEventListener('click', () => {
    ind.classList.toggle('active');
    if (state.microbe.has(INDICATOR_TOKEN)) state.microbe.delete(INDICATOR_TOKEN);
    else state.microbe.add(INDICATOR_TOKEN);
    applyFilters();
  });
  parent.appendChild(ind);
})();

// Sub-municipality filter removed 2026-07-16 — geography is now sector-level
// (5 sectors + Special), matching the Annual Report.

// GSO product multi-select removed 2026-06-18; its state/reset stub removed
// 2026-07-16. Filter on GSO category (which spans both years) instead.

document.getElementById('t_pathogen').addEventListener('click', e => {
  e.target.classList.toggle('active');
  state.pathogen_only = e.target.classList.contains('active');
  applyFilters();
});
document.getElementById('t_repeat').addEventListener('click', e => {
  e.target.classList.toggle('active');
  state.repeat_only = e.target.classList.contains('active');
  applyFilters();
});
document.getElementById('x_raw_meat').addEventListener('click', e => {
  e.target.classList.toggle('active');
  state.exclude_raw_meat = e.target.classList.contains('active');
  applyFilters();
});

document.getElementById('btn_reset').addEventListener('click', () => {
  state.years.clear();
  state.date_from = FACETS.date_min;
  state.date_to = FACETS.date_max;
  state.compliance.clear();
  state.severity.clear(); state.sector.clear(); state.microbe.clear();
  state.gso_category.clear();
  state.pathogen_only = false; state.repeat_only = false;
  state.exclude_raw_meat = false;
  state.min_vol = 1;
  document.getElementById('f_date_from').value = FACETS.date_min;
  document.getElementById('f_date_to').value = FACETS.date_max;
  syncAllChips();
  applyFilters();
});

function rowHasTestIn(row, set) {
  const tests = row[COLS.failed_tests] || [];
  for (const t of tests) if (set.has(t)) return true;
  return false;
}

// Each chip-set / multi-select filter is "include row iff its column value is
// in the selected set (empty set = no constraint)". Same logic for 8 filters.
const CHIP_FILTERS = [
  { state_key: 'years',        col_key: 'year' },
  { state_key: 'sector',       col_key: 'sector' },
  { state_key: 'severity',     col_key: 'severity' },
  { state_key: 'gso_category', col_key: 'gso_category' },
];

// Boolean quick toggles. When the toggle is on, the row must satisfy `test`.
const SHOW_ONLY_TOGGLES = [
  { state_key: 'pathogen_only',         test: r => r[COLS.pathogen] === 1 },
  { state_key: 'repeat_only',           test: r => (r[COLS.ro_count] || 0) >= 2 },
];

// Exclusion toggles. The raw-meat one was brought back 2026-06-18 because
// meat sample volume was inflating pathogen rates (Salmonella in particular).
// `sample_type` now carries the GSO category name, so the check is on that.
const EXCLUDE_TOGGLES = [
  { state_key: 'exclude_raw_meat',
    test: r => r[COLS.gso_category] === 'Meat, Poultry and its Products' },
];

// Render one removable pill per active constraint into #active_filters. Each
// pill's × removes just that value (then re-syncs chips + re-applies), so users
// can peel back individual filters — especially handy after cross-filtering by
// clicking charts. (enhancement 2026-08-20)
function renderActiveFilters() {
  const host = document.getElementById('active_filters');
  if (!host) return;
  const pills = [];
  const add = (k, label, onRemove) => pills.push({ k, label, onRemove });
  state.years.forEach(y => add('Year', String(y), () => state.years.delete(y)));
  state.compliance.forEach(c => add('Compliance', c, () => state.compliance.delete(c)));
  state.sector.forEach(s => add('Sector', s, () => state.sector.delete(s)));
  state.severity.forEach(s => add('Severity', SEVERITY_LABEL[s] || s, () => state.severity.delete(s)));
  state.gso_category.forEach(g => add('Category', g, () => state.gso_category.delete(g)));
  state.microbe.forEach(m => add('Organism',
    m === INDICATOR_TOKEN ? 'Any indicator failure' : m, () => state.microbe.delete(m)));
  if (state.pathogen_only) add('Only', 'Pathogen failures', () => { state.pathogen_only = false; });
  if (state.repeat_only) add('Only', 'Repeat offenders (≥2)', () => { state.repeat_only = false; });
  if (state.exclude_raw_meat) add('Exclude', 'Meat & poultry', () => { state.exclude_raw_meat = false; });
  if (state.min_vol > 1) add('Min volume', '≥ ' + state.min_vol + ' per facility', () => { state.min_vol = 1; });
  if (state.date_from !== FACETS.date_min || state.date_to !== FACETS.date_max) {
    add('Date', state.date_from + ' → ' + state.date_to, () => {
      state.date_from = FACETS.date_min; state.date_to = FACETS.date_max;
    });
  }
  host.querySelectorAll('.af-pill, .af-clear').forEach(el => el.remove());
  if (!pills.length) { host.style.display = 'none'; return; }
  host.style.display = 'flex';
  pills.forEach(p => {
    const el = document.createElement('span');
    el.className = 'af-pill';
    const kEl = document.createElement('span'); kEl.className = 'af-k'; kEl.textContent = p.k;
    const vEl = document.createElement('span'); vEl.className = 'af-v'; vEl.textContent = p.label; vEl.title = p.label;
    const x = document.createElement('button');
    x.className = 'af-x'; x.type = 'button'; x.textContent = '×'; x.title = 'Remove this filter';
    x.addEventListener('click', () => { p.onRemove(); syncAllChips(); applyFilters(); });
    el.appendChild(kEl); el.appendChild(vEl); el.appendChild(x);
    host.appendChild(el);
  });
  const clr = document.createElement('button');
  clr.className = 'af-clear'; clr.type = 'button'; clr.textContent = 'clear all';
  clr.addEventListener('click', () => document.getElementById('btn_reset').click());
  host.appendChild(clr);
}

function applyFilters() {
  const cD = COLS.date, cF = COLS.failure;
  const fCo = state.compliance;
  const fMicro = state.microbe;
  const dFrom = state.date_from, dTo = state.date_to;

  // Compliance (three-state chip group: Compliant / Non-compliant / Unknown).
  // Selecting all three is the same as selecting none (no filter).
  const wantCompliant = fCo.has('Compliant');
  const wantNoncompliant = fCo.has('Non-compliant');
  const wantUnknown = fCo.has('Unknown');
  const complianceActive = fCo.size > 0 && fCo.size < 3;

  // Microbe chip filter: OR across selected pathogen chips PLUS the
  // INDICATOR_TOKEN meta-chip (any indicator-class failure).
  const microbePathogens = new Set();
  let wantIndicatorClass = false;
  for (const v of fMicro) {
    if (v === INDICATOR_TOKEN) wantIndicatorClass = true;
    else microbePathogens.add(v);
  }
  const microActive = fMicro.size > 0;

  // Pre-bind active filters to skip empty-state checks in the hot path.
  const activeChips = CHIP_FILTERS.filter(f => state[f.state_key].size > 0)
    .map(f => ({ key: f.state_key, set: state[f.state_key], col: COLS[f.col_key] }));
  const activeShowOnly = SHOW_ONLY_TOGGLES.filter(t => state[t.state_key]);
  const activeExcludes = EXCLUDE_TOGGLES.filter(t => state[t.state_key]);

  // --- year-aware UI: hide cards whose required source years are all
  // excluded by the current year chip selection. data-needs-year may list
  // a single year ("2025") or a comma-separated set ("2023,2025") — the
  // card is shown as long as ANY of its required years is in the active
  // selection (or when no year chip is active at all).
  const activeYears = state.years;  // Set of selected year integers
  document.querySelectorAll('.card[data-needs-year]').forEach(card => {
    const needed = card.dataset.needsYear.split(',').map(s => parseInt(s.trim(), 10));
    const hide = activeYears.size > 0 && !needed.some(y => activeYears.has(y));
    card.classList.toggle('hidden-by-year', hide);
  });

  // --- filter status pill + Reset button enable/disable
  let activeCount = 0;
  if (state.years.size > 0) activeCount++;
  if (state.compliance.size > 0) activeCount++;
  if (state.severity.size > 0) activeCount++;
  if (state.sector.size > 0) activeCount++;
  if (state.gso_category.size > 0) activeCount++;
  if (state.microbe.size > 0) activeCount++;
  if (state.pathogen_only) activeCount++;
  if (state.repeat_only) activeCount++;
  if (state.exclude_raw_meat) activeCount++;
  if (state.date_from !== FACETS.date_min || state.date_to !== FACETS.date_max) activeCount++;
  if (state.min_vol > 1) activeCount++;
  const pill = document.getElementById('filter_status');
  const btn  = document.getElementById('btn_reset');
  if (activeCount === 0) {
    pill.textContent = 'All filters cleared';
    pill.classList.remove('active');
    btn.disabled = true;
  } else {
    pill.textContent = activeCount + ' filter' + (activeCount === 1 ? '' : 's') + ' active';
    pill.classList.add('active');
    btn.disabled = false;
  }
  renderActiveFilters();

  // ─── Single filter tier (2026-07-16) ────────────────────────────────────
  // Every active filter — year, date, compliance, sector, gso_category,
  // severity, microbe, pathogen_only, repeat_only, exclude_raw_meat —
  // contributes to ONE `rowsFiltered` set that feeds every
  // chart and KPI. (Replaces the old scope/slice/active split, where severity
  // and microbe drove only 5 of 15 figures and appeared to do nothing.)
  // `skipKey` (2026-08-27): when set, that one chip group is ignored — used by
  // the live chip counts so each group's badges reflect every filter but its own.
  function isPass(r, skipKey) {
    if (r[cD] && (r[cD] < dFrom || r[cD] > dTo)) return false;
    if (skipKey !== 'compliance' && complianceActive) {
      const status = r[cF] === 1 ? 'Non-compliant' : r[cF] === 0 ? 'Compliant' : 'Unknown';
      if (!fCo.has(status)) return false;
    }
    for (const f of activeChips) {
      if (f.key === skipKey) continue;
      if (!f.set.has(r[f.col])) return false;
    }
    for (const e of activeExcludes) if (e.test(r)) return false;
    for (const t of activeShowOnly) if (!t.test(r)) return false;
    if (skipKey !== 'microbe' && microActive) {
      let m = false;
      const tests = r[COLS.failed_tests] || [];
      for (const t of tests) {
        if (microbePathogens.has(t)) { m = true; break; }
        if (wantIndicatorClass && INDICATOR_SET.has(t)) { m = true; break; }
      }
      if (!m) return false;
    }
    return true;
  }

  let rowsFiltered = ROWS.filter(isPass);
  const minVol = state.min_vol || 1;   // source of truth is state (kept in sync by the slider + reset/bookmarks)
  if (minVol > 1) {
    const facCounts = new Map();
    for (const r of rowsFiltered) {
      const f = r[COLS.facility] || r[COLS.chain] || 'other';
      facCounts.set(f, (facCounts.get(f) || 0) + 1);
    }
    rowsFiltered = rowsFiltered.filter(r => {
      const f = r[COLS.facility] || r[COLS.chain] || 'other';
      return (facCounts.get(f) || 0) >= minVol;
    });
  }

  // Filter banner: show whenever any filter is active.
  const anyActive = activeChips.length > 0 || complianceActive || microActive
                  || activeShowOnly.length > 0 || activeExcludes.length > 0
                  || state.min_vol > 1
                  || state.date_from !== FACETS.date_min || state.date_to !== FACETS.date_max;
  const banner = document.getElementById('slice-banner');
  if (banner) {
    if (anyActive) {
      banner.style.display = 'block';
      banner.innerHTML = '<b>Filter active:</b> '
        + rowsFiltered.length.toLocaleString() + ' of ' + ROWS.length.toLocaleString()
        + ' samples match the current filters — every chart and KPI reflects them.';
    } else {
      banner.style.display = 'none';
    }
  }

  // ─── Live counts on every chip group (2026-08-27) ─────────────────────────
  // Each group's badges count rows passing ALL filters EXCEPT that group, so a
  // chip shows what clicking it would add under the current view. The min-volume
  // slider is deliberately not reflected (facility-level threshold, not a facet).
  const _countScope = {};
  function scopeExcluding(k) {
    if (!_countScope[k]) _countScope[k] = ROWS.filter(r => isPass(r, k));
    return _countScope[k];
  }
  function countGroup(parentId, skipKey, valFn, numeric) {
    const parent = document.getElementById(parentId); if (!parent) return;
    const counts = new Map();
    for (const r of scopeExcluding(skipKey)) {
      const v = valFn(r);
      counts.set(v, (counts.get(v) || 0) + 1);
    }
    parent.querySelectorAll('.chip').forEach(el => {
      const v = numeric ? parseInt(el.dataset.value, 10) : el.dataset.value;
      setChipCount(el, counts.get(v) || 0);
    });
  }
  countGroup('f_year', 'years', r => r[COLS.year], true);
  countGroup('f_compliance', 'compliance',
    r => r[cF] === 1 ? 'Non-compliant' : r[cF] === 0 ? 'Compliant' : 'Unknown');
  countGroup('f_sector', 'sector', r => r[COLS.sector]);
  countGroup('f_severity', 'severity', r => r[COLS.severity]);
  countGroup('f_gso_category', 'gso_category', r => r[COLS.gso_category]);
  refreshMicrobeChipCounts(scopeExcluding('microbe'));

  renderAll(rowsFiltered);
  const _hash = serializeState();
  history.replaceState(null, '', _hash ? '#' + _hash : location.pathname + location.search);
}

function groupBy(rows, keyFn) {
  const m = new Map();
  for (const r of rows) {
    const k = keyFn(r);
    if (k === null || k === undefined) continue;
    if (!m.has(k)) m.set(k, []);
    m.get(k).push(r);
  }
  return m;
}
function pct(num, den) { return den ? 100 * num / den : 0; }

// Render a Plotly chart, first clearing any empty-state message ("No … data")
// left in the mount from a previous render, so it can't sit under the bars.
// (2026-07-16 — fixes the overlap on the chains chart and any similar transition.)
// Shared figure typography — the page's Arabic font, so chart tick/label text
// (much of it Arabic) matches the rest of the page instead of falling back to
// Segoe UI. Applied centrally here so every chart is consistent.
const CHART_FONT = "'IBM Plex Sans Arabic', 'Tajawal', 'Segoe UI', Tahoma, sans-serif";
function reactChart(id, traces, layout, config) {
  const el = document.getElementById(id);
  if (el && !el.classList.contains('js-plotly-plot')) el.innerHTML = '';
  layout = layout || {};
  layout.font = layout.font || {};
  if (!layout.font.family || /Segoe/.test(layout.font.family)) layout.font.family = CHART_FONT;
  if (!layout.font.color) layout.font.color = '#3d4256';
  layout.hoverlabel = Object.assign(
    { font: { family: CHART_FONT, size: 12 }, bgcolor: '#ffffff', bordercolor: '#dde5e0' },
    layout.hoverlabel || {});
  Plotly.react(id, traces, layout, config || PLOTLY_CONFIG);
}

// ─── Apache ECharts layer (2026-09-01) ──────────────────────────────────────
// Every chart EXCEPT the map (chart_map stays Plotly scattermapbox — ECharts
// has no offline tiles) renders through reactChartE. One echarts instance per
// DOM id, created lazily; setOption(option, true) fully replaces the previous
// option (parity with Plotly.react rebuilds). Empty states call purgeChartE,
// which disposes the instance so a stale canvas can't sit under the
// "No … data" message — the mirror of the old Plotly.purge pattern.
const EC_REGISTRY = {};
// Shared chrome, mirroring what reactChart used to centralise for Plotly:
// Arabic-capable font, dark ink text, white tooltip card.
const EC_FONT = { fontFamily: CHART_FONT, color: '#1c2742' };
const EC_TOOLTIP = {
  backgroundColor: '#ffffff', borderColor: '#dde5e0', borderWidth: 1,
  textStyle: { fontFamily: CHART_FONT, fontSize: 12, color: '#1c2742' },
  confine: true,
};
const EC_LEGEND = { textStyle: { fontFamily: CHART_FONT, fontSize: 11, color: '#1c2742' } };
function ecValueAxis(extra) {
  return Object.assign({
    type: 'value',
    axisLabel: { color: '#1c2742', fontFamily: CHART_FONT },
    nameTextStyle: { color: '#1c2742', fontFamily: CHART_FONT },
    splitLine: { lineStyle: { color: '#e5e7eb' } },
    axisLine: { show: false }, axisTick: { show: false },
  }, extra || {});
}
function ecCatAxis(data, extra) {
  return Object.assign({
    type: 'category', data: data,
    axisLabel: { color: '#1c2742', fontFamily: CHART_FONT },
    splitLine: { show: false },
    axisLine: { lineStyle: { color: '#cbd5e1' } }, axisTick: { show: false },
  }, extra || {});
}
function reactChartE(id, option, opts) {
  opts = opts || {};
  const el = document.getElementById(id);
  if (!el) return null;
  // Dynamic heights: the container must carry the pixel height BEFORE
  // init/setOption, since echarts measures the box (a hidden tab measures 0
  // and is repaired by the showTab resize pass).
  if (opts.height) el.style.height = opts.height + 'px';
  let chart = EC_REGISTRY[id];
  // The drilldown rebuilds its host via innerHTML, orphaning the old instance's
  // canvas — detect a detached dom and start over.
  if (chart && (chart.isDisposed() || chart.getDom() !== el)) {
    try { chart.dispose(); } catch (e) {}
    delete EC_REGISTRY[id];
    chart = null;
  }
  if (!chart) {
    el.innerHTML = '';   // clear any empty-state message left in the mount
    chart = echarts.init(el);
    EC_REGISTRY[id] = chart;
  }
  chart.setOption(option, true);
  chart.off('click');
  if (opts.onClick) chart.on('click', p => {
    if (p.componentType === 'series') opts.onClick(p);
  });
  return chart;
}
function purgeChartE(id) {
  const c = EC_REGISTRY[id];
  if (c && !c.isDisposed()) c.dispose();
  delete EC_REGISTRY[id];
  const el = document.getElementById(id);
  if (el) el.innerHTML = '';
}
function resizeAllECharts() {
  Object.keys(EC_REGISTRY).forEach(k => {
    const c = EC_REGISTRY[k];
    try { if (c && !c.isDisposed()) c.resize(); } catch (e) {}
  });
}
// Plotly's responsive:true used to track window size; echarts needs an
// explicit nudge. Also covers the sidebar-collapse transition, which
// dispatches a window resize event after its 0.25s margin animation.
window.addEventListener('resize', resizeAllECharts);
// Sample a Plotly-style [[pos, color], ...] piecewise-linear colorscale into
// n evenly-spaced colors — lets a continuous visualMap reproduce the exact
// stop positions Plotly used (echarts spaces its inRange colors evenly).
function ecMixHex(a, b, f) {
  const pa = [1, 3, 5].map(i => parseInt(a.substr(i, 2), 16));
  const pb = [1, 3, 5].map(i => parseInt(b.substr(i, 2), 16));
  const m = pa.map((v, i) => Math.round(v + (pb[i] - v) * f));
  return 'rgb(' + m.join(',') + ')';
}
function ecSampleColorscale(stops, n) {
  const out = [];
  for (let i = 0; i < n; i++) {
    const t = i / (n - 1);
    let j = 0;
    while (j < stops.length - 2 && t > stops[j + 1][0]) j++;
    const t0 = stops[j][0], t1 = stops[j + 1][0];
    out.push(ecMixHex(stops[j][1], stops[j + 1][1], t1 > t0 ? (t - t0) / (t1 - t0) : 0));
  }
  return out;
}

function renderKpis(rowsBase) {
  // Single filter tier (2026-07-16): `rowsBase` is the one filtered set. Sample-
  // level KPIs use it directly; when a filter restricts to non-compliant samples
  // the compliance card shows a "filter mode" badge (allNonCompliant, below).
  // `rows` = the severity-event subset, used only for organism rankings.
  const rowsFull = rowsBase;
  const rows = rowsBase.filter(r => r[COLS.severity] !== 'none');

  const total          = rowsBase.length;
  const nonCompliant   = rowsBase.filter(r => r[COLS.failure] === 1).length;
  const unknownN       = rowsBase.filter(r => r[COLS.failure] === null).length;
  const compliantN     = rowsBase.filter(r => r[COLS.failure] === 0).length;
  const totalKnown     = compliantN + nonCompliant;
  const complianceRate = totalKnown > 0 ? pct(compliantN, totalKnown) : 0;
  const pathogenFails  = rowsBase.filter(r => r[COLS.pathogen] === 1).length;
  const indicatorFails = rowsBase.filter(r => r[COLS.severity] === 'indicator_only').length;
  // Total failed test results (sum of n_failed). Distinct from sample
  // count — a sample with 3 failed tests contributes 3.
  let totalFailedTests = 0;
  for (const r of rowsBase) totalFailedTests += r[COLS.n_failed] || 0;
  const testsPerNcSample = nonCompliant ? (totalFailedTests / nonCompliant) : 0;

  // Detect "100% non-compliant view" — now only triggers when the
  // microbe / pathogen-only / repeat-only filters restrict to failing
  // samples (severity filter no longer collapses Total since we use rowsBase).
  const allNonCompliant = (totalKnown > 0 && compliantN === 0);

  // --- Rankings ---
  function rankByVolume(keyIdx, rowSet) {
    const counts = new Map();
    for (const r of rowSet) {
      const k = r[keyIdx]; if (!k) continue;
      counts.set(k, (counts.get(k) || 0) + 1);
    }
    let bestK = null, bestN = 0;
    for (const [k, n] of counts) if (n > bestN) { bestN = n; bestK = k; }
    return { key: bestK, count: bestN };
  }

  // Highest-risk sector = the sector contributing the MOST non-compliant
  // samples (matches the Annual Report's framing where Central — the largest
  // sector — is the top risk). Tie-break by total volume. Min 30 samples.
  const highestRiskSector = (() => {
    const tot = new Map(), fail = new Map();
    for (const r of rowsBase) {
      const k = r[COLS.sector]; if (!k) continue;
      tot.set(k, (tot.get(k) || 0) + 1);
      if (r[COLS.failure] === 1) fail.set(k, (fail.get(k) || 0) + 1);
    }
    let best = null, bF = -1, bT = -1;
    for (const [k, t] of tot) {
      if (t < 30) continue;
      const f = fail.get(k) || 0;
      if (f > bF || (f === bF && t > bT)) { bF = f; bT = t; best = k; }
    }
    return best ? { key: best, fail: bF, total: bT, rate: 100 * bF / bT } : { key: null };
  })();
  const highestRiskChain = rankByVolume(COLS.chain, rows);     // always by volume
  // Top failing test across ALL tests (pathogens + indicators), by number of
  // failing samples — so the top test is العد الكلي (Total Count), not just the
  // top pathogen.
  const topFailingTest = (() => {
    const fail = new Map();
    for (const r of rowsBase) {
      const seen = new Set();
      for (const t of (r[COLS.failed_tests] || [])) {
        if (seen.has(t)) continue; seen.add(t);
        fail.set(t, (fail.get(t) || 0) + 1);
      }
    }
    let bestK = null, bestN = 0;
    for (const [k, n] of fail) if (n > bestN) { bestN = n; bestK = k; }
    return { key: bestK, count: bestN };
  })();

  const fmtNum  = v => v.toLocaleString();
  const truncate = (s, n) => s && s.length > n ? s.slice(0, n - 1) + '…' : (s || '—');

  // Compliance rate card: when filter restricts to non-compliant samples,
  // showing 0.0% misleads — switch to a "Filter mode" badge instead.
  // Official Annual Report compliance per year (MICRO stream), provided by
  // Muhannad. 2024 numbers are currently null because the cleaned data now
  // has 9,317 samples (vs the hardcoded 9,108) and needs reconciliation.
  const OFFICIAL_COMPLIANCE = {
    2024: { samples: null, compliant: null },
    2025: { samples: 11404, compliant: 8345 },
  };
  const _oYears = state.years.size ? Array.from(state.years) : Object.keys(OFFICIAL_COMPLIANCE).map(Number);
  let _oSamp = 0, _oComp = 0, _oPending = false;
  for (const y of _oYears) {
    const o = OFFICIAL_COMPLIANCE[y];
    if (!o) continue;
    if (o.samples == null || o.compliant == null) { _oPending = true; continue; }
    _oSamp += o.samples; _oComp += o.compliant;
  }
  const _oLabel = (state.years.size === 1) ? ('official ' + _oYears[0] + ' report') : 'official annual report';
  let officialRef = '';
  if (_oSamp) {
    officialRef = ' · ' + _oLabel + ': ' + (100 * _oComp / _oSamp).toFixed(1) + '%';
  }
  if (_oPending) {
    officialRef += ' · ' + (_oSamp ? '2024 official numbers pending reconciliation' : 'official annual report numbers pending reconciliation');
  }
  const compRateCard = allNonCompliant
    ? { label: 'Compliance rate', value: '—',
        sub: 'filter restricts view to non-compliant samples only' + officialRef,
        cls: '' }
    : { label: 'Compliance rate', value: complianceRate.toFixed(1) + '%',
        sub: fmtNum(compliantN) + ' / ' + fmtNum(totalKnown) + ' samples compliant'
             + (unknownN ? ' (' + fmtNum(unknownN) + ' unknown validity excluded)' : '')
             + officialRef,
        cls: complianceRate >= 95 ? 'good' : complianceRate >= 80 ? 'warn' : 'bad' };

  // ── Total tests done (year-aware annual throughput) ──────────────────────
  // 2024 = the REAL per-test count from our data (36,461 test records). 2025 has
  // NO per-test source in the raw (Data 2025.xlsx records only the failed test
  // per sample), so the 2025 total is taken from the official Annual Report
  // "Test" sheet. Per user direction (2026-08-27) our numbers are authoritative:
  // where the annual report disagreed with our 2024 records (36,596 vs 36,461),
  // the annual figure is adjusted DOWN to ours — no delta is shown anymore.
  // This is an annual figure — not sub-filtered by chart filters.
  const OUR_TESTS_DONE = { 2024: 36461 };        // real, our per-test data
  const OFFICIAL_TESTS_2025_TOTAL = 46309;       // official Annual Report (only 2025 test-level source)
  const _tYears = state.years.size ? Array.from(state.years) : [2024, 2025];
  let _tTotal = 0, _tFromOfficial = false;
  for (const y of _tYears) {
    if (OUR_TESTS_DONE[y] != null) _tTotal += OUR_TESTS_DONE[y];
    else if (y === 2025) { _tTotal += OFFICIAL_TESTS_2025_TOTAL; _tFromOfficial = true; }
  }
  const testsCard = {
    label: 'Total tests done',
    value: fmtNum(_tTotal),
    sub: _tFromOfficial
      ? (_tYears.length === 1
          ? 'official annual report (no per-test source in the raw 2025 data)'
          : 'annual · 2024 our per-test data, 2025 official report (no per-test source in raw)')
      : 'our per-test data',
    cls: '' };

  // ── Most-contaminated sample (single top pick, filter- & year-aware) ──────
  // The #1 of the subtype ranking, surfaced as a KPI. Ranked by non-compliant
  // COUNT (tie-break by volume) with a 5-sample floor so a 1/1 fluke can't win.
  const mostContam = (() => {
    const stat = new Map();
    for (const r of rowsBase) {
      const nm = normSubtypeName(r[COLS.sample_name]); if (!nm) continue;
      let s = stat.get(nm);
      if (!s) { s = { t: 0, nc: 0, gso: r[COLS.gso_category] }; stat.set(nm, s); }
      s.t++; if (r[COLS.failure] === 1) s.nc++;
    }
    let best = null, bn = -1, bt = 0, bg = null;
    for (const [nm, s] of stat) {
      if (s.t < 5) continue;
      if (s.nc > bn || (s.nc === bn && s.t > bt)) { bn = s.nc; bt = s.t; best = nm; bg = s.gso; }
    }
    return best ? { name: best, nc: bn, total: bt, gso: bg, rate: 100 * bn / bt } : { name: null };
  })();
  const _mcSwab = mostContam.gso === 'Environmental Swabs';
  const mostContamCard = {
    label: 'Most-contaminated sample',
    value: (_mcSwab ? '🧫 ' : '') + '<span style="font-size:14px; font-weight:600" class="ar">' + truncate(mostContam.name, 26) + '</span>',
    sub: mostContam.name
      ? fmtNum(mostContam.nc) + ' non-compliant of ' + fmtNum(mostContam.total)
        + ' (' + mostContam.rate.toFixed(1) + '%) · '
        + (_mcSwab ? 'environmental surface swab (not a food product)' : (mostContam.gso || '—'))
      : 'no sample with ≥5 in view',
    cls: mostContam.nc > 0 ? 'bad' : '' };

  // ── Single-test view: real per-test Compliant/Non-compliant split ─────────
  // The microbe chip filter keeps only samples that FAILED the selected test,
  // so the sample-level compliance cards collapse to "0 compliant / N
  // non-compliant" and look broken. When exactly one named test chip is active
  // (not the Indicator meta-chip), swap those three cards to the real per-test
  // split: 2024 from our test-level records, 2025 from the official Annual
  // Report (testStatsFor). Annual figures can't be sub-filtered, so when other
  // dimension filters are also active the sub-line says so.
  const _singleTest = (state.microbe.size === 1 && !state.microbe.has(INDICATOR_TOKEN))
    ? Array.from(state.microbe)[0] : null;
  let testSplit = null;
  if (_singleTest) {
    const _sYears = state.years.size ? Array.from(state.years).sort() : [2024, 2025];
    let _t = 0, _nc = 0, _en = null;
    const _src = [], _miss = [];
    for (const y of _sYears) {
      const st = testStatsFor(y);
      const rec = st && st.tests[_singleTest];
      if (rec) {
        _t += rec.total; _nc += rec.nc; _en = _en || rec.en;
        _src.push(st.official ? y + ' official report' : y + ' our records');
      } else _miss.push(y);
    }
    if (_src.length) {
      const _subFiltered = state.sector.size > 0 || state.severity.size > 0
        || state.gso_category.size > 0 || state.compliance.size > 0
        || state.pathogen_only || state.repeat_only || state.exclude_raw_meat
        || state.min_vol > 1
        || state.date_from !== FACETS.date_min || state.date_to !== FACETS.date_max;
      testSplit = {
        total: _t, nc: _nc, compliant: _t - _nc, en: _en || _singleTest,
        src: _src.join(' + ')
           + (_miss.length ? ' · no per-test data for ' + _miss.join(', ') : '')
           + (_subFiltered ? ' · annual figures (not sub-filtered)' : ''),
      };
    }
  }

  const cards = [
    // ── Sample-level overview (4 cards) ─────────────────────
    // With a single test chip selected the first card becomes the per-test
    // TOTAL, so Total = Compliant + Non-compliant reconcile on the same
    // basis (the failing-sample count moves to the sub-line).
    testSplit
      ? { label: 'Total tests', value: fmtNum(testSplit.total),
          sub: testSplit.en + ' · ' + fmtNum(total) + ' samples failing this test in the current view',
          cls: '' }
      : { label: 'Total samples', value: fmtNum(total),
          sub: 'across ' + new Set(rowsFull.map(r => r[COLS.year])).size + ' year(s) · matches the filter',
          cls: '' },
    testSplit
      ? { label: 'Compliant tests', value: fmtNum(testSplit.compliant),
          sub: testSplit.en + ' · ' + testSplit.src, cls: 'good' }
      : { label: 'Compliant samples', value: fmtNum(compliantN),
          sub: total > 0 ? pct(compliantN, total).toFixed(1) + '% of ' + fmtNum(total) + ' total' : 'no data',
          cls: 'good' },
    testSplit
      ? { label: 'Non-compliant tests', value: fmtNum(testSplit.nc),
          sub: testSplit.en + ' · ' + pct(testSplit.nc, testSplit.total).toFixed(1)
               + '% of ' + fmtNum(testSplit.total) + ' tests',
          cls: testSplit.nc > 0 ? 'bad' : 'good' }
      : { label: 'Non-compliant samples', value: fmtNum(nonCompliant),
          sub: total > 0 ? pct(nonCompliant, total).toFixed(1) + '% of ' + fmtNum(total) + ' total' : 'no data',
          cls: nonCompliant > 0 ? 'bad' : 'good' },
    testSplit
      ? { label: 'Test compliance rate',
          value: pct(testSplit.compliant, testSplit.total).toFixed(1) + '%',
          sub: fmtNum(testSplit.compliant) + ' / ' + fmtNum(testSplit.total) + ' '
               + testSplit.en + ' tests compliant · ' + testSplit.src,
          cls: pct(testSplit.compliant, testSplit.total) >= 95 ? 'good'
             : pct(testSplit.compliant, testSplit.total) >= 80 ? 'warn' : 'bad' }
      : compRateCard,
    // ── Severity breakdown (3 cards) ────────────────────────
    { label: 'Pathogen failures', value: fmtNum(pathogenFails),
      sub: total > 0 ? pct(pathogenFails, total).toFixed(2) + '% pathogen-failure rate — not a compliance figure' : 'no data',
      cls: pathogenFails > 0 ? 'crit' : 'good' },
    { label: 'Indicator failures', value: fmtNum(indicatorFails),
      sub: total > 0 ? pct(indicatorFails, total).toFixed(2) + '% of ' + fmtNum(total) + ' total' : 'no data',
      cls: indicatorFails > 0 ? 'warn' : 'good' },
    testsCard,
    { label: 'Total failed test results',
      value: fmtNum(totalFailedTests),
      sub: nonCompliant > 0
        ? fmtNum(nonCompliant) + ' samples · ' + testsPerNcSample.toFixed(1) + ' failed tests per non-compliant sample'
        : 'no failed tests',
      cls: '' },
    // Interactive test-count KPI removed 2026-07-16 — the estimate could not
    // compete honestly (2025 has no per-test source).
    // ── Rankings (3 cards) ──────────────────────────────────
    // "Most contaminated sample type" KPI removed 2026-06-18: it was a
    // broad GSO-category single pick (e.g. "Dairy Products") that conflicted
    // visually with the "Top 10 most-contaminated subtypes" list below
    // (specific Arabic sample names like تبولة, مسحة ثلاجة). The list is
    // the better single source of truth — same metric, better granularity.
    { label: 'Highest-risk sector',
      value: '<span style="font-size:14px; font-weight:600">' + truncate(highestRiskSector.key, 30) + '</span>',
      sub: highestRiskSector.key
        ? fmtNum(highestRiskSector.fail) + ' non-compliant of ' + fmtNum(highestRiskSector.total)
          + ' (' + highestRiskSector.rate.toFixed(1) + '%)'
        : 'no data',
      cls: '' },
    { label: 'Highest-risk chain',
      value: '<span style="font-size:14px; font-weight:600">' + (highestRiskChain.key ? (state.show_facility ? truncate(highestRiskChain.key, 30) : 'سلسلة منشآت #1') : 'no data') + '</span>',
      sub: highestRiskChain.key ? fmtNum(highestRiskChain.count) + ' non-compliant samples' : 'no data',
      cls: '' },
    { label: 'Top failing test',
      value: '<span style="font-size:14px; font-weight:600" class="ar">' + truncate(topFailingTest.key, 30) + '</span>',
      sub: topFailingTest.key
        ? fmtNum(topFailingTest.count) + ' failing samples · full rate ranking in the Official band'
        : 'no failing tests',
      cls: topFailingTest.count > 0 ? 'crit' : '' },
    mostContamCard,
  ];
  document.getElementById('kpis').innerHTML = cards.map(c =>
    '<div class="kpi ' + c.cls + '"><div class="label">' + c.label + '</div><div class="value">' + c.value + '</div><div class="sub">' + c.sub + '</div></div>'
  ).join('');
}

// Top-10 most-contaminated subtypes (grouped by sample_name + GSO category).
// Replaces the single-pick "most contaminated sample type" card so the user
// sees the actual Arabic subtype (e.g. تبولة, مسحة ثلاجة) instead of just
// the broad GSO bucket like "Dairy Products". Min 20 samples per row to
// keep statistical noise out.
// Collapse subtype-name variants so one product doesn't split across rows in
// the most-contaminated ranking — e.g. "قطع بقدونس" (parsley pieces) groups
// with "بقدونس". (Muhannad 2026-07-09)
// Explicit subtype merges — distinct spellings Muhannad confirmed are the same
// product, so they don't split across rows in the contaminant rankings. Keyed by
// the whitespace-normalised name. (سلطة حمراء حارة = سلطة حارة, both spicy salad;
// سلطة خضراء / green salad stays separate.) (2026-07-18)
const SUBTYPE_ALIASES = {
  'سلطة حمراء حارة': 'سلطة حارة',
};
function normSubtypeName(n) {
  if (!n) return n;
  let s = String(n).trim().replace(/\s+/g, ' ');
  s = s.replace(/^قطع\s+/, '');   // "pieces of X" → "X"
  if (SUBTYPE_ALIASES[s]) s = SUBTYPE_ALIASES[s];
  return s;
}
function renderTopSubtypes(rows) {
  // Single filter tier (2026-07-16): `rows` is the filtered set. When a slice-
  // type filter (microbe / pathogen-only / severity) is active, most rows are
  // failures so the non-compliance RATE degenerates to ~100% — in that mode we
  // rank subtypes by non-compliant COUNT with a lower sample floor. Otherwise we
  // rank by rate. Organism chips honour the active pathogen/microbe filter so a
  // pathogen filter never shows indicator organisms like العد الكلي.
  const microFilter = state.microbe && state.microbe.size ? state.microbe : null;
  const pathOnly = !!state.pathogen_only;
  const sliceActive = pathOnly || !!microFilter || (state.severity && state.severity.size > 0);
  const MIN_SAMPLES = sliceActive ? 5 : 20;

  const stats = new Map();   // key = normalized sample_name → {total, nc, gso, organisms}
  for (const r of rows) {
    const name = normSubtypeName(r[COLS.sample_name]);
    if (!name) continue;
    let slot = stats.get(name);
    if (!slot) {
      slot = { total: 0, nc: 0, gso: r[COLS.gso_category], organisms: new Map() };
      stats.set(name, slot);
    }
    slot.total++;
    if (!slot.gso && r[COLS.gso_category]) slot.gso = r[COLS.gso_category];
    if (r[COLS.failure] === 1) {
      slot.nc++;
      const seen = new Set();
      for (const t of (r[COLS.failed_tests] || [])) {
        if (pathOnly && !PATHOGEN_SET.has(t)) continue;
        if (microFilter && !microFilter.has(t)
            && !(microFilter.has(INDICATOR_TOKEN) && INDICATOR_SET.has(t))) continue;
        if (seen.has(t)) continue;
        seen.add(t);
        slot.organisms.set(t, (slot.organisms.get(t) || 0) + 1);
      }
    }
  }
  const items = [];
  for (const [name, s] of stats) {
    if (s.total < MIN_SAMPLES) continue;
    const orgList = Array.from(s.organisms.entries())
      .sort((a, b) => b[1] - a[1]).slice(0, 3);
    items.push({ name, total: s.total, nc: s.nc, gso: s.gso || '(uncategorised)',
                 rate: 100 * s.nc / s.total, organisms: orgList });
  }
  items.sort((a, b) => sliceActive ? (b.nc - a.nc) : (b.rate - a.rate));
  const top = items.slice(0, 10);
  const node = document.getElementById('top-subtypes');
  if (!top.length) {
    purgeChartE('top-subtypes');
    node.innerHTML = '<div class="muted" style="padding:20px">No subtypes with ≥' + MIN_SAMPLES + ' samples in current view.</div>';
    return;
  }
  const ordered = top.slice().reverse();   // first entry draws at the bottom → reverse so #1 is on top
  const barColor = it => it.rate >= 50 ? '#431a44' : it.rate >= 30 ? '#5a275e' : '#70a5d9';
  const orgStr = it => it.organisms.length
    ? it.organisms.map(([o, cnt]) => o + ' · ' + cnt).join('<br>') : '—';
  // Environmental swabs are surfaces (fridge, cutting table, hands) — not food
  // products. Tag them 🧫 so they read as surfaces where they sit next to foods.
  const isSwab = it => it.gso === 'Environmental Swabs';
  const yLabels = ordered.map(it => (isSwab(it) ? '🧫 ' : '') + it.name);
  const cd0 = ordered.map(it => isSwab(it) ? 'Environmental surface swab (not a food product)' : it.gso);
  reactChartE('top-subtypes', {
    textStyle: EC_FONT,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      '<b>' + escapeHtml(yLabels[p.dataIndex]) + '</b><br>' + escapeHtml(cd0[p.dataIndex])
      + '<br>' + Number(p.value).toFixed(1) + '% non-compliant<br>Organisms:<br>' + orgStr(ordered[p.dataIndex]) }),
    grid: { left: 6, right: 95, top: 6, bottom: 30, containLabel: true },
    xAxis: ecValueAxis({ min: 0, axisLabel: { color: '#1c2742', fontFamily: CHART_FONT, formatter: '{value}%' } }),
    yAxis: ecCatAxis(yLabels),
    series: [{
      type: 'bar', barMaxWidth: 22,
      data: ordered.map(it => ({ value: +it.rate.toFixed(2), itemStyle: { color: barColor(it) } })),
      label: { show: true, position: 'right', color: '#1c2742', fontSize: 12, fontFamily: CHART_FONT,
               formatter: p => { const it = ordered[p.dataIndex]; return it.rate.toFixed(1) + '%  (' + it.nc + '/' + it.total + ')'; } },
    }],
  }, { height: 70 + ordered.length * 34 });
}

// Top failed tests as microbes — the test-level companion to the subtype list.
// Counts, per organism/test, the number of NON-COMPLIANT samples that failed it
// (a sample failing 2 organisms counts once for each). Honours the active
// pathogen-only / microbe filter exactly like the subtype organism chips, so a
// pathogen filter shows only pathogens. Filter- and year-aware (uses `rows`).
function renderTopMicrobes(rows) {
  const microFilter = state.microbe && state.microbe.size ? state.microbe : null;
  const pathOnly = !!state.pathogen_only;
  const counts = new Map();   // organism → failing-sample count
  for (const r of rows) {
    if (r[COLS.failure] !== 1) continue;
    const seen = new Set();
    for (const t of (r[COLS.failed_tests] || [])) {
      if (pathOnly && !PATHOGEN_SET.has(t)) continue;
      if (microFilter && !microFilter.has(t)
          && !(microFilter.has(INDICATOR_TOKEN) && INDICATOR_SET.has(t))) continue;
      if (seen.has(t)) continue;
      seen.add(t);
      counts.set(t, (counts.get(t) || 0) + 1);
    }
  }
  const items = Array.from(counts.entries())
    .map(([org, n]) => ({ org, n, path: PATHOGEN_SET.has(org) }))
    .sort((a, b) => b.n - a.n).slice(0, 10);
  const node = document.getElementById('top-microbes');
  if (!items.length) {
    purgeChartE('top-microbes');
    node.innerHTML = '<div class="muted" style="padding:20px">No failed tests in current view.</div>';
    return;
  }
  const ordered = items.slice().reverse();   // #1 on top
  // Test-level reference overlay, shown when the view is a single year that has
  // per-test stats: 2024 = our own test-level records (authoritative),
  // 2025 = the official Annual Report (no per-test source in the raw data).
  const _yrs = Array.from(state.years).map(Number);
  const _onlyYear = _yrs.length === 1 ? _yrs[0] : null;
  const _stats = _onlyYear ? testStatsFor(_onlyYear) : null;
  const offOf = it => (_stats ? _stats.tests[it.org] : null);
  const _refLabel = _stats && _stats.official ? 'official ' : 'tests: ';
  const barText = ordered.map(it => {
    const o = offOf(it);
    return o ? it.n.toLocaleString() + '  · ' + _refLabel + o.nc.toLocaleString() + '/'
               + o.total.toLocaleString() + ' NC'
             : it.n.toLocaleString() + (it.path ? '  · pathogen' : '  · indicator');
  });
  const hoverRef = ordered.map(it => {
    const o = offOf(it);
    return o ? _stats.src + ' (test-level): ' + o.total.toLocaleString() + ' total · '
                + (o.total - o.nc).toLocaleString() + ' compliant · '
                + o.nc.toLocaleString() + ' non-compliant (' + (100 * o.nc / o.total).toFixed(1) + '% NC)'
              : (it.path ? 'pathogen' : 'indicator');
  });
  reactChartE('top-microbes', {
    textStyle: EC_FONT,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      '<b>' + escapeHtml(ordered[p.dataIndex].org) + '</b><br>'
      + Number(p.value).toLocaleString() + ' failing samples<br>' + escapeHtml(hoverRef[p.dataIndex]) }),
    grid: { left: 6, right: _stats ? 175 : 115, top: 6, bottom: 30, containLabel: true },
    xAxis: ecValueAxis({ min: 0 }),
    yAxis: ecCatAxis(ordered.map(it => it.org)),
    series: [{
      type: 'bar', barMaxWidth: 22,
      data: ordered.map(it => ({ value: it.n, itemStyle: { color: MICROBE_COLORS[it.org] || (it.path ? '#431a44' : '#3e6d9e') } })),
      label: { show: true, position: 'right', color: '#1c2742', fontSize: 12, fontFamily: CHART_FONT,
               formatter: p => barText[p.dataIndex] },
    }],
  }, { height: 70 + ordered.length * 34,
       onClick: p => crossFilter('f_microbe', 'microbe', p.name) });
}

// Per-test breakdown — Total / Compliant / Non-compliant / %NC per organism,
// including the zero-non-compliant tests that never appear as failing-sample
// bars above (greyed). Year-aware (2026-08-27): the 2024 block is OUR
// test-level record (authoritative — the annual report's 2024 figures are
// adjusted down to ours where they disagreed, per user direction); the 2025
// block is the official Annual Report (the raw 2025 data has no per-test
// source). These are annual figures: they follow the year filter but not the
// other filters. Compliant = Total − Non-compliant.
function renderOfficialTestTable() {
  const node = document.getElementById('official-test-table');
  if (!node) return;
  const sel = Array.from(state.years).map(Number);
  const years = (sel.length ? sel : [2024, 2025])
    .map(y => ({ y, s: testStatsFor(y) }))
    .filter(x => x.s);
  if (!years.length) { node.innerHTML = ''; return; }
  node.innerHTML = years.map(({ y, s }) => {
    const entries = Object.values(s.tests).slice().sort((a, b) => b.total - a.total);
    let tot = 0, comp = 0, nc = 0;
    for (const e of entries) { tot += e.total; comp += (e.total - e.nc); nc += e.nc; }
    const body = entries.map(e => {
      const c = e.total - e.nc;
      const rate = e.total ? (100 * e.nc / e.total).toFixed(1) : '0.0';
      const zero = e.nc === 0 ? ' style="color:var(--muted)"' : '';
      return '<tr' + zero + '><td style="text-align:left">' + escapeHtml(e.en) + '</td>'
           + '<td style="text-align:right">' + e.total.toLocaleString() + '</td>'
           + '<td style="text-align:right">' + c.toLocaleString() + '</td>'
           + '<td style="text-align:right">' + e.nc.toLocaleString() + '</td>'
           + '<td style="text-align:right">' + rate + '%</td></tr>';
    }).join('');
    const note = s.official
      ? 'Official 2025 Annual-Report <b>test</b>-level totals — the raw 2025 data has no per-test records, so these official figures are the reference. Compliant = Total − Non-compliant.'
      : 'Our ' + y + ' <b>test</b>-level records — every test result in the cleaned long data. Compliant = Total − Non-compliant.'
        + (s.noVerdict ? ' ' + s.noVerdict.toLocaleString()
          + ' records without a clean verdict (comparison-prefix / outside-GSO-method flags) are excluded.' : '');
    return '<div class="card-sub" style="margin:10px 0 6px"><b>' + y + '</b> — ' + note + '</div>'
      + '<table style="width:100%; border-collapse:collapse; font-size:12px">'
      + '<thead><tr><th style="text-align:left">Test</th><th style="text-align:right">Total</th>'
      + '<th style="text-align:right">Compliant</th><th style="text-align:right">Non-compliant</th>'
      + '<th style="text-align:right">% NC</th></tr></thead>'
      + '<tbody>' + body + '</tbody>'
      + '<tfoot><tr style="font-weight:600">'
      + '<td style="text-align:left">Total</td>'
      + '<td style="text-align:right">' + tot.toLocaleString() + '</td>'
      + '<td style="text-align:right">' + comp.toLocaleString() + '</td>'
      + '<td style="text-align:right">' + nc.toLocaleString() + '</td>'
      + '<td style="text-align:right">' + (tot ? (100 * nc / tot).toFixed(1) : '0.0') + '%</td></tr></tfoot>'
      + '</table>';
  }).join('');
}

// Distinct colour per microbe — picked to stay readable on the light theme
// and clearly different from each other. Pathogens use brand-purple shades;
// indicators use the kit's cooler greens/blues so the eye can group them.
const MICROBE_COLORS = {
  'استافيلوكوكس اورياس':    '#431a44',  // Staph aureus — pathogen, dark purple
  'السالمونيلا':            '#5a275e',  // Salmonella — pathogen, bright purple
  'ايشيريشيا كولاي':        '#4a2350',  // E. coli — pathogen, mid purple
  'باسيلس سيريس':           '#6b3572',  // Bacillus cereus — pathogen, light purple
  'العدد الكلي للبكتيريا':   '#3e6d9e',  // Total bacterial count — indicator, dark blue
  'انتيروباكتريسي':         '#70a5d9',  // Enterobacteriaceae — indicator, kit light blue
  'كوليفورم':               '#23315f',  // Coliform — indicator, kit navy
  'الخمائر والاعفان':       '#649489',  // Yeasts & moulds — indicator, kit sage
  'سيدوموناس':              '#0f6a47',  // Pseudomonas — indicator, kit green
};

// Official 2025 per-test record (Annual Report "Test" sheet), keyed by our
// canonical organism name → { en label, total tests run, non-compliant tests }.
// Compliant is derived (total − nc). Used on the failed-microbes chart AND the
// official test-level breakdown table when the view is 2025-only. Note the
// official counts are TEST-level (a sample re-tested for the same organism is
// counted each time); our bars are SAMPLE-level, so ours read a bit lower.
// All 15 organisms sum to 46,309 total / 42,098 compliant / 4,211 non-compliant.
const OFFICIAL_TESTS_2025 = {
  'العدد الكلي للبكتيريا': { en: 'Aerobic plate count',        total: 6645, nc: 1514 },
  'استافيلوكوكس اورياس':  { en: 'Staphylococcus aureus',      total: 7250, nc: 862 },
  'الخمائر والاعفان':      { en: 'Yeasts & Molds',             total: 4561, nc: 736 },
  'انتيروباكتريسي':        { en: 'Enterobacteriaceae',         total: 3784, nc: 556 },
  'ايشيريشيا كولاي':       { en: 'E. coli',                    total: 7342, nc: 264 },
  'السالمونيلا':           { en: 'Salmonella',                 total: 8305, nc: 140 },
  'كوليفورم':              { en: 'Coliforms',                  total: 778,  nc: 86 },
  'باسيلس سيريس':          { en: 'Bacillus cereus',            total: 1340, nc: 33 },
  'سيدوموناس':             { en: 'Pseudomonas aeruginosa',     total: 332,  nc: 20 },
  // Zero non-compliant in 2025 — in the official table but never appear as
  // failing-sample bars; surfaced in the breakdown table so their total/
  // compliant counts are still visible.
  'الليستيريا':            { en: 'Listeria monocytogenes',     total: 2241, nc: 0 },
  'ايشيريشيا كولاي O157':  { en: 'E. coli O157',               total: 1816, nc: 0 },
  'كلوستريديوم بيرفرنجنز': { en: 'Clostridium perfringens',    total: 1356, nc: 0 },
  'كامبيلوباكتر':          { en: 'Campylobacter jejuni',       total: 365,  nc: 0 },
  'فيبريو':                { en: 'Vibrio parahaemolyticus',    total: 150,  nc: 0 },
  'كلوستريديوم بوتولينوم': { en: 'Clostridium botulinum',      total: 44,   nc: 0 },
};

// Unified year-aware per-test statistics (2026-08-27). 2024 comes from OUR
// test-level records (payload.test_stats, computed at build time from
// data2024_long.parquet) — authoritative per user direction: where the annual
// report disagreed with our 2024 records, the annual figure is adjusted down
// to ours. 2025 is the official Annual-Report record (the raw 2025 data has
// no per-test source). English labels are shared from OFFICIAL_TESTS_2025;
// tests outside the 15 GSO organisms (e.g. Aeromonas) fall back to their
// Arabic name as the label.
function testStatsFor(year) {
  if (year === 2025) {
    return { src: 'Official 2025 Annual Report', tests: OFFICIAL_TESTS_2025,
             official: true, noVerdict: 0 };
  }
  const ts = (PAYLOAD.test_stats || {})[String(year)];
  if (!ts) return null;
  const tests = {};
  for (const [k, v] of Object.entries(ts.tests)) {
    tests[k] = { en: (OFFICIAL_TESTS_2025[k] || {}).en || k, total: v.total, nc: v.nc };
  }
  return { src: 'Our ' + year + ' test-level records', tests,
           official: false, noVerdict: ts.no_verdict_records || 0 };
}

function renderTrend(rows) {
  const byMonth = groupBy(rows, r => r[COLS.year_month]);
  const months = Array.from(byMonth.keys()).sort();
  const failureRate = months.map(m => {
    const list = byMonth.get(m);
    return pct(list.filter(r => r[COLS.failure] === 1).length, list.length);
  });
  const volume = months.map(m => byMonth.get(m).length);
  const colors = months.map(m => yearColor(parseInt(m.slice(0, 4))));

  // One % line per microbe present in the current filter (≥1 failure).
  // Sorted by overall failure count so top offenders draw first / on top.
  const microbeCounts = new Map();
  for (const r of rows) {
    for (const t of (r[COLS.failed_tests] || [])) {
      microbeCounts.set(t, (microbeCounts.get(t) || 0) + 1);
    }
  }
  const microbesActive = Array.from(microbeCounts.entries())
    .sort((a, b) => b[1] - a[1])
    .map(([m]) => m);

  // Per-microbe rate per month (% of samples in that month containing this organism).
  const microbeTraces = microbesActive.map(microbe => {
    const yvals = months.map(m => {
      const list = byMonth.get(m);
      const n = list.filter(r => (r[COLS.failed_tests] || []).includes(microbe)).length;
      return pct(n, list.length);
    });
    const col = MICROBE_COLORS[microbe] || '#64748b';
    return {
      type: 'line', name: microbe,
      data: yvals.map(v => +v.toFixed(2)),
      lineStyle: { color: col, width: 2 }, itemStyle: { color: col },
      symbolSize: 5,
      // All microbe lines hidden by default in the legend so the chart isn't a
      // spaghetti on first load — user clicks legend entries to bring organisms
      // into view (was Plotly visible:'legendonly'; now legend.selected below).
    };
  });

  const legendSelected = { 'Total samples': true, 'Non-compliance %': true };
  microbesActive.forEach(m => { legendSelected[m] = false; });
  // Plotly.react parity: keep the user's legend toggles across re-renders
  // instead of snapping the microbe lines back to hidden on every filter change.
  const _prevChart = EC_REGISTRY['chart_trend'];
  const _prevSel = _prevChart && !_prevChart.isDisposed()
    && _prevChart.getOption() && _prevChart.getOption().legend
    && _prevChart.getOption().legend[0] && _prevChart.getOption().legend[0].selected;
  if (_prevSel) Object.keys(legendSelected).forEach(k => {
    if (k in _prevSel) legendSelected[k] = _prevSel[k];
  });

  reactChartE('chart_trend', {
    textStyle: EC_FONT,
    // hovermode 'x unified' → axis-trigger tooltip listing every visible series.
    tooltip: Object.assign({}, EC_TOOLTIP, {
      trigger: 'axis',
      axisPointer: { type: 'line' },
      formatter: ps => {
        if (!ps || !ps.length) return '';
        const lines = [String(ps[0].axisValue)];
        ps.forEach(p => {
          const isPct = p.seriesName !== 'Total samples';
          lines.push(p.marker + ' ' + escapeHtml(p.seriesName) + ': '
            + (isPct ? Number(p.value).toFixed(1) + '%' : Number(p.value).toLocaleString() + ' samples'));
        });
        return lines.join('<br>');
      },
    }),
    legend: Object.assign({}, EC_LEGEND, { type: 'scroll', bottom: 0, selected: legendSelected }),
    grid: { left: 50, right: 60, top: 30, bottom: 80 },
    xAxis: ecCatAxis(months, { boundaryGap: true }),
    // Hard-cap left y-axis at 100% so users can't misread auto-scaled
    // gridlines (110, 120, 150…) as if the chart exceeded 100%.
    yAxis: [
      ecValueAxis({ name: '% of samples', min: 0, max: 100 }),
      ecValueAxis({ name: 'Total samples', min: 0, position: 'right', splitLine: { show: false } }),
    ],
    // scrollZoom parity: wheel/drag zooms the month axis (double-click reset
    // had no echarts equivalent; a re-render restores the full range).
    dataZoom: [{ type: 'inside', xAxisIndex: 0, filterMode: 'none' }],
    series: [
      { type: 'bar', name: 'Total samples', yAxisIndex: 1, barMaxWidth: 26,
        itemStyle: { opacity: 0.55 },
        data: months.map((m, i) => ({ value: volume[i], itemStyle: { color: colors[i] } })) },
      { type: 'line', name: 'Non-compliance %', z: 3,
        data: failureRate.map(v => +v.toFixed(2)),
        lineStyle: { color: '#1c2742', width: 3 }, itemStyle: { color: '#1c2742' },
        symbolSize: 7 },
      ...microbeTraces,
    ],
  }, { height: 460, onClick: p => {
    // Click-to-filter: tap a month to scope the date range to it (re-click clears).
    const m = p.name;
    if (!/^\d{4}-\d{2}$/.test(m)) return;
    const from = m + '-01', to = m + '-31';
    if (state.date_from === from && state.date_to === to) {
      state.date_from = FACETS.date_min; state.date_to = FACETS.date_max;
    } else {
      state.date_from = from; state.date_to = to;
    }
    syncAllChips();
    applyFilters();
  } });
}

function renderYoY(rows) {
  // Side-by-side bars per severity tier, per year — covers all years in FACETS.
  const counts = {};
  for (const y of FACETS.years) counts[y] = {};
  for (const r of rows) {
    const y = r[COLS.year], s = r[COLS.severity];
    if (!counts[y]) counts[y] = {};
    counts[y][s] = (counts[y][s] || 0) + 1;
  }
  const traces = FACETS.years.filter(y => Object.keys(counts[y] || {}).length).map(y => ({
    type: 'bar', name: String(y),
    data: SEVERITY_ORDER.map(s => counts[y][s] || 0),
    itemStyle: { color: yearColor(y) },
  }));
  const xLabels = SEVERITY_ORDER.map(s => SEVERITY_LABEL[s] || s);
  reactChartE('chart_yoy', {
    textStyle: EC_FONT,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      p.seriesName + ' · ' + escapeHtml(p.name) + ': ' + Number(p.value).toLocaleString() }),
    legend: Object.assign({}, EC_LEGEND, { top: 0 }),
    grid: { left: 50, right: 18, top: 36, bottom: 10, containLabel: true },
    xAxis: ecCatAxis(xLabels),
    yAxis: ecValueAxis({ min: 0 }),
    series: traces,
  }, { height: 450 });
}

function renderHeatmap(rows) {
  // 2024 sample_type is derived from GSO category (reverse bridge), so the
  // heatmap now spans every year present in the filter.
  // Drop empty columns so the visible grid only shows sample-types that
  // actually have rows (avoids a wide all-zero "animal_feed" column when
  // its data was severity=none and got filtered out).
  if (rows.length === 0) {
    purgeChartE('chart_heatmap');
    document.getElementById('chart_heatmap').innerHTML =
      '<div class="muted" style="padding:30px">No samples in current view.</div>';
    return;
  }
  const allTypes = FACETS.gso_categories;
  const colTotals = allTypes.map(t => rows.filter(r => r[COLS.gso_category] === t).length);
  const types = allTypes.filter((_, i) => colTotals[i] > 0);
  const z = SEVERITY_ORDER.map(sev =>
    types.map(t => rows.filter(r => r[COLS.severity] === sev && r[COLS.gso_category] === t).length)
  );
  // Short display labels for long GSO category names so the x-axis stays
  // readable. Hover still shows the full name.
  const shortLabel = name => {
    if (name.length <= 22) return name;
    // Common-case shorteners for the wordy GSO categories.
    return name.replace('Tomato Concentrates, Sauces, Vinegar, Spices and Herbs', 'Sauces / Spices')
               .replace('Chocolate, Sweets and their Ingredients', 'Chocolate & Sweets')
               .replace('Cereals; Legumes and their Products', 'Cereals & Legumes')
               .replace('Meat, Poultry and its Products', 'Meat & Poultry')
               .replace('Fish and Shellfish their Products', 'Fish & Shellfish')
               .replace('Infants, Children and Certain Categories of Dietetic Foods', 'Infant / Dietetic')
               .replace('Jelly, Jam and Marmalade', 'Jelly & Jam')
               .replace('Egg and Egg Products', 'Eggs');
  };
  const xLabels = types.map(shortLabel);
  const xHover  = types;  // full names for hover
  // Map shortened x labels back to the full GSO category names so a cell
  // click can filter on the real value (not the truncated display string).
  const _xFull = {};
  xLabels.forEach((lbl, i) => _xFull[lbl] = types[i]);
  const yLabels = SEVERITY_ORDER.map(s => SEVERITY_LABEL[s] || s);
  // Light-theme colourscale that matches the rest of the dashboard:
  // off-white at 0 (so empty cells visually disappear into the card bg)
  // → light yellow → orange → deep red for the most-severe hotspots.
  const colorscale = [
    [0,    '#f8fafc'],   // empty cell — almost white
    [0.001,'#efe3f2'],   // 1+ sample — pale purple tint
    [0.25, '#c9daef'],   // kit pale blue
    [0.45, '#70a5d9'],   // kit light blue
    [0.65, '#5a275e'],   // kit bright purple
    [0.85, '#431a44'],   // kit dark purple
    [1.0,  '#230e24'],   // deepest purple (from the kit's app slides)
  ];
  // Pre-compute year span string so the title strip below the chart
  // honestly reports which years are in the matrix.
  const years = Array.from(new Set(rows.map(r => r[COLS.year]))).sort();
  const yearStr = years.length ? years.join(' + ') : '—';
  // ECharts heatmap data is [xIndex, yIndex, value]; the click handler
  // resolves xIndex back to the full GSO category via `types` (parity with
  // the old _xFull short-label → full-name remap).
  const hmData = [];
  SEVERITY_ORDER.forEach((sev, yi) => types.forEach((t, xi) => hmData.push([xi, yi, z[yi][xi]])));
  const zmax = Math.max(1, ...hmData.map(d => d[2]));
  reactChartE('chart_heatmap', {
    textStyle: EC_FONT,
    title: { text: 'Years in view: ' + yearStr + ' · vocabulary: GSO 1016',
             left: 0, top: 0, textStyle: { fontSize: 11, color: '#64748b', fontWeight: 'normal', fontFamily: CHART_FONT } },
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      '<b>' + escapeHtml(types[p.value[0]]) + '</b><br>' + yLabels[p.value[1]]
      + ': ' + Number(p.value[2]).toLocaleString() + ' samples' }),
    grid: { left: 6, right: 80, top: 34, bottom: 6, containLabel: true },
    xAxis: ecCatAxis(xLabels, { axisLabel: { color: '#1c2742', fontFamily: CHART_FONT, fontSize: 11, rotate: 35, interval: 0 } }),
    // First category on top, matching the old autorange:'reversed'.
    yAxis: ecCatAxis(yLabels, { inverse: true }),
    // Continuous visualMap reproduces the 7-stop Plotly colorscale (exact stop
    // positions via ecSampleColorscale) and doubles as the colorbar legend.
    visualMap: {
      type: 'continuous', min: 0, max: zmax, dimension: 2, calculable: false,
      orient: 'vertical', right: 4, top: 'middle', itemHeight: 140,
      text: ['Samples', ''], textStyle: { fontSize: 11, color: '#1c2742', fontFamily: CHART_FONT },
      inRange: { color: ecSampleColorscale(colorscale, 60) },
      formatter: v => Math.round(v).toLocaleString(),
    },
    series: [{
      type: 'heatmap', data: hmData,
      label: { show: true, fontSize: 12, color: '#1c2742', fontFamily: CHART_FONT,
               formatter: p => Number(p.value[2]).toLocaleString() },
      // xgap/ygap: 2 → white cell borders
      itemStyle: { borderColor: '#ffffff', borderWidth: 2 },
    }],
  }, { height: 480, onClick: p => {
    const full = types[p.value[0]];
    if (full) crossFilter('f_gso_category', 'gso_category', full);
  } });
}

function renderSeverityMonth(rows) {
  const byMonth = groupBy(rows, r => r[COLS.year_month]);
  const months = Array.from(byMonth.keys()).sort();
  const traces = SEVERITY_ORDER.map(sev => ({
    type: 'bar', name: SEVERITY_LABEL[sev] || sev, stack: 'sev',
    data: months.map(m => byMonth.get(m).filter(r => r[COLS.severity] === sev).length),
    itemStyle: { color: SEVERITY_COLOR[sev] },
  }));
  reactChartE('chart_severity_month', {
    textStyle: EC_FONT,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      escapeHtml(p.name) + ' · ' + escapeHtml(p.seriesName) + ': ' + Number(p.value).toLocaleString() }),
    legend: Object.assign({}, EC_LEGEND, { top: 0 }),
    grid: { left: 50, right: 18, top: 36, bottom: 10, containLabel: true },
    xAxis: ecCatAxis(months),
    yAxis: ecValueAxis({ min: 0 }),
    series: traces,
  }, { height: 450, onClick: p => crossFilter('f_severity', 'severity', p.seriesName) });
}

function renderChains(rows) {
  const byChain = groupBy(rows.filter(r => r[COLS.chain]), r => r[COLS.chain]);
  const stats = [];
  for (const [chain, list] of byChain) {
    const total = list.length;
    const inv = list.filter(r => r[COLS.failure] === 1).length;
    if (inv === 0) continue;
    const path = list.filter(r => r[COLS.pathogen] === 1).length;
    const indicatorOnly = Math.max(0, inv - path);
    stats.push({ chain, total, inv, path, indicatorOnly, rate: pct(inv, total) });
  }
  stats.sort((a, b) => b.inv - a.inv);
  const top = stats.slice(0, 15).reverse();
  if (top.length === 0) {
    purgeChartE('chart_chains');
    document.getElementById('chart_chains').innerHTML = '<div class="muted" style="padding:30px">No chain data in current view (2024 &amp; 2026 have no facility data).</div>';
    return;
  }
  const getChainName = (s, idx) => {
    if (!state.show_facility) return `سلسلة منشآت #${top.length - idx}`;
    return s.chain.length > 35 ? s.chain.slice(0, 33) + '…' : s.chain;
  };
  const yLabels = top.map((s, idx) => getChainName(s, idx));
  const ttName = p => '<b>' + escapeHtml(yLabels[p.dataIndex]) + '</b><br>';
  reactChartE('chart_chains', {
    textStyle: EC_FONT,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p => {
      const s = top[p.dataIndex];
      return p.seriesName === 'Indicator-only'
        ? ttName(p) + Number(p.value).toLocaleString() + ' indicator-only (of ' + s.total.toLocaleString()
            + ' samples · ' + s.rate.toFixed(1) + '% non-compliance)'
        : ttName(p) + Number(p.value).toLocaleString() + ' pathogen';
    } }),
    legend: Object.assign({}, EC_LEGEND, { top: 0 }),
    grid: { left: 6, right: 30, top: 32, bottom: 10, containLabel: true },
    xAxis: ecValueAxis({ min: 0 }),
    yAxis: ecCatAxis(yLabels),
    series: [
      { type: 'bar', name: 'Indicator-only', stack: 'chains', barMaxWidth: 20,
        data: top.map(s => s.indicatorOnly), itemStyle: { color: '#5a275e' } },
      { type: 'bar', name: 'Pathogen', stack: 'chains', barMaxWidth: 20,
        data: top.map(s => s.path), itemStyle: { color: '#431a44' } },
    ],
  }, { height: Math.max(430, 90 + top.length * 30) });
}

// Cache of the last per-organism rows index so the drilldown click handler
// can resolve rows without rescanning the full filtered set.
let _testsByOrganism = new Map();
let _testsKind = 'pathogen';
let _testsLastRows = [];

function renderTests(rows) {
  _testsLastRows = rows;
  // Per-organism, per-year failure count. `failed_tests` is already deduped
  // at build-time (no double-count for variant spellings).
  const perOrg = new Map();  // test → {year → count}
  const rowIdx = new Map();  // test → array of rows
  for (const r of rows) {
    const yr = r[COLS.year];
    for (const t of (r[COLS.failed_tests] || [])) {
      if (!perOrg.has(t)) perOrg.set(t, {});
      perOrg.get(t)[yr] = (perOrg.get(t)[yr] || 0) + 1;
      if (!rowIdx.has(t)) rowIdx.set(t, []);
      rowIdx.get(t).push(r);
    }
  }
  _testsByOrganism = rowIdx;
  const allYears = Array.from(new Set(rows.map(r => r[COLS.year]))).sort();

  function buildPanel(domId, kind, baseColor) {
    const items = Array.from(perOrg.entries())
      .filter(([t]) => (kind === 'pathogen') === PATHOGEN_SET.has(t))
      .map(([t, byYr]) => ({
        test: t,
        total: Object.values(byYr).reduce((a, b) => a + b, 0),
        byYr,
      }))
      .sort((a, b) => a.total - b.total);  // ascending → biggest at top via reverse axis
    if (!items.length) {
      purgeChartE(domId);
      document.getElementById(domId).innerHTML = '<div class="muted" style="padding:14px">No ' + kind + ' failures in current view.</div>';
      return;
    }
    // One series per year so the bars stack by year — gives the year breakdown
    // inside each organism bar, like a year-over-year comparison.
    const traces = allYears.map(yr => ({
      type: 'bar', stack: 'tests', barMaxWidth: 20,
      data: items.map(i => i.byYr[yr] || 0),
      name: String(yr),
      itemStyle: { color: YEAR_COLOR[yr] || YEAR_COLOR_DEFAULT },
    }));
    reactChartE(domId, {
      textStyle: EC_FONT,
      tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
        '<b>' + escapeHtml(items[p.dataIndex].test) + '</b><br>' + p.seriesName
        + ': ' + Number(p.value).toLocaleString() + ' failures' }),
      legend: Object.assign({}, EC_LEGEND, { top: 0 }),
      grid: { left: 6, right: 30, top: 32, bottom: 10, containLabel: true },
      xAxis: ecValueAxis({ name: 'Failures', min: 0 }),
      yAxis: ecCatAxis(items.map(i => i.test)),
      series: traces,
    }, { height: Math.max(430, 100 + items.length * 30),
      // Click handler: drill down to a list of facilities + categories for the
      // clicked organism. The y category name IS the organism (was customdata).
      onClick: p => { if (p.name) renderTestsDrilldown(p.name); } });
  }

  buildPanel('chart_tests', _testsKind);
  document.getElementById('tests_drilldown').innerHTML = '';
}

function renderTestsDrilldown(organism) {
  const rows = _testsByOrganism.get(organism) || [];
  // Group by year, facility, GSO category
  const facCounts = new Map();
  const catCounts = new Map();
  const yrCounts  = new Map();
  for (const r of rows) {
    const f = r[COLS.facility] || '(unknown facility)';
    const c = r[COLS.gso_category] || '(uncategorised)';
    const y = r[COLS.year];
    facCounts.set(f, (facCounts.get(f) || 0) + 1);
    catCounts.set(c, (catCounts.get(c) || 0) + 1);
    yrCounts.set(y, (yrCounts.get(y) || 0) + 1);
  }
  const topFac = Array.from(facCounts.entries()).sort((a,b) => b[1]-a[1]).slice(0, 10);
  const topCat = Array.from(catCounts.entries()).sort((a,b) => b[1]-a[1]).slice(0, 10);
  const yrList = Array.from(yrCounts.entries()).sort((a,b) => a[0]-b[0]);
  document.getElementById('tests_drilldown').innerHTML = `
    <div style="padding:12px 14px; background:var(--bg-2); border:1px solid var(--line); border-radius:10px">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px">
        <div><span style="font-weight:600" class="ar">${escapeHtml(organism)}</span>
        <span class="muted" style="margin-left:10px">${rows.length.toLocaleString()} failures · clicked drilldown</span></div>
        <button class="btn" onclick="document.getElementById('tests_drilldown').innerHTML=''">Close</button>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:18px">
        <div style="flex:1; min-width:220px"><div class="section-note" style="margin-bottom:4px">By year</div><div id="dd_year" style="height:180px"></div></div>
        <div style="flex:1; min-width:280px"><div class="section-note" style="margin-bottom:4px">Top facilities</div><div id="dd_fac" style="height:260px"></div></div>
        <div style="flex:1; min-width:280px"><div class="section-note" style="margin-bottom:4px">Top GSO categories</div><div id="dd_cat" style="height:260px"></div></div>
      </div>
    </div>`;
  const ddText = { fontFamily: CHART_FONT, color: '#1c2742', fontSize: 10 };
  const ddGrid = { left: 6, right: 40, top: 6, bottom: 4, containLabel: true };
  reactChartE('dd_year', {
    textStyle: ddText,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      escapeHtml(p.name) + ': ' + Number(p.value).toLocaleString() + ' failures' }),
    grid: ddGrid,
    xAxis: ecCatAxis(yrList.map(e => String(e[0])), { axisLabel: ddText }),
    yAxis: ecValueAxis({ min: 0, axisLabel: ddText }),
    series: [{ type: 'bar', barMaxWidth: 40,
      data: yrList.map(e => ({ value: e[1], itemStyle: { color: yearColor(e[0]) } })),
      label: { show: true, position: 'top', color: '#1c2742', fontSize: 10, fontFamily: CHART_FONT,
               formatter: p => Number(p.value).toLocaleString() },
    }],
  });
  const fac = topFac.slice().reverse();
  reactChartE('dd_fac', {
    textStyle: ddText,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      '<b>' + escapeHtml(p.name) + '</b>: ' + Number(p.value).toLocaleString() + ' failures' }),
    grid: ddGrid,
    xAxis: ecValueAxis({ min: 0, axisLabel: ddText }),
    yAxis: ecCatAxis(fac.map(e => e[0]), { axisLabel: ddText }),
    series: [{ type: 'bar', barMaxWidth: 16,
      data: fac.map(e => e[1]), itemStyle: { color: '#5a275e' },
      label: { show: true, position: 'right', color: '#1c2742', fontSize: 10, fontFamily: CHART_FONT,
               formatter: p => Number(p.value).toLocaleString() },
    }],
  });
  const cat = topCat.slice().reverse();
  reactChartE('dd_cat', {
    textStyle: ddText,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      '<b>' + escapeHtml(p.name) + '</b>: ' + Number(p.value).toLocaleString() + ' failures' }),
    grid: ddGrid,
    xAxis: ecValueAxis({ min: 0, axisLabel: ddText }),
    yAxis: ecCatAxis(cat.map(e => e[0]), { axisLabel: ddText }),
    series: [{ type: 'bar', barMaxWidth: 16,
      data: cat.map(e => e[1]), itemStyle: { color: '#70a5d9' },
      label: { show: true, position: 'right', color: '#1c2742', fontSize: 10, fontFamily: CHART_FONT,
               formatter: p => Number(p.value).toLocaleString() },
    }],
  });
}

// renderMunicipality removed 2026-07-16 — the sub-municipality chart is
// superseded by the sector chart (renderSector).

const MAP_CENTROIDS = FACETS.map_centroids;
let mapMetric = 'failure_rate';   // 'failure_rate' | 'pathogen_rate' | 'volume'
let mapTiles  = 'light';          // 'light' | 'streets' | 'dark'

function _activate(selector, key, value) {
  document.querySelectorAll(selector).forEach(x => x.classList.remove('active'));
  document.querySelectorAll(selector + '[data-' + key + '="' + value + '"]').forEach(x => x.classList.add('active'));
}
document.querySelectorAll('[data-metric]').forEach(t => {
  t.addEventListener('click', () => {
    mapMetric = t.dataset.metric;
    _activate('[data-metric]', 'metric', mapMetric);
    renderMap(window.__mapRows || ROWS);
  });
});
document.querySelectorAll('[data-tiles]').forEach(t => {
  t.addEventListener('click', () => {
    mapTiles = t.dataset.tiles;
    _activate('[data-tiles]', 'tiles', mapTiles);
    renderMap(window.__mapRows || ROWS);
  });
});

// CARTO basemaps started requiring an API key (their unauthenticated tiles
// now serve an "API KEY REQUIRED" watermark), so the light style moved to
// Esri's keyless World Light Gray canvas — the closest free match to the old
// carto-positron look. 'streets' stays on Plotly's built-in keyless OSM style.
const ESRI_GRAY_TILES = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}';
const ESRI_GRAY_ATTR = 'Esri, Maxar, Earthstar Geographics, and the GIS User Community';
function _rasterStyle(tiles, attribution) {
  return {
    version: 8,
    sources: { basemap: { type: 'raster', tiles: [tiles], tileSize: 256, attribution: attribution } },
    layers: [{ id: 'basemap', type: 'raster', source: 'basemap', minzoom: 0, maxzoom: 19 }],
  };
}
function _tileStyle() {
  if (mapTiles === 'streets') return 'open-street-map';
  return _rasterStyle(ESRI_GRAY_TILES, ESRI_GRAY_ATTR);  // 'light' and 'dark'
}
function _labelColor() {
  return mapTiles === 'dark' ? '#1c2742' : '#0b1220';
}

function renderMap(rows) {
  // Sector-level bubbles (2026-07-16): every row is placed on its derived sector
  // (5 sectors + Special). The 16-sub-municipality layer was removed to match
  // the Annual Report's geography. Every sector is seeded so the footprint is
  // constant; only bubble size/colour responds to filters.
  const secAgg = new Map();
  for (const name of Object.keys(MAP_CENTROIDS.sectors)) {
    secAgg.set(name, { total: 0, inv: 0, path: 0 });
  }
  for (const r of rows) {
    const sec = r[COLS.sector];
    if (!sec || !MAP_CENTROIDS.sectors[sec]) continue;
    const cur = secAgg.get(sec);
    cur.total++;
    cur.inv += r[COLS.failure] === 1 ? 1 : 0;
    cur.path += r[COLS.pathogen] === 1 ? 1 : 0;
  }

  const allLats = [], allLons = [], allTotals = [];
  for (const [name, stats] of secAgg) {
    allLats.push(MAP_CENTROIDS.sectors[name][0]);
    allLons.push(MAP_CENTROIDS.sectors[name][1]);
    allTotals.push(stats.total);
  }

  function buildBubbleTrace(agg, centroids, label) {
    const names = Array.from(agg.keys());
    // Sort so zero-volume districts render BEHIND active ones.
    names.sort((a, b) => agg.get(a).total - agg.get(b).total);
    const lats = names.map(n => centroids[n][0]);
    const lons = names.map(n => centroids[n][1]);
    const stats = names.map(n => agg.get(n));
    const totals = stats.map(s => s.total);
    const rates = stats.map(s => s.total ? 100 * s.inv / s.total : 0);
    const pRates = stats.map(s => s.total ? 100 * s.path / s.total : 0);
    const colorVals = mapMetric === 'failure_rate' ? rates
                    : mapMetric === 'pathogen_rate' ? pRates
                    : totals;
    const maxTotal = Math.max(1, ...totals);
    // Zero-data districts get a small consistent marker so the location is
    // still visible (every sector represented), but doesn't compete visually.
    const sizes = totals.map(t => t === 0 ? 8 : 14 + 50 * Math.sqrt(t / maxTotal));
    const opacities = totals.map(t => t === 0 ? 0.35 : 0.88);
    const visibleLabels = names.map((n, i) =>
      totals[i] === 0 ? n + ' · (0)' : n + ' · ' + totals[i].toLocaleString()
    );
    const hoverText = names.map((n, i) =>
      totals[i] === 0
        ? `<b>${n}</b><br>${label}<br>No samples in current view`
        : `<b>${n}</b><br>${label}<br>` +
          `Samples: ${totals[i].toLocaleString()}<br>` +
          `Non-compliant: ${stats[i].inv.toLocaleString()} (${rates[i].toFixed(1)}%)<br>` +
          `Pathogen failures: ${stats[i].path.toLocaleString()} (${pRates[i].toFixed(1)}%)`
    );
    return {
      type: 'scattermapbox',
      lat: lats, lon: lons,
      mode: 'markers+text',
      text: visibleLabels,
      textposition: 'top center',
      textfont: { size: 11, color: _labelColor(),
                   family: 'Segoe UI, Tahoma, sans-serif' },
      hovertext: hoverText,
      hovertemplate: '%{hovertext}<extra></extra>',
      marker: {
        size: sizes,
        sizemode: 'diameter',
        color: colorVals,
        colorscale: mapMetric === 'volume'
          ? [[0, '#1f2a4a'], [0.5, '#70a5d9'], [1, '#649489']]
          : [[0, '#649489'], [0.4, '#70a5d9'], [0.7, '#5a275e'], [1, '#431a44']],
        cmin: 0,
        cmax: mapMetric === 'volume' ? maxTotal : (mapMetric === 'pathogen_rate' ? 30 : 60),
        showscale: true,
        colorbar: {
          title: { text: mapMetric === 'volume' ? 'Samples' : '%', side: 'right' },
          thickness: 14, len: 0.6, outlinewidth: 0,
        },
        opacity: opacities,
      },
      name: label,
      customdata: names,
    };
  }

  // One bubble per sector (5 + Special); zero-data sectors shown faded.
  const traces = [];
  traces.push(buildBubbleTrace(secAgg, MAP_CENTROIDS.sectors, 'sector (قطاع)'));

  // Fit ALL visible bubbles with light padding. No weighting / percentile —
  // every bubble must be visible. Constant `ZOOM_K` calibrated empirically so
  // span 0.5° fits at ~zoom 10.5 (typical Plotly mapbox div size).
  const minLat = Math.min(...allLats), maxLat = Math.max(...allLats);
  const minLon = Math.min(...allLons), maxLon = Math.max(...allLons);
  const padLat = 0.025, padLon = 0.03;
  const spanLat = Math.max(0.02, (maxLat - minLat) + 2 * padLat);
  const spanLon = Math.max(0.02, (maxLon - minLon) + 2 * padLon);
  const centerLat = (minLat + maxLat) / 2;
  const centerLon = (minLon + maxLon) / 2;
  // The map div is typically ~2x wider than tall, so latitude span is the
  // binding constraint. Use the larger of (lat span) vs (lon span / 1.7).
  const effectiveSpan = Math.max(spanLat, spanLon / 1.7);
  const ZOOM_K = 720;     // calibrated: 0.5° → zoom 10.5
  const zoom = Math.max(9.5, Math.min(13.5, Math.log2(ZOOM_K / effectiveSpan)));

  reactChart('chart_map', traces, {
    mapbox: {
      style: _tileStyle(),
      center: { lat: centerLat, lon: centerLon },
      zoom: zoom,
    },
    paper_bgcolor: 'rgba(0,0,0,0)',
    font: { color: '#1c2742', size: 12 },
    margin: { l: 0, r: 0, t: 0, b: 0 },
    showlegend: false,
  }, { displayModeBar: true, modeBarButtonsToRemove: ['lasso2d', 'select2d'], responsive: true });
  const _mpNode = document.getElementById('chart_map');
  _mpNode.removeAllListeners && _mpNode.removeAllListeners('plotly_click');
  _mpNode.on('plotly_click', e => { const s = e.points[0].customdata;
    if (s) crossFilter('f_sector', 'sector', s); });
}

// Shared helper: stacked-by-year volume bars + single non-compliance % line
// on a secondary axis. Cleaner replacement for the old 3-series grouped bars
// that overlapped each other. Used by the Sectors and Sub-municipality charts
// so they read consistently. Both are fed rowsScope, so the rate line is always
// a valid scope non-compliance rate (the microbe filter is slice-only).
function _renderVolumeVsRate(domId, items, labelKey, opts) {
  // items: [{key, byYear: {year: count}, inv, total, rate}, ...]
  const labels = items.map(i => i[labelKey]);
  const years = Array.from(new Set(items.flatMap(i => Object.keys(i.byYear).map(Number)))).sort();
  const series = years.map(yr => ({
    type: 'bar', stack: 'vol', barMaxWidth: 46,
    data: items.map(i => i.byYear[yr] || 0),
    name: String(yr),
    itemStyle: { color: YEAR_COLOR[yr] || YEAR_COLOR_DEFAULT },
  }));
  // Non-compliance rate as a single purple spline on the right axis. These charts
  // are fed rowsScope (the microbe filter is a SLICE, not a scope constraint),
  // so the rate is always over the full scope and stays meaningful. (2026-07-09)
  series.push({
    type: 'line', smooth: true, z: 3,
    data: items.map(i => +i.rate.toFixed(2)),
    name: 'Non-compliance %', yAxisIndex: 1,
    lineStyle: { color: '#5a275e', width: 3 },
    itemStyle: { color: '#5a275e', borderColor: '#fff', borderWidth: 1.5 },
    symbolSize: 9,
  });
  reactChartE(domId, {
    textStyle: Object.assign({}, EC_FONT, { fontSize: 11 }),
    // hovermode 'x unified' → axis-trigger tooltip.
    tooltip: Object.assign({}, EC_TOOLTIP, {
      trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: ps => {
        if (!ps || !ps.length) return '';
        const lines = ['<b>' + escapeHtml(String(ps[0].axisValue)) + '</b>'];
        ps.forEach(p => lines.push(p.marker + ' ' + (p.seriesName === 'Non-compliance %'
          ? 'Non-compliance: ' + Number(p.value).toFixed(1) + '%'
          : escapeHtml(p.seriesName) + ': ' + Number(p.value).toLocaleString() + ' samples')));
        return lines.join('<br>');
      },
    }),
    legend: Object.assign({}, EC_LEGEND, { bottom: 0 }),
    grid: { left: 50, right: 60, top: 20, bottom: 46, containLabel: true },
    xAxis: ecCatAxis(labels, { axisLabel: { color: '#1c2742', fontFamily: CHART_FONT, rotate: Math.abs(opts.tickangle || -30), interval: 0 } }),
    yAxis: [
      ecValueAxis({ name: 'Samples', min: 0, nameTextStyle: { color: '#1c2742', fontFamily: CHART_FONT, fontSize: 11 } }),
      ecValueAxis({ name: '% non-compliance', min: 0, max: 100, position: 'right',
                    splitLine: { show: false },
                    nameTextStyle: { color: '#5a275e', fontFamily: CHART_FONT, fontSize: 11 },
                    axisLabel: { color: '#5a275e', fontFamily: CHART_FONT } }),
    ],
    series: series,
  }, { height: 460, onClick: labelKey === 'sector'
        ? (p => crossFilter('f_sector', 'sector', p.name)) : null });
}

function renderGsoCategory(rows) {
  // Horizontal stacked bars (one row per category) — categories on the
  // Y-axis read cleanly even with long English names like "Tomato
  // Concentrates, Sauces, Vinegar, Spices and Herbs". The non-compliance
  // % appears as a small right-side text label on each row, avoiding the
  // overlapping rate-line / grouped-bar mess of the old layout.
  const byCat = groupBy(rows.filter(r => r[COLS.gso_category]), r => r[COLS.gso_category]);
  const items = Array.from(byCat.entries()).map(([k, list]) => {
    const inv = list.filter(r => r[COLS.failure] === 1).length;
    const byYear = {};
    for (const r of list) {
      const y = r[COLS.year];
      byYear[y] = (byYear[y] || 0) + 1;
    }
    return { cat: k, total: list.length, inv, byYear, rate: pct(inv, list.length) };
  });
  // Ascending so the biggest bar lands at the TOP of the chart (the category
  // axis draws index 0 at the bottom).
  items.sort((a, b) => a.total - b.total);
  // Cap to top 15 so labels stay readable; show the largest ones.
  const top = items.slice(-15);
  if (!top.length) {
    purgeChartE('chart_gso_cat');
    document.getElementById('chart_gso_cat').innerHTML =
      '<div class="muted" style="padding:30px">No GSO-categorised samples in current view.</div>';
    return;
  }
  const years = Array.from(new Set(rows.map(r => r[COLS.year]))).sort();
  const labels = top.map(i => i.cat);
  // One series per year so segments stack across the bar.
  const traces = years.map(yr => ({
    type: 'bar', stack: 'gso', barMaxWidth: 20,
    data: top.map(i => i.byYear[yr] || 0),
    name: String(yr),
    itemStyle: { color: YEAR_COLOR[yr] || YEAR_COLOR_DEFAULT },
  }));
  // Rate text beyond each bar end — replaces the old invisible anchored trace.
  // A silent scatter at (total, category) carries the label into the right
  // margin; the x-axis max leaves room for it (was range:[0, max*1.30]).
  const maxTotal = Math.max(1, ...top.map(i => i.total));
  traces.push({
    type: 'scatter', silent: true, symbolSize: 0,
    data: top.map(i => [i.total, i.cat]),
    tooltip: { show: false },
    label: { show: true, position: 'right', distance: 6, fontSize: 11, color: '#1c2742', fontFamily: CHART_FONT,
             formatter: p => { const it = top[p.dataIndex]; return it.total.toLocaleString() + '  ·  ' + it.rate.toFixed(1) + '% non-compliant'; } },
  });
  reactChartE('chart_gso_cat', {
    textStyle: Object.assign({}, EC_FONT, { fontSize: 11 }),
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      '<b>' + escapeHtml(p.name) + '</b><br>' + p.seriesName + ': ' + Number(p.value).toLocaleString() + ' samples' }),
    // Only the year series appear in the legend (the label scatter is excluded).
    legend: Object.assign({}, EC_LEGEND, { bottom: 0, data: years.map(String) }),
    grid: { left: 6, right: 135, top: 20, bottom: 40, containLabel: true },
    xAxis: ecValueAxis({ name: 'Samples', min: 0, max: Math.ceil(maxTotal * 1.30),
                         nameTextStyle: { color: '#1c2742', fontFamily: CHART_FONT, fontSize: 11 } }),
    yAxis: ecCatAxis(labels, { axisLabel: { color: '#1c2742', fontFamily: CHART_FONT, fontSize: 11 } }),
    series: traces,
  }, { height: 480, onClick: p => {
    if (p.seriesType === 'bar') crossFilter('f_gso_category', 'gso_category', p.name);
  } });
}

function renderSector(rows) {
  const SECTORS = FACETS.sectors;
  if (!SECTORS.length) {
    purgeChartE('chart_sector');
    document.getElementById('chart_sector').innerHTML = '<div class="muted" style="padding:30px">No sector data in current view.</div>';
    return;
  }
  // Per-sector aggregate using canonical order so missing sectors stay visible at zero.
  const items = SECTORS.map(s => {
    const list = rows.filter(r => r[COLS.sector] === s);
    const inv = list.filter(r => r[COLS.failure] === 1).length;
    const byYear = {};
    for (const r of list) {
      const y = r[COLS.year];
      byYear[y] = (byYear[y] || 0) + 1;
    }
    return { sector: s, total: list.length, inv, byYear, rate: pct(inv, list.length) };
  });
  _renderVolumeVsRate('chart_sector', items, 'sector', { tickangle: -15, margin: { l: 50, r: 60, t: 10, b: 80 } });
}

function renderDow(rows) {
  const totals = [0, 0, 0, 0, 0, 0, 0];
  const inv = [0, 0, 0, 0, 0, 0, 0];
  for (const r of rows) {
    if (r[COLS.dow] === null) continue;
    totals[r[COLS.dow]]++;
    if (r[COLS.failure] === 1) inv[r[COLS.dow]]++;
  }
  reactChartE('chart_dow', {
    textStyle: EC_FONT,
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      '<b>' + escapeHtml(p.name) + '</b>: ' + Number(p.value).toLocaleString()
      + (p.seriesName === 'Total' ? ' samples' : ' non-compliant') }),
    legend: Object.assign({}, EC_LEGEND, { top: 0 }),
    grid: { left: 50, right: 18, top: 36, bottom: 10, containLabel: true },
    xAxis: ecCatAxis(DOW_LABELS),
    yAxis: ecValueAxis({ min: 0 }),
    series: [
      { type: 'bar', name: 'Total', data: totals, itemStyle: { color: '#1f2a4a' } },
      { type: 'bar', name: 'Non-compliant', data: inv, itemStyle: { color: '#5a275e' } },
    ],
  }, { height: 450 });
}

function renderRepeatTable(rows) {
  const byChain = groupBy(rows.filter(r => r[COLS.chain]), r => r[COLS.chain]);
  const stats = [];
  for (const [chain, list] of byChain) {
    const total = list.length;
    const invR = list.filter(r => r[COLS.failure] === 1).length;
    const path = list.filter(r => r[COLS.pathogen] === 1).length;
    let peak = 0;
    for (const r of list) peak = Math.max(peak, r[COLS.ro_count] || 0);
    if (peak < 2) continue;
    stats.push({ chain, total, inv: invR, path, peak, rate: pct(invR, total) });
  }
  stats.sort((a, b) => b.peak - a.peak);
  const node = document.getElementById('repeat_table');
  if (!stats.length) {
    purgeChartE('repeat_table');
    node.innerHTML = '<div class="muted" style="padding:20px">No repeat-offender chains in current view.</div>';
    return;
  }
  const top = stats.slice(0, 15).reverse();   // reverse so the worst chain is on top
  const color = s => s.peak >= 10 ? '#431a44' : s.peak >= 5 ? '#5a275e' : '#70a5d9';
  reactChartE('repeat_table', {
    textStyle: Object.assign({}, EC_FONT, { fontSize: 11 }),
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p => {
      const s = top[p.dataIndex];
      return '<b>' + escapeHtml(s.chain) + '</b><br>Max 90-day non-compliance streak: ' + s.peak
        + '<br>' + s.inv.toLocaleString() + '/' + s.total.toLocaleString()
        + ' non-compliant (' + s.rate.toFixed(1) + '%)<br>Pathogen failures: ' + s.path;
    } }),
    grid: { left: 6, right: 55, top: 6, bottom: 34, containLabel: true },
    xAxis: ecValueAxis({ name: 'Max non-compliance streak (90d)', min: 0, minInterval: 1,
                         nameTextStyle: { color: '#1c2742', fontFamily: CHART_FONT, fontSize: 10 } }),
    yAxis: ecCatAxis(top.map(s => s.chain)),
    series: [{
      type: 'bar', barMaxWidth: 18,
      data: top.map(s => ({ value: s.peak, itemStyle: { color: color(s) } })),
      label: { show: true, position: 'right', color: '#1c2742', fontSize: 11, fontFamily: CHART_FONT,
               formatter: p => String(p.value) },
    }],
  }, { height: 70 + top.length * 26 });
}

function escapeHtml(s) {
  if (s == null) return '';
  return String(s).replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function renderGsoAudit(rows) {
  // 2024-only: panel completeness and lab-vs-GSO-limit disagreements.
  const rows24panel = rows.filter(r => r[COLS.year] === 2024 && r[COLS.panel_complete] !== null);
  const totalPanel = rows24panel.length;
  const complete = rows24panel.filter(r => r[COLS.panel_complete] === 1).length;
  const incomplete = totalPanel - complete;
  const pctComplete = totalPanel ? (100 * complete / totalPanel).toFixed(1) : 0;
  const pctIncomplete = totalPanel ? (100 * incomplete / totalPanel).toFixed(1) : 0;
  // Split the incomplete panels: systematic = the lab skips this test for
  // >=90% of samples under the same GSO code (standing practice gap);
  // sporadic = the test is normally run but was missing for this sample.
  const systematic = rows24panel.filter(r => r[COLS.panel_gap_kind] === 'systematic').length;
  const sporadic = rows24panel.filter(r => r[COLS.panel_gap_kind] === 'sporadic').length;
  const pctSystematic = totalPanel ? (100 * systematic / totalPanel).toFixed(1) : 0;
  const pctSporadic = totalPanel ? (100 * sporadic / totalPanel).toFixed(1) : 0;

  // Audited = 2024 rows that actually carry a GSO code. Uncoded rows have
  // lab_disagree=0 by default and must not inflate the "agrees" count.
  const rows24audit = rows.filter(r => r[COLS.year] === 2024 && r[COLS.gso_code] && r[COLS.lab_disagree] !== null);
  const disagree = rows24audit.filter(r => r[COLS.lab_disagree] === 1).length;
  const agree = rows24audit.length - disagree;
  const pctDisagree = rows24audit.length ? (100 * disagree / rows24audit.length).toFixed(1) : 0;
  // 2025 carries no source GSO codes; codes are assigned by sample-name match
  // (flagged gso_code_assigned_by_name). Panel metrics stay 2024-only because
  // the 2025 source records verdicts, not the tests run.
  const rows25 = rows.filter(r => r[COLS.year] === 2025);
  const coded25 = rows25.filter(r => r[COLS.gso_code]).length;
  const pctCoded25 = rows25.length ? (100 * coded25 / rows25.length).toFixed(1) : 0;
  // Name-rule layer (2026-08-09): rows whose GSO code was set/overridden by
  // the cooked→P / صوص→G sample-name rules, independent of the general
  // name-match assignment above.
  const ruleApplied = rows.filter(r => r[COLS.gso_code_rule_applied]).length;

  const fmt = v => v.toLocaleString();
  const card = (label, value, sub) => `
    <div class="kpi">
      <div class="kpi-label">${label}</div>
      <div class="kpi-value">${value}</div>
      ${sub ? '<div class="kpi-sub">' + sub + '</div>' : ''}
    </div>`;

  // Coded 2024 rows vs panel-evaluated rows: 68 coded samples have no test
  // records in the long file, so the panel can't be judged for them — say so.
  const coded24 = rows.filter(r => r[COLS.year] === 2024 && r[COLS.gso_code]).length;

  document.getElementById('gso_audit').innerHTML = [
    card('2024 samples with GSO code', fmt(coded24),
         coded24 !== totalPanel ? `panel evaluated for ${fmt(totalPanel)} · no test records for ${fmt(coded24 - totalPanel)}` : null),
    card('2025 samples with GSO code', fmt(coded25), `${pctCoded25}% of 2025 · assigned by sample-name match`),
    card('Full GSO panel run', fmt(complete), `${pctComplete}% of evaluated samples (2024)`),
    card('Incomplete GSO panel', fmt(incomplete), `${pctIncomplete}% of evaluated samples (2024)`),
    card('↳ systematic gap', fmt(systematic), `${pctSystematic}% of evaluated · lab never/rarely runs the test for this code`),
    card('↳ sporadic gap', fmt(sporadic), `${pctSporadic}% of evaluated · test normally run, missing here`),
    card('Lab vs GSO agrees', fmt(agree), null),
    card('Lab vs GSO disagrees', fmt(disagree), `${pctDisagree}% of audited`),
    card('↳ re-coded by name rule (cooked→P / صوص→G)', fmt(ruleApplied), '2025 only · 2024 keeps its native lab codes'),
  ].join('');
}

function renderGsoInfoTable(rows) {
  const agg = {};  // category -> {codes:Set, n, nc}
  rows.forEach(r => {
    const cat = r[COLS.gso_category] || '—';
    const a = agg[cat] || (agg[cat] = { codes: new Set(), n: 0, nc: 0 });
    if (r[COLS.gso_code]) a.codes.add(r[COLS.gso_code]);
    a.n++; if (r[COLS.failure] === 1) a.nc++;
  });
  // "Codes" = distinct GSO codes seen in the category (a category spans many
  // codes — showing one row's code here was misleading). Uncoded rows show '—'.
  const data = Object.entries(agg).map(([cat, a]) =>
    ({ cat, codes: a.codes.size, n: a.n, nc: a.nc, rate: a.n ? 100 * a.nc / a.n : 0 }))
    .sort((x, y) => y.n - x.n);
  const fmtCodes = d => d.codes ? d.codes + ' codes' : '—';
  const cols = [['cat','Category'],['codes','Codes'],['n','Samples'],['nc','Non-compliant'],['rate','NC %']];
  const th = cols.map(([k, l]) => `<th data-k="${k}" style="cursor:pointer">${l} <span class="sort-ar"></span></th>`).join('');
  const body = data.map(d =>
    `<tr><td>${d.cat}</td><td>${fmtCodes(d)}</td><td>${d.n.toLocaleString()}</td>` +
    `<td>${d.nc.toLocaleString()}</td><td>${d.rate.toFixed(1)}%</td></tr>`).join('');
  const el = document.getElementById('gso_info_table');
  el.innerHTML = `<table class="gso-table"><thead><tr>${th}</tr></thead><tbody>${body}</tbody></table>`;
  el.__data = data; el.__cols = cols; el.__dir = {};
  el.querySelectorAll('th').forEach(h => h.addEventListener('click', () => sortGsoTable(h.dataset.k)));
}
function sortGsoTable(k) {
  const el = document.getElementById('gso_info_table');
  const dir = el.__dir[k] = -(el.__dir[k] || 1);
  const num = k !== 'cat';
  const sorted = [...el.__data].sort((a, b) => num ? dir * (a[k] - b[k]) : dir * String(a[k]).localeCompare(String(b[k])));
  el.__data = sorted;
  const body = sorted.map(d =>
    `<tr><td>${d.cat}</td><td>${d.codes ? d.codes + ' codes' : '—'}</td><td>${d.n.toLocaleString()}</td>` +
    `<td>${d.nc.toLocaleString()}</td><td>${d.rate.toFixed(1)}%</td></tr>`).join('');
  el.querySelector('tbody').innerHTML = body;
  el.querySelectorAll('th').forEach(h => h.querySelector('.sort-ar').textContent =
    h.dataset.k === k ? (dir < 0 ? '▾' : '▴') : '');
}

function renderDataQualitySummary(rows) {
  const fmt = v => v.toLocaleString();
  const card = (label, value, sub) => `
    <div class="kpi">
      <div class="kpi-label">${label}</div>
      <div class="kpi-value">${value}</div>
      ${sub ? '<div class="kpi-sub">' + sub + '</div>' : ''}
    </div>`;

  const total = rows.length;
  const flagged = rows.filter(r => r[COLS.dq_flags]).length;

  // Flatten flags in the current view.
  const flagCounter = new Map();
  let dateParsed = 0, idCollisions = 0, catMerged = 0, missingDate = 0, yearCoerced = 0;
  for (const r of rows) {
    const flags = r[COLS.dq_flags];
    if (flags) {
      const parts = flags.split('|');
      for (const f of parts) {
        flagCounter.set(f, (flagCounter.get(f) || 0) + 1);
        if (f === 'date_parsed_from_text') dateParsed++;
        else if (f === 'sample_id_collision') idCollisions++;
        else if (f === 'category_merged_to_canonical') catMerged++;
        else if (f === 'date_missing') missingDate++;
        else if (f === 'date_year_coerced_to_2025') yearCoerced++;
      }
    }
  }
  // These two are row-level properties, not data-quality flags, so count them
  // across the whole view regardless of whether the row has dq_flags.
  const unknownValidity = rows.filter(r => r[COLS.failure] === null).length;
  // Facility name is only present for 2025-source rows; counting 2024 rows as
  // "missing" would be misleading because the 2024 source simply has no facility
  // column. Restrict this card to 2025.
  const missingFacility = rows.filter(r => r[COLS.year] === 2025 && !r[COLS.facility]).length;

  // GSO-specific metrics (2024-only columns)
  const rows24 = rows.filter(r => r[COLS.year] === 2024);
  const incompletePanel = rows24.filter(r => r[COLS.panel_complete] === 0).length;
  const labDisagree = rows24.filter(r => r[COLS.lab_disagree] === 1).length;

  // Top 3 raw flags (excluding the separately surfaced ones) so auditors see
  // what else is being flagged in the current view.
  const topFlags = Array.from(flagCounter.entries())
    .filter(([f]) => !['date_parsed_from_text','sample_id_collision','category_merged_to_canonical'].includes(f))
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3);
  const topFlagsText = topFlags.length
    ? topFlags.map(([f, n]) => `${f}: ${fmt(n)}`).join(' · ')
    : 'none';

  document.getElementById('data_quality_summary').innerHTML = [
    card('Total in view', fmt(total), null),
    card('Rows with any flag', fmt(flagged), flagged ? `${(100*flagged/total).toFixed(1)}%` : '0%'),
    card('Dates parsed from text', fmt(dateParsed), dateParsed ? `${(100*dateParsed/total).toFixed(1)}%` : null),
    card('Sample ID collisions', fmt(idCollisions), null),
    card('Categories merged', fmt(catMerged), null),
    card('Unknown validity (2024)', fmt(unknownValidity), null),
    card('Missing facility name (2025)', fmt(missingFacility), null),
    card('2024 incomplete GSO panel', fmt(incompletePanel), null),
    card('2024 lab vs GSO disagrees', fmt(labDisagree), null),
    card('Other top flags', topFlagsText, null),
  ].join('');
}

function renderSampleTypeDistribution(rows) {
  const byTypeYear = new Map(); // {rawType: {year: count}}
  const years = new Set();
  for (const r of rows) {
    const t = r[COLS.sample_type] || 'other';
    const y = r[COLS.year];
    if (y == null) continue;
    years.add(y);
    if (!byTypeYear.has(t)) byTypeYear.set(t, {});
    byTypeYear.get(t)[y] = (byTypeYear.get(t)[y] || 0) + 1;
  }
  const yearArr = Array.from(years).sort();
  // Sort types by total count descending so the chart reads naturally.
  const typeTotals = new Map();
  for (const [t, ymap] of byTypeYear) typeTotals.set(t, Object.values(ymap).reduce((a, b) => a + b, 0));
  const types = Array.from(byTypeYear.keys()).sort((a, b) => typeTotals.get(b) - typeTotals.get(a));
  const labels = types.map(t => SAMPLE_TYPE_LABEL[t] || t);
  const palette = ['#70a5d9','#0f6a47','#5a275e','#649489','#23315f','#431a44','#3e6d9e','#93a89f','#c9daef','#014d34'];  // brand-kit family only
  const traces = yearArr.map((y, i) => ({
    type: 'bar',
    name: String(y),
    data: types.map(t => byTypeYear.get(t)[y] || 0),
    itemStyle: { color: palette[i % palette.length] },
  }));
  reactChartE('chart_sample_type', {
    textStyle: Object.assign({}, EC_FONT, { fontSize: 11 }),
    tooltip: Object.assign({}, EC_TOOLTIP, { trigger: 'item', formatter: p =>
      '<b>' + escapeHtml(p.name) + '</b><br>' + p.seriesName + ': ' + Number(p.value).toLocaleString() + ' samples' }),
    legend: Object.assign({}, EC_LEGEND, { top: 0 }),
    grid: { left: 50, right: 18, top: 36, bottom: 6, containLabel: true },
    xAxis: ecCatAxis(labels, { axisLabel: { color: '#1c2742', fontFamily: CHART_FONT, rotate: 35, interval: 0 } }),
    yAxis: ecValueAxis({ name: 'Samples', min: 0 }),
    series: traces,
  }, { height: 470 });
}

function showTab(name) {
  window.__activeTab = name;
  document.querySelectorAll('#tabnav button').forEach(b =>
    b.classList.toggle('active', b.dataset.tab === name));
  document.body.classList.remove('nav-open');   // close mobile drawer on tab switch
  if (typeof renderSecNav === 'function') renderSecNav(name);
  document.querySelectorAll('.tabpanel').forEach(p => {
    const on = p.dataset.tab === name;
    p.hidden = !on;
    if (on) {
      // Defer the resize past layout: charts sized while the panel was hidden
      // (zero width), so a synchronous resize here still measures the
      // pre-layout box. Double rAF runs after the browser has laid out the
      // now-visible panel. Plotly keeps the map; echarts owns everything else.
      const graphs = p.querySelectorAll('.js-plotly-plot');
      requestAnimationFrame(() => requestAnimationFrame(() => {
        graphs.forEach(g => { try { Plotly.Plots.resize(g); } catch (e) {} });
        resizeAllECharts();
      }));
    }
  });
}
document.getElementById('tabnav').addEventListener('click', e => {
  const b = e.target.closest('button[data-tab]');
  if (b) {
    showTab(b.dataset.tab);
    // Sync the open tab into the URL hash immediately so a "copy link" right
    // after a tab click carries the right tab (not just after the next filter).
    const _h = serializeState();
    history.replaceState(null, '', _h ? '#' + _h : location.pathname + location.search);
  }
});
document.getElementById('tests_toggle').addEventListener('click', e => {
  const b = e.target.closest('button[data-t]'); if (!b) return;
  _testsKind = b.dataset.t;
  document.querySelectorAll('#tests_toggle button').forEach(x => x.classList.toggle('active', x === b));
  renderTests(_testsLastRows);
});

function renderAll(rows) {
  // Single filter tier (2026-07-16): every figure derives from the one filtered
  // set. rowsActive (severity events only) is a local derivation used solely by
  // the two intrinsically severity-event charts (severity-month, heatmap).
  const rowsActive = rows.filter(r => r[COLS.severity] !== 'none');

  document.getElementById('meta_rows').textContent = FACETS.row_count.toLocaleString();
  document.getElementById('meta_range').textContent = FACETS.date_min + ' → ' + FACETS.date_max;
  window.__mapRows = rows;   // map metric/tile toggles re-render on this set

  // Chip counts are refreshed in applyFilters (with each group's own filter
  // excluded from its scope) — not here. (2026-08-27)
  renderKpis(rows);
  renderDataQualitySummary(rows);
  renderGsoAudit(rows);
  renderGsoInfoTable(rows);
  renderMap(rows);
  renderTrend(rows);
  renderYoY(rows);
  renderSector(rows);
  renderGsoCategory(rows);
  renderSampleTypeDistribution(rows);
  renderChains(rows);
  renderDow(rows);
  renderRepeatTable(rows);
  renderTopSubtypes(rows);
  renderTopMicrobes(rows);
  renderOfficialTestTable();         // year-aware per-test breakdown (2024 ours · 2025 official)
  renderSeverityMonth(rowsActive);   // intrinsically severity-event
  renderHeatmap(rowsActive);         // intrinsically severity-event
  renderTests(rows);
  const cnt = document.getElementById('modal_record_count'); if (cnt) cnt.textContent = rows.length.toLocaleString();
}

let modalPage = 1;
const modalPageSize = 50;
let modalRows = [];
// The rows currently shown in the modal AFTER the in-modal search box + verdict
// dropdown are applied. Kept in sync by renderModalTable so the CSV export
// matches what the user sees, not the pre-search set. (audit 2026-08-20)
let modalFilteredRows = [];

function openRecordsModal(customRows, title) {
  modalRows = customRows || window.__mapRows || ROWS || [];
  modalPage = 1;
  const modal = document.getElementById('records_modal');
  if (modal) modal.style.display = 'flex';
  if (title) document.getElementById('modal_subtitle').textContent = title;
  else document.getElementById('modal_subtitle').textContent = 'Showing ' + modalRows.length.toLocaleString() + ' matching sample records';
  renderModalTable();
}

function closeRecordsModal() {
  const modal = document.getElementById('records_modal');
  if (modal) modal.style.display = 'none';
}

function renderModalTable() {
  const query = (document.getElementById('modal_search')?.value || '').toLowerCase().trim();
  const verdict = document.getElementById('modal_verdict_filter')?.value || 'ALL';
  
  let filtered = modalRows.filter(r => {
    if (verdict === 'FAIL' && r[COLS.failure] !== 1) return false;
    if (verdict === 'PASS' && r[COLS.failure] !== 0) return false;
    if (!query) return true;
    const sId = String(r[COLS.sample_id] || '').toLowerCase();
    const sNm = String(r[COLS.sample_name] || '').toLowerCase();
    const fac = String(r[COLS.facility] || '').toLowerCase();
    const chn = String(r[COLS.chain] || '').toLowerCase();
    return sId.includes(query) || sNm.includes(query) || fac.includes(query) || chn.includes(query);
  });
  modalFilteredRows = filtered;   // export mirrors the on-screen (searched) set

  const total = filtered.length;
  const totalPages = Math.ceil(total / modalPageSize) || 1;
  if (modalPage > totalPages) modalPage = totalPages;
  if (modalPage < 1) modalPage = 1;

  const start = (modalPage - 1) * modalPageSize;
  const end = Math.min(start + modalPageSize, total);
  const pageRows = filtered.slice(start, end);

  const tbody = document.getElementById('modal_tbody');
  if (!tbody) return;
  
  if (pageRows.length === 0) {
    tbody.innerHTML = '<tr><td colspan="8" style="text-align:center; padding:30px" class="muted">No matching records found.</td></tr>';
  } else {
    tbody.innerHTML = pageRows.map(r => {
      const yr = r[COLS.year];
      const dt = r[COLS.date] || '—';
      const sId = r[COLS.sample_id] || '—';
      const sNm = r[COLS.sample_name] || '—';
      const fac = state.show_facility
        ? ((r[COLS.chain] ? `<b>${escapeHtml(r[COLS.chain])}</b> · ` : '') + escapeHtml(r[COLS.facility] || '—'))
        : `منشأة حيوية #${(hashString(r[COLS.sample_id] || r[COLS.facility] || '100') % 9000) + 1000}`;
      const sec = r[COLS.sector] || '—';
      const cat = r[COLS.gso_category] || '—';
      const isFail = r[COLS.failure] === 1;
      const tests = (r[COLS.failed_tests] || []).join(', ');
      const badge = isFail ? `<span class="badge-red">Non-compliant (${tests || 'Failed'})</span>` : `<span class="badge-green">Compliant</span>`;
      return `<tr><td>${yr}</td><td>${dt}</td><td><code>${escapeHtml(sId)}</code></td><td class="ar">${escapeHtml(sNm)}</td><td>${fac}</td><td>${sec}</td><td>${cat}</td><td>${badge}</td></tr>`;
    }).join('');
  }

  document.getElementById('modal_pagination_label').textContent = total > 0 ? `Showing ${start + 1}-${end} of ${total.toLocaleString()}` : '0 records';
  document.getElementById('modal_page_info').textContent = `Page ${modalPage} of ${totalPages}`;
  document.getElementById('modal_prev_btn').disabled = modalPage <= 1;
  document.getElementById('modal_next_btn').disabled = modalPage >= totalPages;
}

function prevModalPage() { modalPage--; renderModalTable(); }
function nextModalPage() { modalPage++; renderModalTable(); }

function exportModalCSV() {
  // Export exactly what the table shows (after the in-modal search + verdict
  // filter), falling back to the full set if the table hasn't rendered yet.
  const rows = (modalFilteredRows && modalFilteredRows.length) ? modalFilteredRows : (modalRows || []);
  if (!rows.length) return alert('No data to export.');
  let csv = 'Year,Date,Sample ID,Sample Name,Facility,Sector,Category,Failure,Failed Tests\n';
  rows.forEach(r => {
    const tests = (r[COLS.failed_tests] || []).join(';');
    const facVal = state.show_facility
      ? (r[COLS.facility] || '')
      : `منشأة حيوية #${(hashString(r[COLS.sample_id] || r[COLS.facility] || '100') % 9000) + 1000}`;
    csv += `"${r[COLS.year]}","${r[COLS.date] || ''}","${r[COLS.sample_id] || ''}","${(r[COLS.sample_name] || '').replace(/"/g, '""')}","${facVal.replace(/"/g, '""')}","${r[COLS.sector] || ''}","${r[COLS.gso_category] || ''}","${r[COLS.failure]}","${tests}"\n`;
  });
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = 'microbiology_sample_records.csv';
  a.click();
}

document.addEventListener('keydown', e => { if (e.key === 'Escape') closeRecordsModal(); });

// ─── Sidebar menu: section subnav + scrollspy + mobile drawer (2026-08-26) ───
// "On this page" lists the cards of the active tab; clicking one switches the
// tab (if needed) and smooth-scrolls to the card. A scrollspy highlights the
// link for the card currently in view.
const SEC_NAV = {
  overview:  [['card_map', 'Riyadh map'],
              ['card_trend', 'Non-compliance over time'],
              ['card_topmicrobes', 'Top failed tests']],
  location:  [['card_sector', 'Sectors'],
              ['card_heatmap', 'Severity × GSO category'],
              ['card_repeat', 'Repeat-offender chains']],
  products:  [['card_gsocat', 'GSO categories'],
              ['card_sampletype', 'Sample-type distribution'],
              ['card_subtypes', 'Most-contaminated subtypes'],
              ['card_chains', 'Top chains']],
  organisms: [['card_tests', 'Non-compliant tests'],
              ['card_sevmonth', 'Severity by month']],
  gso:       [['card_gsoaudit', 'Panel completeness'],
              ['card_gsotable', 'GSO categories table'],
              ['card_dq', 'Data quality'],
              ['card_yoy', 'Year-on-year'],
              ['card_dow', 'Day of week']],
};
let _secObserver = null;
function observeSections() {
  if (_secObserver) _secObserver.disconnect();
  if (!('IntersectionObserver' in window)) return;
  const links = Array.from(document.querySelectorAll('#secnav a'));
  const byId = new Map(links.map(a => [a.dataset.sec, a]));
  _secObserver = new IntersectionObserver(entries => {
    entries.forEach(en => {
      if (!en.isIntersecting) return;
      links.forEach(l => l.classList.remove('active'));
      const a = byId.get(en.target.id);
      if (a) a.classList.add('active');
    });
  }, { rootMargin: '-90px 0px -65% 0px' });
  byId.forEach((a, id) => {
    const el = document.getElementById(id);
    if (el && !el.closest('.tabpanel').hidden) _secObserver.observe(el);
  });
}
function renderSecNav(tab) {
  const host = document.getElementById('secnav');
  if (!host) return;
  host.innerHTML = (SEC_NAV[tab] || []).map(([id, label]) =>
    '<a href="#' + id + '" data-sec="' + id + '"><span class="sn-txt">'
    + escapeHtml(label) + '</span></a>').join('');
  host.querySelectorAll('a').forEach(a => a.addEventListener('click', e => {
    e.preventDefault();
    const el = document.getElementById(a.dataset.sec);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    document.body.classList.remove('nav-open');
  }));
  observeSections();
}
(function initSidebar() {
  const burger = document.getElementById('nav_burger');
  const backdrop = document.getElementById('nav_backdrop');
  if (burger) burger.addEventListener('click', () => document.body.classList.toggle('nav-open'));
  if (backdrop) backdrop.addEventListener('click', () => document.body.classList.remove('nav-open'));
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') document.body.classList.remove('nav-open');
  });
  renderSecNav(window.__activeTab || 'overview');
})();

// Collapsible sidebar (2026-08-27): on desktop the menu folds to an icon-only
// rail to give charts the full width; the choice persists in localStorage.
// The mobile drawer (<1100px) is unaffected — the toggle button is hidden there.
(function initCollapse() {
  const btn = document.getElementById('nav_collapse');
  if (!btn) return;
  const sync = () => {
    const c = document.body.classList.contains('nav-collapsed');
    btn.innerHTML = c ? '»' : '«&nbsp;<span class="sn-txt">Collapse</span>';
    btn.title = c ? 'Expand menu' : 'Collapse menu';
  };
  if (localStorage.getItem('micro_nav_collapsed') === '1') {
    document.body.classList.add('nav-collapsed');
  }
  sync();
  btn.addEventListener('click', () => {
    document.body.classList.toggle('nav-collapsed');
    localStorage.setItem('micro_nav_collapsed',
      document.body.classList.contains('nav-collapsed') ? '1' : '0');
    sync();
    // Plotly's responsive mode listens for window resize — nudge it after the
    // 0.25s margin transition so charts reflow to the new content width.
    setTimeout(() => window.dispatchEvent(new Event('resize')), 280);
  });
})();

deserializeState(location.hash);
applyFilters();
// Inline on* attributes in the markup (records-modal buttons, facility-names
// toggle, min-volume input) resolve in global scope — re-export what they call
// now that all logic lives inside startDashboard.
Object.assign(window, {
  state, applyFilters, toggleFacilityNames,
  openRecordsModal, closeRecordsModal, renderModalTable,
  prevModalPage, nextModalPage, exportModalCSV,
});
}

if (window.__EMBEDDED_PAYLOAD__) {
  startDashboard(window.__EMBEDDED_PAYLOAD__);
} else {
  fetch('dashboard_data.json').then(r => {
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return r.json();
  }).then(startDashboard).catch(err => {
    document.body.insertAdjacentHTML('afterbegin',
      '<div style="margin:20px;padding:16px 20px;background:#fee2e2;border:1px solid #431a44;border-radius:10px;font:14px sans-serif">Failed to load <code>dashboard_data.json</code> (' + err.message + '). Serve this folder over HTTP (e.g. <code>python server.py</code> from the repo root) — opening via file:// blocks fetch(). The single-file report <code>../reports/microbiology_dashboard.html</code> works anywhere.</div>');
  });
}
