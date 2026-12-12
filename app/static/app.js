/* Ollama Debug Monitor — vanilla SPA + Chart.js (no build step) */

const REFRESH_MS = 5000;
const PALETTE = ['#58a6ff', '#3fb950', '#d29922', '#bc8cff', '#f778ba', '#39c5cf'];

/* ---------------------------------------------------------------- i18n */
const I18N = {
  en: {
    'status.running': 'scraper active',
    'status.stopped': 'scraper stopped',
    'status.error': 'API error',
    'status.detail': '{lines} lines · last log {age} ago{model}{tasks}',
    'status.model': ' · model {model}',
    'status.tasks': ' · {n} generation(s) in progress',
    'period': 'Period',
    'win.all': 'All',
    'win.7d': '7 d',
    'kpi.requests': 'Requests',
    'kpi.prompt_tokens': 'Prompt tokens',
    'kpi.gen_tokens': 'Generated tokens',
    'kpi.cost': 'Estimated cost ($)',
    'kpi.inst_gen': 'Instantaneous gen. throughput (t/s)',
    'kpi.avg_gen': 'Avg gen. throughput (t/s)',
    'kpi.inst_prompt': 'Instantaneous prompt throughput (t/s)',
    'kpi.avg_prompt': 'Avg prompt throughput (t/s)',
    'sub.per_hour': '≈ {n} / h',
    'sub.avg_per_req': 'avg {n} / req',
    'sub.range': 'range {a}–{b} t/s',
    'sub.none_gen': 'no recent generation',
    'sub.none_prompt': 'no recent prompt evaluation',
    'sub.window3s': '3 s sliding window',
    'sub.evaluating': 'evaluation in progress',
    'sub.last_request': 'last request completed',
    'sub.ago': '{n} s ago',
    'sub.pricing': '{in} $/M input · {out} $/M output',
    'sub.pricing_zero': '{pricing} (zero pricing: local service)',
    'chart.tps': 'Generation throughput per request (t/s)',
    'chart.tokens': 'Tokens per request (stacked)',
    'chart.hist': 'Prompt size distribution',
    'chart.live': 'Live throughput (last 15 minutes)',
    'table.title': 'Recent requests',
    'table.time': 'Time',
    'table.endpoint': 'Endpoint',
    'table.prompt': 'Prompt',
    'table.gen': 'Generated',
    'table.gen_tps': 'gen. t/s',
    'table.prompt_tps': 'prompt t/s',
    'table.duration': 'Duration',
    'table.state': 'State',
    'tag.ok': 'ok',
    'tag.truncated': 'truncated',
    'footer': 'refreshed at {t} · {n} requests shown · scraper instance #{i}',
    'pop.title': 'Estimated cost pricing',
    'pop.input': 'Input — $ / 1M tokens',
    'pop.output': 'Output — $ / 1M tokens',
    'pop.apply': 'Apply',
    'pop.reset': 'Server defaults',
    'pop.note': 'Persisted in this browser (localStorage).',
    'btn.refresh': 'Refresh now',
    'btn.settings': 'Pricing used for the cost estimate',
    'btn.lang': 'Changer de langue',
  },
  fr: {
    'status.running': 'scraper actif',
    'status.stopped': 'scraper arrêté',
    'status.error': 'erreur API',
    'status.detail': '{lines} lignes · dernière ligne il y a {age}{model}{tasks}',
    'status.model': ' · modèle {model}',
    'status.tasks': ' · {n} génération(s) en cours',
    'period': 'Période',
    'win.all': 'Tout',
    'win.7d': '7 j',
    'kpi.requests': 'Requêtes',
    'kpi.prompt_tokens': 'Tokens prompt',
    'kpi.gen_tokens': 'Tokens générés',
    'kpi.cost': 'Coût estimé ($)',
    'kpi.inst_gen': 'Débit instantané génér. (t/s)',
    'kpi.avg_gen': 'Débit moyen génér. (t/s)',
    'kpi.inst_prompt': 'Débit instantané prompt (t/s)',
    'kpi.avg_prompt': 'Débit moyen prompt (t/s)',
    'sub.per_hour': '≈ {n} / h',
    'sub.avg_per_req': 'moy. {n} / req',
    'sub.range': 'plage {a}–{b} t/s',
    'sub.none_gen': 'aucune génération récente',
    'sub.none_prompt': 'pas d’évaluation de prompt récente',
    'sub.window3s': 'fenêtre 3 s glissante',
    'sub.evaluating': 'évaluation en cours',
    'sub.last_request': 'dernière requête terminée',
    'sub.ago': 'il y a {n} s',
    'sub.pricing': '{in} $/M entrée · {out} $/M sortie',
    'sub.pricing_zero': '{pricing} (tarifs à 0 : service local)',
    'chart.tps': 'Débit de génération par requête (t/s)',
    'chart.tokens': 'Tokens par requête (empilé)',
    'chart.hist': 'Taille des prompts',
    'chart.live': 'Débit temps réel (15 dernières minutes)',
    'table.title': 'Dernières requêtes',
    'table.time': 'Heure',
    'table.endpoint': 'Endpoint',
    'table.prompt': 'Prompt',
    'table.gen': 'Générés',
    'table.gen_tps': 't/s gén.',
    'table.prompt_tps': 't/s prompt',
    'table.duration': 'Durée',
    'table.state': 'État',
    'tag.ok': 'ok',
    'tag.truncated': 'tronqué',
    'footer': 'rafraîchi à {t} · {n} requêtes affichées · instance scraper #{i}',
    'pop.title': 'Tarifs du coût estimé',
    'pop.input': 'Entrée — $ / 1M tokens',
    'pop.output': 'Sortie — $ / 1M tokens',
    'pop.apply': 'Appliquer',
    'pop.reset': 'Défauts serveur',
    'pop.note': 'Persisté dans ce navigateur (localStorage).',
    'btn.refresh': 'Rafraîchir maintenant',
    'btn.settings': 'Tarifs utilisés pour le coût estimé',
    'btn.lang': 'Switch language',
  },
};

let lang = localStorage.getItem('monitor-lang')
  || ((navigator.language || 'en').toLowerCase().startsWith('fr') ? 'fr' : 'en');

function t(key, vars) {
  let s = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
  if (vars) for (const k of Object.keys(vars)) s = s.split(`{${k}}`).join(vars[k]);
  return s;
}

function applyI18n() {
  document.documentElement.lang = lang;
  rebuildFormatters();
  document.querySelectorAll('[data-i18n]').forEach((el) => {
    el.textContent = t(el.dataset.i18n);
  });
  document.querySelectorAll('[data-i18n-title]').forEach((el) => {
    el.title = t(el.dataset.i18nTitle);
  });
  $('btn-lang').textContent = lang === 'en' ? 'FR' : 'EN';
}

/* ---------------------------------------------------------------- state */
let windowSec = 86400; // active window (0 = all)
let cache = { reqs: [], samples: [], live: [] };
let serverPricing = { in: 0, out: 0 }; // server-default pricing
let pricing = { in: 0, out: 0 };       // effective pricing (localStorage override)
const charts = {};

/* ---------------------------------------------------------------- helpers */
const $ = (id) => document.getElementById(id);
let nf = new Intl.NumberFormat('en-US');
let nfCompact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 });

function rebuildFormatters() {
  const loc = lang === 'fr' ? 'fr-FR' : 'en-US';
  nf = new Intl.NumberFormat(loc);
  nfCompact = new Intl.NumberFormat(loc, { notation: 'compact', maximumFractionDigits: 1 });
}

function fmtTime(epochSec) {
  return new Date(epochSec * 1000).toLocaleTimeString(lang === 'fr' ? 'fr-FR' : 'en-GB');
}
function fmtDateTime(epochSec) {
  return new Date(epochSec * 1000).toLocaleString(lang === 'fr' ? 'fr-FR' : 'en-GB', {
    day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
  });
}
function fmtNum(n) { return n == null ? '–' : nf.format(n); }
function fmtCompact(n) { return n == null ? '–' : nfCompact.format(n); }
function fmtMoney(n) {
  if (n == null || !isFinite(n)) return '–';
  if (n >= 1000) return '$' + nf.format(Math.round(n));
  if (n >= 1) return '$' + n.toFixed(2);
  if (n >= 0.01) return '$' + n.toFixed(3);
  if (n > 0) return '$' + n.toFixed(4);
  return '$0';
}
function fmtDuration(ms) {
  if (ms == null) return '–';
  if (ms < 1000) return Math.round(ms) + ' ms';
  return (ms / 1000).toFixed(1) + ' s';
}
function relTime(epochSec) {
  if (!epochSec) return lang === 'fr' ? 'jamais' : 'never';
  const d = Math.max(0, Date.now() / 1000 - epochSec);
  if (d < 60) return Math.round(d) + ' s';
  if (d < 3600) return Math.round(d / 60) + ' min';
  return (d / 3600).toFixed(1) + ' h';
}

/* ---------------------------------------------------------------- pricing */
function loadPricingOverride() {
  try { return JSON.parse(localStorage.getItem('monitor-pricing') || 'null'); }
  catch { return null; }
}
function applyPricing() {
  const ov = loadPricingOverride();
  pricing = ov || { ...serverPricing };
  $('price-in').value = pricing.in;
  $('price-out').value = pricing.out;
}

/* ---------------------------------------------------------------- Chart.js setup */
Chart.defaults.color = '#8b949e';
Chart.defaults.borderColor = '#2d333b';
Chart.defaults.animation = false;

function timeAxis(scaleOpts = {}) {
  return {
    type: 'linear',
    ticks: {
      callback: (v) => fmtTime(v),
      maxTicksLimit: 8,
    },
    ...scaleOpts,
  };
}

function initCharts() {
  charts.tps = new Chart($('tpsChart'), {
    type: 'scatter',
    data: { datasets: [{ label: 't/s', data: [], backgroundColor: '#58a6ff', pointRadius: 3 }] },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: { x: timeAxis(), y: { title: { display: true, text: 'tokens/s' }, beginAtZero: true } },
      plugins: { tooltip: { callbacks: {
        label: (c) => `${fmtDateTime(c.parsed.x)} — ${c.parsed.y.toFixed(1)} t/s`,
      } } },
    },
  });

  charts.tokens = new Chart($('tokensChart'), {
    type: 'bar',
    data: {
      labels: [],
      datasets: [
        { label: 'Prompt', data: [], backgroundColor: '#bc8cff' },
        { label: 'Generated', data: [], backgroundColor: '#3fb950' },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: { x: { stacked: true, ticks: { maxTicksLimit: 8, callback: v => charts.tokens.$labels?.[v] || '' } },
                y: { stacked: true, beginAtZero: true } },
    },
  });

  charts.hist = new Chart($('histChart'), {
    type: 'bar',
    data: {
      labels: ['< 100', '100–500', '500–1k', '1k–2k', '2k–5k', '5k–10k', '> 10k'],
      datasets: [{ label: 'Requests', data: [0, 0, 0, 0, 0, 0, 0], backgroundColor: '#d29922' }],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
    },
  });

  charts.live = new Chart($('liveChart'), {
    type: 'line',
    data: { datasets: [] },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: { x: timeAxis(), y: { title: { display: true, text: 't/s' }, beginAtZero: true } },
      plugins: {
        legend: { display: false },  // one entry per task: too noisy, tooltips suffice
        tooltip: { callbacks: {
          title: (items) => items.length ? fmtDateTime(items[0].parsed.x) : '',
          label: (c) => `${c.dataset.label} — ${c.parsed.y.toFixed(1)} t/s`,
        } },
      },
    },
  });
}

/* ---------------------------------------------------------------- aggregation */
function filteredReqs() {
  if (!windowSec) return cache.reqs;
  const cutoff = Date.now() / 1000 - windowSec;
  return cache.reqs.filter((r) => r.ts_end >= cutoff);
}

function updateKpis(reqs) {
  let prompt = 0, gen = 0, genMs = 0, promptMs = 0;
  let minGen = Infinity, maxGen = -Infinity, minP = Infinity, maxP = -Infinity;
  for (const r of reqs) {
    prompt += r.prompt_tokens || 0;
    gen += r.generated_tokens || 0;
    genMs += r.gen_ms || 0;
    promptMs += r.prompt_ms || 0;
    if (r.gen_tps != null) { minGen = Math.min(minGen, r.gen_tps); maxGen = Math.max(maxGen, r.gen_tps); }
    if (r.prompt_tps != null) { minP = Math.min(minP, r.prompt_tps); maxP = Math.max(maxP, r.prompt_tps); }
  }
  const n = reqs.length;

  // duration of the visible window (chosen one, else data span)
  let hours = windowSec / 3600;
  if (!windowSec && n) {
    const ts = reqs.map((r) => r.ts_end);
    hours = Math.max((Math.max(...ts) - Math.min(...ts)) / 3600, 1 / 60);
  }

  $('kpi-count').textContent = nf.format(n);
  $('kpi-count-sub').textContent = hours > 0 ? t('sub.per_hour', { n: nf.format(Math.round(n / hours)) }) : '';
  $('kpi-prompt').textContent = fmtCompact(prompt);
  $('kpi-prompt-sub').textContent = n ? t('sub.avg_per_req', { n: nf.format(Math.round(prompt / n)) }) : '';
  $('kpi-gen').textContent = fmtCompact(gen);
  $('kpi-gen-sub').textContent = n ? t('sub.avg_per_req', { n: nf.format(Math.round(gen / n)) }) : '';
  $('kpi-tps').textContent = genMs ? (gen / (genMs / 1000)).toFixed(1) : '–';
  $('kpi-tps-sub').textContent = n && isFinite(minGen) ? t('sub.range', { a: minGen.toFixed(0), b: maxGen.toFixed(0) }) : '';
  $('kpi-ptps').textContent = promptMs ? (prompt / (promptMs / 1000)).toFixed(1) : '–';
  $('kpi-ptps-sub').textContent = n && isFinite(minP) ? t('sub.range', { a: minP.toFixed(0), b: maxP.toFixed(0) }) : '';

  // estimated cost: prompt tokens (input) + generated tokens (output), $/1M
  const cost = (prompt / 1e6) * pricing.in + (gen / 1e6) * pricing.out;
  $('kpi-cost').textContent = fmtMoney(cost);
  const pricingLabel = t('sub.pricing', { in: pricing.in, out: pricing.out });
  $('kpi-cost-sub').textContent =
    pricing.in === 0 && pricing.out === 0 ? t('sub.pricing_zero', { pricing: pricingLabel }) : pricingLabel;
}

function updateInstantKpis(inst) {
  const now = Date.now() / 1000;
  const fresh = (ts) => ts != null && now - ts < 10;
  const g = inst.gen || {};
  const p = inst.prompt || {};

  if (fresh(g.ts)) {
    $('kpi-tps-inst').textContent = g.tps.toFixed(1);
    $('kpi-tps-inst-sub').textContent =
      `${g.live ? t('sub.window3s') : t('sub.last_request')} · ${t('sub.ago', { n: Math.max(0, Math.round(now - g.ts)) })}`;
  } else {
    $('kpi-tps-inst').textContent = '–';
    $('kpi-tps-inst-sub').textContent = t('sub.none_gen');
  }

  if (fresh(p.ts)) {
    $('kpi-ptps-inst').textContent = p.tps.toFixed(1);
    $('kpi-ptps-inst-sub').textContent =
      `${p.live ? t('sub.evaluating') : t('sub.last_request')} · ${t('sub.ago', { n: Math.max(0, Math.round(now - p.ts)) })}`;
  } else {
    $('kpi-ptps-inst').textContent = '–';
    $('kpi-ptps-inst-sub').textContent = t('sub.none_prompt');
  }
}

function updateTpsChart(reqs) {
  const pts = reqs
    .filter((r) => r.gen_tps != null)
    .map((r) => ({ x: r.ts_end, y: r.gen_tps }));
  charts.tps.data.datasets[0].data = pts;
  charts.tps.update();
}

function updateTokensChart(reqs) {
  const nb = 40;
  const now = Date.now() / 1000;
  const span = windowSec || Math.max(3600, now - (reqs.length ? Math.min(...reqs.map((r) => r.ts_end)) : now));
  const start = now - span;
  const bw = span / nb;
  const prompt = new Array(nb).fill(0);
  const gen = new Array(nb).fill(0);
  const labels = [];
  for (const r of reqs) {
    let i = Math.floor((r.ts_end - start) / bw);
    if (i < 0) i = 0;
    if (i >= nb) i = nb - 1;
    prompt[i] += r.prompt_tokens || 0;
    gen[i] += r.generated_tokens || 0;
  }
  for (let i = 0; i < nb; i++) labels.push(fmtTime(start + i * bw));
  charts.tokens.$labels = labels;
  charts.tokens.data.labels = labels;
  charts.tokens.data.datasets[0].data = prompt;
  charts.tokens.data.datasets[1].data = gen;
  charts.tokens.update();
}

function updateHistChart(reqs) {
  const buckets = [0, 0, 0, 0, 0, 0, 0];
  for (const r of reqs) {
    const n = r.prompt_tokens || 0;
    if (n < 100) buckets[0]++;
    else if (n < 500) buckets[1]++;
    else if (n < 1000) buckets[2]++;
    else if (n < 2000) buckets[3]++;
    else if (n < 5000) buckets[4]++;
    else if (n < 10000) buckets[5]++;
    else buckets[6]++;
  }
  charts.hist.data.datasets[0].data = buckets;
  charts.hist.update();
}

function updateLiveChart(samples) {
  const cutoff = Date.now() / 1000 - 900;
  const byTask = new Map();
  for (const s of samples) {
    if (s.ts < cutoff) continue;
    if (!byTask.has(s.task_id)) byTask.set(s.task_id, []);
    byTask.get(s.task_id).push(s);
  }
  charts.live.data.datasets = [...byTask.entries()].map(([taskId, rows], i) => {
    rows.sort((a, b) => a.ts - b.ts);
    return {
      label: `task ${taskId}`,
      data: rows.map((r) => ({ x: r.ts, y: r.tg })),
      borderColor: PALETTE[i % PALETTE.length],
      backgroundColor: PALETTE[i % PALETTE.length],
      pointRadius: 0,
      borderWidth: 1.5,
    };
  });
  charts.live.update();
}

function updateTable(reqs) {
  const tbody = $('req-table').querySelector('tbody');
  const rows = reqs.slice(0, 25).map((r) => {
    const state = r.truncated
      ? `<span class="tag trunc">${t('tag.truncated')}</span>`
      : `<span class="tag">${t('tag.ok')}</span>`;
    return `<tr>
      <td>${fmtDateTime(r.ts_end)}</td>
      <td>${r.endpoint || '–'}</td>
      <td class="num">${fmtNum(r.prompt_tokens)}</td>
      <td class="num">${fmtNum(r.generated_tokens)}</td>
      <td class="num">${r.gen_tps != null ? r.gen_tps.toFixed(1) : '–'}</td>
      <td class="num">${r.prompt_tps != null ? r.prompt_tps.toFixed(1) : '–'}</td>
      <td class="num">${fmtDuration(r.total_ms)}</td>
      <td>${state}</td>
    </tr>`;
  });
  tbody.innerHTML = rows.join('');
}

// full render from cache (period change, pricing, refresh, language)
function render() {
  const reqsWin = filteredReqs();
  updateKpis(reqsWin);
  updateTpsChart(reqsWin);
  updateTokensChart(reqsWin);
  updateHistChart(reqsWin);
  updateLiveChart(cache.samples);
  updateTable(reqsWin);
  return reqsWin.length;
}

/* ---------------------------------------------------------------- refresh loop */
async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url} → ${res.status}`);
  return res.json();
}

async function refresh() {
  try {
    const [health, reqs, samples, live] = await Promise.all([
      fetchJson('/api/health'),
      fetchJson('/api/requests?limit=5000'),
      fetchJson('/api/samples?limit=20000'),
      fetchJson('/api/live'),
    ]);
    cache.reqs = reqs.items;
    cache.samples = samples.items;
    cache.live = live.items;
    updateInstantKpis(live.instant || {});

    // scraper status
    const s = health.scraper;
    const badge = $('scraper-status');
    badge.textContent = s.running ? t('status.running') : t('status.stopped');
    badge.className = 'badge ' + (s.running ? 'ok' : 'err');
    $('scraper-detail').textContent = t('status.detail', {
      lines: nf.format(s.lines_processed),
      age: relTime(s.last_ts),
      model: s.model ? t('status.model', { model: s.model.replace(/^registry\.ollama\.ai\//, '') }) : '',
      tasks: s.active_tasks ? t('status.tasks', { n: s.active_tasks }) : '',
    });

    const shown = render();
    $('footer').textContent = t('footer', {
      t: new Date().toLocaleTimeString(lang === 'fr' ? 'fr-FR' : 'en-GB'),
      n: nf.format(shown),
      i: s.instance,
    });
  } catch (err) {
    console.error(err);
    $('scraper-status').textContent = t('status.error');
    $('scraper-status').className = 'badge err';
  }
}

/* ---------------------------------------------------------------- init */
document.querySelectorAll('#windows button').forEach((btn) => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('#windows button').forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    windowSec = parseInt(btn.dataset.win, 10);
    render();
  });
});

// language toggle
$('btn-lang').addEventListener('click', () => {
  lang = lang === 'en' ? 'fr' : 'en';
  localStorage.setItem('monitor-lang', lang);
  applyI18n();
  render();
  refresh();
});

// pricing popover
$('btn-settings').addEventListener('click', (e) => {
  e.stopPropagation();
  $('pricing-pop').classList.toggle('hidden');
});
$('pricing-pop').addEventListener('click', (e) => e.stopPropagation());
document.addEventListener('click', () => $('pricing-pop').classList.add('hidden'));
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') $('pricing-pop').classList.add('hidden');
});
$('price-save').addEventListener('click', () => {
  const pin = Math.max(0, parseFloat($('price-in').value) || 0);
  const pout = Math.max(0, parseFloat($('price-out').value) || 0);
  localStorage.setItem('monitor-pricing', JSON.stringify({ in: pin, out: pout }));
  applyPricing();
  render();
});
$('price-reset').addEventListener('click', () => {
  localStorage.removeItem('monitor-pricing');
  applyPricing();
  render();
});

// refresh button: force an immediate refresh
$('btn-refresh').addEventListener('click', () => {
  const b = $('btn-refresh');
  b.classList.add('spinning');
  refresh().finally(() => setTimeout(() => b.classList.remove('spinning'), 600));
});

applyI18n();
initCharts();
fetchJson('/api/config')
  .then((cfg) => {
    serverPricing = { in: cfg.price_input_mtok, out: cfg.price_output_mtok };
    applyPricing();
    return refresh();
  })
  .catch(refresh);
setInterval(refresh, REFRESH_MS);