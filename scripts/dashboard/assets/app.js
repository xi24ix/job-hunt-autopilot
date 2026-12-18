/* Job Hunt Autopilot dashboard. Plain JS, no build step, no network beyond this local server.
   API contract: scripts/dashboard/API.md. Every POST sends Content-Type: application/json and X-Job-Hunt: 1. */
'use strict';

// ---------- helpers ----------
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ic = (n, cls = '') => `<svg class="ic ${cls}" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)');
async function call(path, opts) {
  let r;
  try { r = await fetch(path, opts); }
  catch (e) { throw new Error('The dashboard server is not answering. Run /job-hunt:dashboard in Claude Code to start it again; nothing you saved is lost.'); }
  if (opts.file && r.ok) return r;
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(d.error || `The dashboard server answered ${r.status}`), { status: r.status });
  return d;
}
const api = path => call(path, { cache: 'no-store' });
const post = (path, body) => call(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Job-Hunt': '1' }, body: JSON.stringify(body || {}) });
// download through fetch, so a failed export shows its reason instead of saving an error as a file
async function saveFile(url) {
  try {
    const r = await call(url, { cache: 'no-store', file: true }), name = (r.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'export';
    const u = URL.createObjectURL(await r.blob()), l = document.createElement('a');
    l.href = u; l.download = name; document.body.append(l); l.click(); l.remove(); setTimeout(() => URL.revokeObjectURL(u), 60000);
    toast(`Saved ${name} to your Downloads folder.`);
  } catch (ex) { showError(ex); }
}
// web addresses come from job postings: only http(s) links and this server's own files may be opened
const web = u => /^(https?:\/\/|\/(?!\/))/i.test(String(u || '').trim()) ? String(u).trim() : '';
const FOLDER = /mac/i.test(navigator.platform) ? 'Finder' : 'folder';
const fileUrl = rel => '/files/' + rel.split('/').map(encodeURIComponent).join('/');
const dl = url => url ? url + (url.includes('?') ? '&' : '?') + 'download=1' : '';
const pct = v => v == null ? '–' : v + '%';
const n0 = v => v == null ? '–' : v;
const cap1 = s => s ? s[0].toUpperCase() + s.slice(1) : '';

const FAM = { ai_transformation: 'AI transformation', ai_engineering: 'AI engineering and products', product: 'Product', project: 'Project and program',
  business_development: 'Business development', it: 'IT', digital_marketing: 'Digital marketing', design: 'UI/UX and design' };
const PLAT = { linkedin: 'LinkedIn', bayt: 'Bayt', gulftalent: 'GulfTalent', naukrigulf: 'Naukri Gulf', indeed: 'Indeed', remotive: 'Remotive',
  remoteok: 'Remote OK', himalayas: 'Himalayas', wwr: 'We Work Remotely', greenhouse: 'Greenhouse', lever: 'Lever', ashby: 'Ashby',
  direct: 'Company site', manual: 'Added by you' };
const MODE = { onsite: 'Onsite', hybrid: 'Hybrid', remote: 'Remote', unknown: 'Mode not stated' };
const APPLY = { easy_apply: 'Easy Apply', quick_apply: 'Quick apply', external: 'Company form', email: 'By email', unknown: '' };
const STATUS = { new: 'New', filtered_out: 'Filtered out', duplicate: 'Duplicate', scored: 'Scored', low_fit: 'Low fit', maybe: 'Maybe',
  shortlisted: 'Shortlisted', tailored: 'Ready', queued: 'Approved', applying: 'Applying', applied: 'Applied', needs_you: 'Needs you',
  skipped: 'Skipped', failed: 'Failed', closed: 'Closed' };
const OUTCOME = { no_response: 'No response yet', received: 'Received', assessment: 'Assessment', interview: 'Interview', offer: 'Offer', rejected: 'Rejected' };
const KIND = { base: 'Base', improved: 'Improved', role: 'Role', tailored: 'Tailored' };
const TASK = { improve: 'Improve resume', role: 'Role version', tailor: 'Tailor to a job', ats: 'Coverage check', render: 'Re-render',
  followup: 'Follow-up draft', interview_prep: 'Interview prep pack', outreach: 'Outreach drafts', profile_align: 'Profile alignment' };
const stTone = s => ({ applied: 'good', queued: 'act', tailored: 'act', needs_you: 'attn', failed: 'bad', skipped: '', filtered_out: '', low_fit: '' }[s] || '');
const outTone = o => ({ interview: 'good', offer: 'good', assessment: 'good', received: 'act', rejected: 'bad' }[o] || '');

function parseTs(s) { const d = s ? new Date(s) : null; return d && !isNaN(d) ? d : null; }
function rel(s, long) {
  const d = parseTs(s); if (!d) return '';
  const sec = Math.round((Date.now() - d) / 1000);
  if (sec < 45) return long ? 'just now' : 'now';
  const m = Math.round(sec / 60); if (m < 60) return long ? `${m} min ago` : `${m}m`;
  const h = Math.round(m / 60); if (h < 24) return long ? `${h} h ago` : `${h}h`;
  const dd = Math.round(h / 24); if (dd < 7) return long ? (dd === 1 ? 'yesterday' : `${dd} days ago`) : `${dd}d`;
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}
const abs = s => { const d = parseTs(s); return d ? d.toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''; };
const when = (s, long = true) => s ? `<time datetime="${esc(s)}" data-rel="${long ? 'l' : 's'}" title="${esc(abs(s))}">${esc(rel(s, long))}</time>` : '';
function mmss(ms) { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }
function hue(str) { let h = 0; for (const c of String(str)) h = (h * 31 + c.charCodeAt(0)) % 360; return h; }
function initials(co) { const w = String(co || '?').replace(/[^A-Za-z0-9 &]/g, '').split(/\s+/).filter(x => x && x !== '&'); return ((w[0] || '?')[0] + (w[1] ? w[1][0] : '')).toUpperCase(); }
const mono = co => `<span class="mono" style="--h:${hue(co)}" aria-hidden="true">${esc(initials(co))}</span>`;
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

// ---------- state ----------
const S = {
  view: 'today', jobTab: 'ready', studioTab: 'generate', gen: 'improve', atsSrc: 'lib',
  version: null, lastEvent: 0, pulseAt: 0, pulse: null, stats: null, prevFigs: {}, questions: [],
  templates: [], resumes: [], tasks: [], sources: null, claude: null,
  taskSel: null, taskPoll: null, tpl: { improve: null, role: null, tailor: null },
  files: { improve: [], ats: [] }, libKind: 'all', jobQ: '', libQ: '', online: true,
  drafts: {}, pending: false, taskInfo: new Map(), sessionTasks: new Set(), pinned: false, jobCache: {},
};
const sleep = ms => new Promise(r => setTimeout(r, ms));
try { const t = JSON.parse(localStorage.getItem('jh-tpl') || '{}'); Object.assign(S.tpl, t); } catch (e) { /* ignore */ }

// ---------- toasts, confirm, menu, tooltip, copy ----------
function toast(msg, opts = {}) {
  if (opts.bad && $$('#toasts .toast.bad:not(.out)').some(t => t.textContent.trim() === msg)) return;   // several requests failed for one reason
  const el = document.createElement('div');
  el.className = 'toast' + (opts.bad ? ' bad' : '');
  el.innerHTML = `${ic(opts.bad ? 'alert' : 'checkc')}<span>${esc(msg)}</span>`;
  if (opts.action) {
    const b = document.createElement('button'); b.type = 'button'; b.textContent = opts.action;
    b.onclick = () => { opts.onAction(); close(); }; el.append(b);
  }
  $('#toasts').append(el);
  const close = () => { el.classList.add('out'); setTimeout(() => el.remove(), 300); };
  setTimeout(close, opts.ms || (opts.action ? 7000 : 3800));
}
const showError = ex => { if (!(ex.status === 503 && S.pulse?.setup)) toast(ex.message || String(ex), { bad: true, ms: 7000 }); };   // the setup note already says it
// a view that could not load says why and offers a retry, instead of staying blank
const cantLoad = ex => `<div class="empty">${ic('alert')}<b>${S.pulse?.setup ? 'Waiting for setup' : 'This could not be loaded'}</b><p>${esc(S.pulse?.setup ? 'This fills in once setup is finished. See the note at the top of the page.' : ex?.message || 'Try again in a moment.')}</p><button class="btn sm" type="button" data-retry>${ic('refresh', 's')}Try again</button></div>`;
document.addEventListener('click', e => { if (e.target.closest('[data-retry]')) { e.target.closest('[data-retry]').classList.add('busy'); pulse(true).then(refreshView); } });
function confirmBox({ title, text, ok }) {
  const d = $('#confirm');
  $('#cf-title').textContent = title; $('#cf-text').textContent = text; $('#cf-ok').textContent = ok;
  d.returnValue = '';
  d.showModal(); $('#cf-ok').focus();
  return new Promise(res => d.addEventListener('close', () => res(d.returnValue === 'ok'), { once: true }));
}
let openMenu = null;
function closeMenu() { if (openMenu) { openMenu.el.remove(); openMenu.btn.setAttribute('aria-expanded', 'false'); openMenu = null; } }
function menu(btn, items) {
  if (openMenu && openMenu.btn === btn) return closeMenu();
  closeMenu();
  const el = document.createElement('div'); el.className = 'menu'; el.setAttribute('role', 'menu');
  items.forEach(it => {
    const b = document.createElement(it.href ? 'a' : 'button');
    b.setAttribute('role', 'menuitem'); b.innerHTML = ic(it.icon) + esc(it.label);
    if (it.href) { b.href = it.href; if (it.download) b.setAttribute('download', ''); else { b.target = '_blank'; b.rel = 'noopener'; } } else b.type = 'button';
    if (it.danger) b.className = 'danger';
    b.addEventListener('click', () => { closeMenu(); it.run && it.run(); });
    el.append(b);
  });
  (btn.closest('dialog[open]') || document.body).append(el);
  const r = btn.getBoundingClientRect();
  el.style.top = Math.min(r.bottom + 6, innerHeight - el.offsetHeight - 8) + 'px';
  el.style.left = Math.max(8, Math.min(r.right - el.offsetWidth, innerWidth - el.offsetWidth - 8)) + 'px';
  btn.setAttribute('aria-expanded', 'true');
  openMenu = { el, btn };
  el.querySelector('[role=menuitem]').focus();
  el.addEventListener('keydown', e => {
    const its = $$('[role=menuitem]', el), i = its.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); its[(i + 1) % its.length].focus(); }
    if (e.key === 'ArrowUp') { e.preventDefault(); its[(i - 1 + its.length) % its.length].focus(); }
    if (e.key === 'Escape' || e.key === 'Tab') { closeMenu(); btn.focus(); }
  });
}
document.addEventListener('pointerdown', e => { if (openMenu && !openMenu.el.contains(e.target) && !openMenu.btn.contains(e.target)) closeMenu(); });
const tipEl = $('#tip');
function tipShow(html, x, y) {
  tipEl.innerHTML = html; tipEl.classList.add('on');
  const w = tipEl.offsetWidth, h = tipEl.offsetHeight;
  tipEl.style.left = Math.max(8, Math.min(x - w / 2, innerWidth - w - 8)) + 'px';
  tipEl.style.top = Math.max(8, y - h - 12) + 'px';
}
const tipHide = () => tipEl.classList.remove('on');
async function copy(text, quiet) {
  try { await navigator.clipboard.writeText(text); }
  catch (e) { const t = document.createElement('textarea'); t.value = text; document.body.append(t); t.select(); document.execCommand('copy'); t.remove(); }
  if (!quiet) toast(text.length > 60 ? 'Copied' : 'Copied ' + text);
}
document.addEventListener('click', e => { const b = e.target.closest('[data-copy]'); if (b) copy(b.dataset.copy); });

// tablists: arrow keys move between tabs
document.addEventListener('keydown', e => {
  const t = e.target.closest('[role=tab]'); if (!t || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
  const tabs = $$('[role=tab]', t.closest('[role=tablist]')); let i = tabs.indexOf(t);
  i = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : (i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
  e.preventDefault(); tabs[i].focus(); tabs[i].click();
});

// ---------- theme ----------
const THEMES = ['system', 'light', 'dark'];
function applyTheme(t) {
  if (t === 'system') { delete document.documentElement.dataset.theme; localStorage.removeItem('jh-theme'); }
  else { document.documentElement.dataset.theme = t; localStorage.setItem('jh-theme', t); }
  const b = $('#theme');
  b.innerHTML = ic({ system: 'system', light: 'sun', dark: 'moon' }[t], 'l');
  b.setAttribute('aria-label', `Theme: ${t === 'system' ? 'follow system' : t}. Switch theme`);
  b.title = { system: 'Following your system theme', light: 'Light theme', dark: 'Dark theme' }[t];
  if (S.stats) renderDaily();
}
$('#theme').addEventListener('click', () => {
  const cur = document.documentElement.dataset.theme || 'system';
  applyTheme(THEMES[(THEMES.indexOf(cur) + 1) % 3]);
});
applyTheme(document.documentElement.dataset.theme || 'system');

// ---------- router ----------
const VIEWS = ['today', 'jobs', 'pipeline', 'insights', 'studio', 'settings'];
let routeBack = null;
async function route() {
  const [v, sub] = (location.hash.slice(1) || 'today').split('/');
  const view = VIEWS.includes(v) ? v : 'today';
  // unsaved settings: ask before leaving
  if (S.view === 'settings' && S.setDirty && (view !== 'settings' || (sub || 'search') !== S.setTab)) {
    const to = location.hash;
    history.replaceState(null, '', routeBack || '#settings');
    if (!await confirmBox({ title: 'Leave without saving?', text: 'Your settings changes are not saved yet. Leaving discards them.', ok: 'Discard and leave' })) return;
    S.setDirty = false; history.replaceState(null, '', to);
  }
  routeBack = location.hash;
  if (view === 'jobs' && sub) {
    if (sub === 'answers') { S.jobTab = 'questions'; S.qTab = 'answers'; }
    else if (sub === 'questions') { S.jobTab = 'questions'; S.qTab = 'open'; }
    else S.jobTab = sub === 'pipeline' ? 'shortlist' : sub;
  }
  if (view === 'studio' && sub) S.studioTab = sub;
  if (view === 'insights') S.insTab = sub || 'overview';
  if (view === 'settings') S.setTab = sub || 'search';
  const changed = view !== S.view;
  if (S.set && S.view === 'settings') S.set.msg = null;
  S.view = view;
  $$('.view').forEach(el => { el.hidden = el.dataset.view !== view; });
  $$('.nav a').forEach(a => { if (a.dataset.view === view) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  $('#index').hidden = ['studio', 'settings', 'pipeline'].includes(view);
  if ($('#savebar')) $('#savebar').hidden = view !== 'settings' || !S.setDirty;
  if (changed) { const v2 = $(`#v-${view}`); v2.style.animation = 'none'; v2.offsetHeight; v2.style.animation = ''; scrollTo(0, 0); }
  S.pending = false; $('#pending').hidden = true;
  Promise.resolve(refreshView()).then(revealTabs);
  revealTabs();
}
// keep the current nav item and selected tabs scrolled into view in their own (horizontal) strips
function fadeEdges(c) {
  const over = c.scrollWidth > c.clientWidth + 1;
  c.classList.toggle('fl', over && c.scrollLeft > 2);
  c.classList.toggle('fr', over && c.scrollLeft + c.clientWidth < c.scrollWidth - 2);
}
const allStrips = () => $$('.nav, .tabs');
document.addEventListener('scroll', e => { if (e.target.matches?.('.nav, .tabs')) fadeEdges(e.target); }, true);
addEventListener('resize', debounce(() => allStrips().forEach(fadeEdges), 120));
function revealTabs() {
  requestAnimationFrame(() => allStrips().forEach(fadeEdges));
  $$('.nav a[aria-current="page"], .tabs [aria-selected="true"]').forEach(el => {
    const c = el.parentElement; if (!c || c.scrollWidth <= c.clientWidth) return;
    const r = el.getBoundingClientRect(), cr = c.getBoundingClientRect();
    c.scrollLeft += (r.left - cr.left) - (cr.width - r.width) / 2;
  });
}
// live refresh never wipes what you are doing: wait while you type, keep drafts and focus
function isBusy() {
  if ($('#drawer').open || $('#confirm').open || $('#zoom').open || openMenu || $('.pop') || $('dialog.confirm[open]')) return true;
  if ($('#ivp-full')?.open) return true;
  if (S.dragging || (S.view === 'settings' && S.setDirty) || S.abEdit || (S.abAdd && S.abDraft)) return true;
  const a = document.activeElement;
  return !!(a && a.closest('#main') && a.matches('input:not(#jobq):not(#libq):not(#pipeq):not(#abq):not(#fu-all), textarea, select'));
}
function focusKey() {
  const a = document.activeElement; if (!a || !a.closest('#main') || a.id === 'main') return null;
  if (a.id) return { sel: '#' + CSS.escape(a.id), caret: typeof a.selectionStart === 'number' ? a.selectionStart : null };
  const attrs = [...a.attributes].filter(x => x.name.startsWith('data-') && x.value).map(x => `[${x.name}="${CSS.escape(x.value)}"]`).join('');
  return attrs ? { sel: a.tagName.toLowerCase() + attrs } : null;
}
function restoreFocus(k) {
  if (!k) return; const el = $(k.sel);
  if (!el || el === document.activeElement) return;
  el.focus({ preventScroll: true });
  if (k.caret != null && el.setSelectionRange) try { el.setSelectionRange(k.caret, k.caret); } catch (e) { /* not a text field */ }
}
async function liveRefresh() {
  if (isBusy()) { S.pending = true; $('#pending').hidden = false; return; }
  S.pending = false; $('#pending').hidden = true;
  const k = focusKey(); await refreshView(); restoreFocus(k);
}
$('#pending').addEventListener('click', async () => { S.pending = false; $('#pending').hidden = true; await refreshView(); });
addEventListener('hashchange', route);
function refreshView() {
  if (S.view === 'today') return loadToday();
  if (S.view === 'jobs') return loadJobs();
  if (S.view === 'insights') return loadInsights();
  if (S.view === 'studio') return loadStudio();
  if (S.view === 'pipeline') return loadPipeline();
  if (S.view === 'settings') return loadSettings();
}

// ---------- KPI index strip (with the tick) ----------
async function loadStats() {
  S.stats = await api('/api/stats');
  renderKpis();
  $('#scope').textContent = S.stats.scope ? 'Search scope: ' + S.stats.scope : '';
}
function renderKpis() {
  const k = S.stats.kpi, p = S.pulse?.counts || {};
  const today = p.applied_today ?? k.applied_today, cap = k.daily_cap || 1;
  const atsD = k.avg_ats_after != null && k.avg_ats_before != null ? k.avg_ats_after - k.avg_ats_before : null;
  const figs = [
    { id: 'today', k: 'Applied today', v: today, html: `${today}<small>of ${cap}</small>`, meter: Math.min(1, today / cap), title: `${Math.max(cap - today, 0)} left in today's cap` },
    { id: 'week', k: 'This week', v: k.applied_week },
    { id: 'total', k: 'Applied, all time', v: k.applied_total },
    { id: 'resp', k: 'Response rate', v: k.response_rate, html: pct(k.response_rate), title: 'Share of applications that got a human reply (rejection, assessment, interview or offer)' },
    { id: 'int', k: 'Interview rate', v: k.interview_rate, html: pct(k.interview_rate) },
    { id: 'ready', k: 'Ready to apply', v: p.ready ?? k.queued, href: '#today' },
    { id: 'needs', k: 'Needs you', v: p.needs_you ?? k.needs_you, href: '#jobs/needs', attn: (p.needs_you ?? k.needs_you) > 0 },
    { id: 'ats', k: 'Coverage before and after', v: k.avg_ats_after,
      html: k.avg_ats_after == null ? '–' : `<small>${n0(k.avg_ats_before)}</small>${ic('arrow', 's')}${k.avg_ats_after}${atsD != null ? ` <span class="delta ${atsD >= 0 ? 'up' : 'down'}">${ic(atsD >= 0 ? 'up' : 'down')}${Math.abs(atsD)}</span>` : ''}`,
      title: 'Average requirement coverage of applied resumes: base resume, then tailored. Our own estimate, not an ATS score.' },
  ];
  const el = $('#kpis');
  el.innerHTML = figs.map(f => {
    const tag = f.href ? 'a' : 'div';
    return `<${tag} class="fig${f.attn ? ' attn' : ''}" data-fig="${f.id}"${f.href ? ` href="${f.href}"` : ''}${f.title ? ` title="${esc(f.title)}"` : ''}>
      <span class="k">${esc(f.k)}</span><span class="v">${f.html ?? n0(f.v)}</span>${f.meter != null ? `<span class="meter" aria-hidden="true"><i style="transform:scaleX(${f.meter})"></i></span>` : ''}</${tag}>`;
  }).join('');
  // the tick: figures that moved since the last refresh flash and show their delta
  figs.forEach(f => {
    const prev = S.prevFigs[f.id];
    if (prev != null && f.v != null && prev !== f.v) {
      const node = $(`[data-fig="${f.id}"]`, el), d = f.v - prev, good = f.id === 'needs' ? d < 0 : d > 0;
      node.classList.add('tick', f.id === 'needs' && d > 0 ? 'attn' : good ? 'up' : 'down');
      node.insertAdjacentHTML('beforeend', `<span class="delta tick-delta ${good ? 'up' : 'down'}">${ic(d > 0 ? 'up' : 'down')}${Math.abs(d)}</span>`);
    }
    S.prevFigs[f.id] = f.v;
  });
}

// ---------- job pieces ----------
function jobMeta(j) {
  return [j.company, j.location, j.work_mode && j.work_mode !== 'unknown' ? MODE[j.work_mode] : ''].filter(Boolean).map(esc).join(', ');
}
function jobTitle(j) {
  return `<button type="button" class="job-t" data-open="${esc(j.id)}" aria-haspopup="dialog">${esc(j.title)}</button>`;
}
function atsMove(b, a, withLab = true) {
  if (a == null) return `<div class="move"><span class="lab">Not scored</span></div>`;
  const d = b != null ? a - b : null;
  return `<div class="move" aria-label="Requirement coverage ${b != null ? `from ${b} ` : ''}to ${a}">
    <span class="pair-n">${b != null ? `${b}${ic('arrow', 's')}` : ''}<b>${a}</b>${d != null ? `<span class="delta ${d >= 0 ? 'up' : 'down'}">${ic(d >= 0 ? 'up' : 'down')}${Math.abs(d)}</span>` : ''}</span>
    ${withLab ? '<span class="lab">Coverage, base to tailored</span>' : ''}</div>`;
}
function pdfBtn(url, label = 'Resume PDF') {
  return url ? `<a class="btn sm icon" href="${esc(url)}" target="_blank" rel="noopener" aria-label="${esc(label)}" title="${esc(label)}">${ic('file')}</a>` : '';
}
function queueRow(j) {
  const approved = j.status === 'queued';
  const tags = [[PLAT[j.platform] || j.platform, ''], [APPLY[j.apply_type], 'tg-apply'], [j.salary_text, 'tg-sal']].filter(t => t[0]);
  if (j.found_at && j.posted_hours == null) tags.push([`found ${rel(j.found_at, true)}`, 'tg-found']);
  return `<li class="qrow${approved ? ' approved' : ''}" data-id="${esc(j.id)}" tabindex="-1" aria-label="${esc(j.title)} at ${esc(j.company)}, fit ${n0(j.fit_score)}${approved ? ', approved' : ''}">
    ${mono(j.company)}
    <div class="main">${jobTitle(j)}<div class="job-m">${jobMeta(j)}</div>
      <p class="tagline">${tags.map(([t, c]) => `<span${c ? ` class="${c}"` : ''}>${esc(t)}</span>`).join('')}${postedLine(j)}</p>${qualityChips(j)}</div>
    <div class="nums"><div class="fitv"><b>${n0(j.fit_score)}</b><span>fit</span></div>
    ${atsMove(j.ats_before, j.ats_after)}</div>
    <div class="row-act">
      ${pdfBtn(j.resume_url, `Resume PDF for ${j.title}`)}
      ${!web(j.url) ? `<button class="btn sm" type="button" data-act="done_by_me" data-id="${esc(j.id)}" aria-label="I applied myself to ${esc(j.title)}">${ic('usercheck', 's')}I applied myself</button>`
        : approved ? `<span class="approved-tag">${ic('checkc', 's')}Approved</span>`
        : `<button class="btn sm" type="button" data-act="approve" data-id="${esc(j.id)}" aria-label="Approve ${esc(j.title)}">${ic('check', 's')}Approve</button>`}
      <button class="btn sm icon ghost" type="button" data-act="skip" data-id="${esc(j.id)}" aria-label="Skip ${esc(j.title)}" title="Skip">${ic('skip', 's')}</button>
      <button class="btn sm icon ghost" type="button" data-more="${esc(j.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="More for ${esc(j.title)}">${ic('more')}</button>
    </div></li>`;
}
const JOBS = new Map();   // id -> last row seen, for menus and undo
const remember = list => { list.forEach(j => JOBS.set(j.id, j)); return list; };

// Undo puts the job back exactly as it was (the server keeps what the last button press replaced)
const undoAct = (id, done) => act(id, 'undo', null, true).then(ok => ok && toast(done));
async function act(id, action, value, quiet) {
  try { await post(`/api/job/${encodeURIComponent(id)}/action`, { action, value }); }
  catch (ex) {
    showError(ex);
    $$('.leaving, [data-act].busy').forEach(x => x.classList.remove('leaving', 'busy'));   // the refresh below may fail too
    await afterChange().catch(() => {}); return false;
  }   // refresh: bring back a row that was leaving, or show what changed elsewhere
  const j = JOBS.get(id), t = j ? `${j.title}` : 'Job', undo = done => ({ action: 'Undo', onAction: () => undoAct(id, done) });
  if (!quiet) {
    if (action === 'skip') toast(`Skipped ${t}`, undo('Restored'));
    else if (action === 'approve') toast(`Approved. ${t} goes first in the next apply session.`, undo('Approval removed'));
    else if (action === 'done_by_me') toast('Marked as applied by you', undo('Back to how it was'));
    else if (action === 'restore') toast(j?.status === 'queued' ? `Approval removed from ${t}` : `Restored ${t}`);
    else if (action === 'blacklist') toast(`${j?.company || 'Company'} is on your never list`, undo('Removed from your never list'));
    else if (action === 'outcome') toast(`Outcome saved: ${OUTCOME[value] || value}`);
  }
  await afterChange();
  return true;
}
async function afterChange() { S.jobCache = {}; await Promise.all([pulse(true), refreshView()]); }

document.addEventListener('click', async e => {
  const a = e.target.closest('[data-act]');
  if (a) {
    const id = a.dataset.id, action = a.dataset.act;
    if (action === 'blacklist') return neverCompany(id);
    const row = a.closest('.qrow, tr, .nrow');
    a.classList.add('busy');
    if (row && row.matches('.qrow') && action === 'approve') { await act(id, action); const r = $(`.qrow[data-id="${CSS.escape(id)}"]`); if (r && !$('#drawer').open) r.focus({ preventScroll: true }); return; }
    if (row && ['skip', 'done_by_me'].includes(action) && !REDUCED.matches) { row.classList.add('leaving'); await sleep(300); }
    return act(id, action);
  }
  const m = e.target.closest('[data-more]');
  if (m) {
    const j = JOBS.get(m.dataset.more); if (!j) return;
    const items = [{ icon: 'eye', label: 'Details', run: () => openJob(j.id) }];
    if (web(j.url)) items.push({ icon: 'ext', label: 'Open the posting', href: web(j.url) });
    if (j.status === 'queued') items.push({ icon: 'undo', label: 'Remove approval', run: () => act(j.id, 'restore') });
    items.push({ icon: 'ban', label: `Never apply to ${j.company}`, danger: true, run: () => neverCompany(j.id) });
    return menu(m, items);
  }
  const o = e.target.closest('[data-open]');
  if (o) return openJob(o.dataset.open, { tab: o.dataset.otab });
  const pf = e.target.closest('[data-pipefocus]'); if (pf) S.pipeFocus = pf.dataset.pipefocus;
});
async function neverCompany(id) {
  const j = JOBS.get(id);
  const ok = await confirmBox({ title: `Never apply to ${j?.company || 'this company'}?`,
    text: 'Its open jobs are filtered out and new ones are never shown. You can remove the company later in Settings, under “Never apply to”.',
    ok: 'Never this company' });
  if (ok) act(id, 'blacklist');
}
document.addEventListener('change', e => {
  const s = e.target.closest('select[data-outcome]');
  if (s) { const w = s.closest('.oc'); if (w) w.className = 'oc ' + outTone(s.value); act(s.dataset.outcome, 'outcome', s.value); }
});

// ---------- Today ----------
async function loadToday() {
  const [q, needs, qs] = await Promise.all([api('/api/queue'), api('/api/jobs?status=needs_you'), api('/api/questions'), loadStats(), loadHealth(),
    loadFollowups().catch(() => null)].map(p => p.catch(ex => { showError(ex); return null; })));
  healthStrip(); renderPlatforms(); renderDueCard(); loadIvCard();
  if (q) renderQueue(q);
  else if ($('#queue .skel-rows')) { $('#queue').innerHTML = `<li>${cantLoad()}</li>`; $('#queue-sub').textContent = ''; $('#queue-hint').hidden = true; }
  if (needs) renderNeeds(remember(needs));
  if (qs) { S.questions = qs; renderQcall(); }
  if (S.stats) { renderFunnel(); renderDaily(); }
  badges();
}
function renderQueue(q) {
  remember(q.jobs);
  S.queue = q;
  const approved = q.jobs.filter(j => j.status === 'queued').length;
  const todo = q.jobs.filter(j => j.status !== 'queued'), topN = Math.min(Math.max(0, q.cap_left - approved), todo.length);
  $('#queue-sub').textContent = q.jobs.length
    ? `${q.jobs.length} ready${approved ? `, ${approved} approved` : ''}. ${q.cap_left} left in today's cap of ${q.daily_cap}. Best fit first, newer posts ahead.`
    : `${q.cap_left} left in today's cap of ${q.daily_cap}.`;
  $('#queue-tools').innerHTML = `${topN ? `<button class="btn" type="button" id="approve-top">${ic('check', 's')}${topN < todo.length ? `Approve top ${topN}` : `Approve all ${topN}`}</button>` : ''}
    <button class="btn primary" type="button" id="start-apply" aria-haspopup="dialog" aria-expanded="false"${approved ? '' : ' disabled'}>${ic('play', 's')}${approved ? `Start apply session<span class="n">${approved} approved</span>` : 'Approve jobs to start'}</button>`;
  $('#queue-hint').hidden = !q.jobs.length;
  $('#queue').innerHTML = q.jobs.length ? q.jobs.map(queueRow).join('')
    : `<li class="empty" tabindex="-1">${ic('checkc')}<b>Nothing waiting</b><p>${S.pulse?.setup ? 'Finish setup first (see the note at the top of this page). Then the' : 'The'} daily run fills this with tailored, coverage-checked jobs.${S.pulse?.setup ? '' : ' Run <code>/job-hunt:daily</code> in Claude Code to search now.'}</p></li>`;
}
// rows: one Tab stop per list (roving tabindex), J/K inside it
function roving(list) {
  const rows = $$('.qrow', list); if (!rows.length) return;
  const keep = rows.find(r => r.dataset.id === S.roveId) || rows[0];
  rows.forEach(r => { r.tabIndex = r === keep ? 0 : -1; });
}
document.addEventListener('focusin', e => {
  const r = e.target.closest?.('.qrow'); if (!r) return;
  S.roveId = r.dataset.id;
  $$('.qrow', r.parentElement).forEach(x => { x.tabIndex = x === r ? 0 : -1; });
});
new MutationObserver(ms => ms.forEach(m => { if (m.target.matches?.('.qlist')) roving(m.target); else $$('.qlist', m.target).forEach(roving); }))
  .observe($('#main'), { childList: true, subtree: true });
// the primary action: hand the approved jobs to an apply session in Claude Code
function closePop() { const p = $('.pop'); if (p) { p.remove(); $('#start-apply')?.setAttribute('aria-expanded', 'false'); } }
$('#queue-tools').addEventListener('click', async e => {
  const st = e.target.closest('#start-apply');
  if (st) {
    if ($('.pop')) return closePop();
    await copy('/job-hunt:apply', true);
    const n = (S.queue?.jobs || []).filter(j => j.status === 'queued').length;
    st.setAttribute('aria-expanded', 'true');
    st.insertAdjacentHTML('afterend', `<div class="pop" role="dialog" aria-label="Start the apply session" tabindex="-1">
      <p class="pop-t">${ic('checkc', 's')}Copied <code>/job-hunt:apply</code></p>
      <ol><li>Paste it in Claude Code.</li><li>Say go. Claude applies to the ${n} approved job${n === 1 ? '' : 's'} in your own Chrome, best fit first.</li></ol>
      <p class="quiet">Anything a form needs from you lands in Needs you.</p>
      <button class="btn sm ghost" type="button" data-copy="/job-hunt:apply">${ic('copy', 's')}Copy again</button></div>`);
    $('.pop').focus();
    return;
  }
  if (e.target.closest('#approve-top')) {
    const q = S.queue, approved = q.jobs.filter(j => j.status === 'queued').length;
    const pick = q.jobs.filter(j => j.status !== 'queued').slice(0, Math.max(0, q.cap_left - approved));
    if (!pick.length) return;
    e.target.closest('#approve-top').classList.add('busy');
    const done = [];
    try { for (const j of pick) { await post(`/api/job/${encodeURIComponent(j.id)}/action`, { action: 'approve' }); done.push(j); } }
    catch (ex) { showError(ex); }
    if (done.length) toast(`Approved ${done.length} job${done.length === 1 ? '' : 's'}. They go first in the next apply session.`, { action: 'Undo', onAction: async () => {
      let n = 0;
      for (const j of done) await post(`/api/job/${encodeURIComponent(j.id)}/action`, { action: 'undo' }).then(() => n++).catch(() => {});
      toast(n === done.length ? 'Approvals removed' : `Removed ${n} of ${done.length} approvals; the others changed since`); afterChange();
    } });
    afterChange();
  }
});
document.addEventListener('pointerdown', e => { if ($('.pop') && !e.target.closest('.pop, #start-apply')) closePop(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && $('.pop')) { closePop(); $('#start-apply')?.focus(); } });

// review mode: triage the queue from the keyboard
document.addEventListener('keydown', async e => {
  if (e.metaKey || e.ctrlKey || e.altKey || isBusy() || e.target.closest('input, textarea, select, [contenteditable], dialog')) return;
  const list = S.view === 'today' ? $('#queue') : S.view === 'jobs' && S.jobTab === 'ready' ? $('#jobpanel') : null;
  if (!list) return;
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key, rows = $$('.qrow', list); if (!rows.length) return;
  let row = document.activeElement?.closest?.('.qrow'); if (row && !list.contains(row)) row = null;
  if (k === 'j' || k === 'k') {
    e.preventDefault();
    const i = row ? rows.indexOf(row) : -1, n = rows[k === 'j' ? Math.min(rows.length - 1, i + 1) : Math.max(0, i - 1)];
    n.focus(); n.scrollIntoView({ block: 'nearest', behavior: REDUCED.matches ? 'auto' : 'smooth' }); return;
  }
  if (!row) return;
  const id = row.dataset.id, j = JOBS.get(id), i = rows.indexOf(row);
  const refocus = sel => { const r = sel && $(`.qrow[data-id="${CSS.escape(sel)}"]`); if (r) r.focus({ preventScroll: true }); };
  if (k === 'a' && j?.status !== 'queued' && web(j?.url)) { e.preventDefault(); await act(id, 'approve'); refocus(id); }
  else if (k === 'u' && j?.status === 'queued') { e.preventDefault(); await act(id, 'restore'); refocus(id); }
  else if (k === 's') {
    e.preventDefault(); const next = (rows[i + 1] || rows[i - 1])?.dataset.id;
    if (!REDUCED.matches) { row.classList.add('leaving'); await sleep(300); }
    await act(id, 'skip'); refocus(next);
  }
  else if (k === 'o' && j?.resume_url) { e.preventDefault(); window.open(j.resume_url, '_blank', 'noopener'); }
  else if (k === 'Enter' && e.target === row) { e.preventDefault(); openJob(id); }
});
function renderNeeds(list) {
  S.needsN = list.length;
  $('#needs-sub').textContent = list.length ? `${list.length} application${list.length > 1 ? 's' : ''} stopped for something only you can do` : 'No application is stopped';
  $('#needs').innerHTML = list.slice(0, 6).map(j => `<li class="nrow">
      ${jobTitle(j)}<div class="job-m">${jobMeta(j)}</div>
      ${j.status_reason ? `<p class="reason">${ic('alert', 's')}${esc(j.status_reason)}</p>` : ''}
      <div class="row-act">
        ${web(j.url) ? `<a class="btn sm" href="${esc(web(j.url))}" target="_blank" rel="noopener">${ic('ext', 's')}Open posting</a>` : ''}
        <button class="btn sm" type="button" data-act="done_by_me" data-id="${esc(j.id)}">${ic('usercheck', 's')}I applied myself</button>
        ${pdfBtn(j.resume_url)}
        <button class="btn sm icon ghost" type="button" data-act="skip" data-id="${esc(j.id)}" aria-label="Skip ${esc(j.title)}" title="Skip">${ic('skip', 's')}</button>
      </div></li>`).join('') + (list.length > 6 ? `<li class="nrow"><a href="#jobs/needs">See all ${list.length}</a></li>` : '');
}
function renderNeedsBar() {
  const n = S.needsN || 0, qn = S.questions.length, bar = $('#needs-bar');
  $('#needs-sheet').hidden = !n && !qn;
  bar.innerHTML = `${ic('alert', 's')}<span>${n ? `<b>${n}</b> need${n === 1 ? 's' : ''} you` : 'Nothing is stuck'}${qn ? `, <b>${qn}</b> question${qn === 1 ? '' : 's'}` : ''}</span>${ic('chev', 's')}`;
}
$('#needs-bar').addEventListener('click', () => {
  const s = $('#needs-sheet'), open = !s.classList.contains('open');
  s.classList.toggle('open', open); $('#needs-bar').setAttribute('aria-expanded', open);
});
function renderQcall() {
  renderNeedsBar();
  const qs = S.questions, el = $('#qcall');
  el.hidden = !qs.length;
  const blocking = qs.filter(q => q.source === 'needs_you' || q.blocking > 0).length;
  el.innerHTML = `<span class="n">${qs.length}</span><span>${qs.length === 1 ? 'question' : 'questions'} for you${blocking ? `, ${blocking} needed by a job you have ready` : ''}<br><span class="quiet">Answer once; it is reused on every future form</span></span>${ic('chev')}`;
}
function renderFunnel() {
  const f = S.stats.funnel;
  const rows = [['Found', f.found], ['Passed filters', f.passed_filters], ['Good fit', f.good_fit], ['Tailored', f.tailored], ['Applied', f.applied],
    ['Got a reply', f.responded], ['Interview', f.interview ?? f.interviews]];
  const max = Math.max(1, ...rows.map(r => r[1] || 0));
  $('#funnel').innerHTML = rows.map(([l, v], i) => {
    const prev = i ? rows[i - 1][1] : null, conv = prev ? Math.round(100 * (v || 0) / prev) : null;
    return `${i ? `<div class="fstep" aria-hidden="true" style="padding:0"><span></span><span class="fconv">${conv == null ? '' : `${conv}% of the step above`}</span><span></span></div>` : ''}
      <div class="fstep" role="group" aria-label="${esc(l)}: ${v || 0}"><span class="l">${esc(l)}</span><span class="track"><i style="width:${100 * (v || 0) / max}%;animation-delay:${i * 50}ms"></i></span><span class="v">${v || 0}</span></div>`;
  }).join('');
}

// per-day column chart: one series, one axis, thin columns, hover + keyboard tooltip, table view
let dailyTable = false;
function renderDaily() {
  const box = $('#daily'); if (!box || !S.stats) return;
  const m = Object.fromEntries((S.stats.daily || []).map(r => [r.day, r.n ?? r.applied ?? 0]));
  const days = []; const t = new Date();
  for (let i = 29; i >= 0; i--) { const x = new Date(t); x.setDate(t.getDate() - i); days.push(x.toLocaleDateString('en-CA')); }
  const vals = days.map(d => m[d] || 0), total = vals.reduce((a, b) => a + b, 0);
  $('#daily-sub').textContent = `Last 30 days: ${total} applied, ${(total / 30).toFixed(1)} a day on average`;
  if (!total) { box.innerHTML = `<div class="empty">${ic('insights')}<b>No applications yet</b><p>Each application you approve and send shows here by day.</p></div>`; return; }
  const W = Math.max(280, box.clientWidth || 560), H = 190, L = 26, R = 4, T = 14, B = 24;
  const max = Math.max(...vals), step = max <= 4 ? 1 : max <= 10 ? 2 : max <= 25 ? 5 : 10, top = Math.ceil(max / step) * step;
  const y = v => T + (H - T - B) * (1 - v / top), slot = (W - L - R) / 30, bw = Math.min(24, Math.max(4, slot - 2));
  const ticks = []; for (let v = 0; v <= top; v += step) ticks.push(v);
  const fmt = d => new Date(d + 'T12:00').toLocaleDateString([], { month: 'short', day: 'numeric' });
  let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true">`;
  ticks.forEach(v => { s += `<line class="${v ? 'gl' : 'base'}" x1="${L}" x2="${W - R}" y1="${y(v) + .5}" y2="${y(v) + .5}"/><text class="tk" x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${v}</text>`; });
  vals.forEach((v, i) => {
    const x = L + slot * i + (slot - bw) / 2, h = y(0) - y(v), r = Math.min(4, h / 2, bw / 2);
    const path = v ? `M${x},${y(0)} V${y(v) + r} Q${x},${y(v)} ${x + r},${y(v)} H${x + bw - r} Q${x + bw},${y(v)} ${x + bw},${y(v) + r} V${y(0)} Z` : '';
    s += `<rect class="hit" data-i="${i}" x="${L + slot * i}" y="${T}" width="${slot}" height="${H - T - B}"/>${path ? `<path class="col" data-c="${i}" d="${path}"/>` : ''}`;
  });
  const mi = vals.lastIndexOf(max), mx = L + slot * mi + slot / 2;
  s += `<text class="lbl" x="${mx}" y="${y(max) - 5}" text-anchor="middle">${max}</text>`;
  [0, 10, 20, 29].forEach(i => { s += `<text class="tk" x="${L + slot * i + slot / 2}" y="${H - 6}" text-anchor="${i === 29 ? 'end' : i ? 'middle' : 'start'}">${i === 29 ? 'Today' : fmt(days[i])}</text>`; });
  s += '</svg>';
  box.innerHTML = `<div class="chart" tabindex="0" role="group" aria-label="Applications per day, last 30 days. ${total} in total, most on ${fmt(days[mi])} with ${max}. Use the arrow keys to read each day.">${s}</div>
    <div class="chart-foot"><span>Hover or use the arrow keys for each day</span><button type="button" class="linkish" id="daily-tbl">${dailyTable ? 'Hide table' : 'Show as table'}</button></div>
    ${dailyTable ? `<div class="tbl-wrap"><table class="tbl"><caption class="sr">Applications per day</caption><thead><tr><th>Day</th><th class="r">Applied</th></tr></thead><tbody>${days.map((d, i) => vals[i] ? `<tr><td>${fmt(d)}</td><td class="r">${vals[i]}</td></tr>` : '').join('')}</tbody></table></div>` : ''}`;
  const chart = $('.chart', box), svg = $('svg', chart);
  let cur = -1;
  const show = (i, fromKey) => {
    $$('.col.on', svg).forEach(c => c.classList.remove('on'));
    cur = i; const c = $(`[data-c="${i}"]`, svg); if (c) c.classList.add('on');
    const r = svg.getBoundingClientRect(), sx = r.width / W;
    tipShow(`<b>${vals[i]}</b> applied<br>${fmt(days[i])}${i === 29 ? ' (today)' : ''}`, r.left + (L + slot * i + slot / 2) * sx, r.top + y(vals[i]) * (r.height / H));
    if (fromKey) chart.setAttribute('aria-label', `${fmt(days[i])}: ${vals[i]} applied`);
  };
  svg.addEventListener('pointermove', e => { const h = e.target.closest('.hit'); if (h) show(+h.dataset.i); });
  svg.addEventListener('pointerleave', () => { tipHide(); $$('.col.on', svg).forEach(c => c.classList.remove('on')); });
  chart.addEventListener('keydown', e => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return; e.preventDefault();
    const i = e.key === 'Home' ? 0 : e.key === 'End' ? 29 : Math.max(0, Math.min(29, (cur < 0 ? 29 : cur) + (e.key === 'ArrowRight' ? 1 : -1)));
    show(i, true);
  });
  chart.addEventListener('blur', tipHide);
  $('#daily-tbl').onclick = () => { dailyTable = !dailyTable; renderDaily(); };
}
addEventListener('resize', debounce(() => { if (S.view === 'today') renderDaily(); }, 150));

// ---------- the tape (live activity) ----------
// reasons the dashboard itself writes, said the way a person would
const REASON = { 'restored on dashboard': 'You restored this on the dashboard', 'skipped on dashboard': 'You skipped this on the dashboard' };
const reasonText = r => REASON[r] || r || '';
const isRestore = d => d && d.status_reason === 'restored on dashboard';
// walk events oldest first so each status change knows the status it came from
function withPrev(evs) {
  const last = {};
  evs.slice().sort((a, b) => (a.id || 0) - (b.id || 0)).forEach(e => {
    const d = e.detail || {}, k = e.job_id;
    if (e.kind === 'status' && d.status && k) { e._prev = last[k]; last[k] = d.status; }
    else if (e.kind === 'tailored' && k) last[k] = 'tailored';
  });
  return evs;
}
const TASK_DONE = { tailor: 'Tailored resume', improve: 'Improved resume', role: 'Role version ready', ats: 'Coverage check', render: 'Re-rendered resume',
  followup: 'Follow-up drafted', interview_prep: 'Interview prep pack ready', outreach: 'Outreach drafts ready', profile_align: 'Profile alignment ready' };
const TASK_ING = { tailor: 'Tailoring a resume', improve: 'Improving your resume', role: 'Writing a role version', ats: 'Checking requirement coverage', render: 'Re-rendering a resume',
  followup: 'Drafting a follow-up', interview_prep: 'Building an interview prep pack', outreach: 'Drafting outreach notes', profile_align: 'Comparing your profile' };
function describe(e, inJob) {
  const d = e.detail || {};
  const job = !inJob && e.title ? `<b>${esc(e.title)}</b>${e.company ? ` <span class="s">at ${esc(e.company)}</span>` : ''}` : '';
  const why = r => r ? `: <span class="s">${esc(r)}</span>` : '';
  const atsTxt = (b, a) => `${b != null && b !== '' ? `${esc(b)} → ` : ''}<b>${esc(a)}</b>`;
  switch (e.kind) {
    case 'found': return ['plus', '', `Found${job ? ` ${job}` : ' this job'}${d.platform ? ` <span class="s">on ${esc(PLAT[d.platform] || d.platform)}</span>` : ''}`];
    case 'scored': return ['target', '', `${job ? `Scored ${job}: ` : 'Scored: '}fit <b>${esc(d.fit ?? '–')}</b>`];
    case 'ats': return ['gauge', 'up', `${job ? `Coverage for ${job}: ` : 'Coverage '}${atsTxt(d.before, d.after ?? '–')}`];
    case 'stage': return ['flag', ['interview', 'final', 'offer', 'accepted', 'screening'].includes(d.to) ? 'up' : d.to === 'rejected' ? 'down' : 'act',
      `${job ? `${job}: m` : 'M'}oved to <b>${esc(stageL(d.to))}</b>${d.from && inJob ? ` <span class="s">from ${esc(stageL(d.from))}</span>` : ''}`];
    case 'interview': return ['clock', 'act', `${d.action === 'deleted' ? 'Interview removed' : d.action === 'updated' ? 'Interview updated' : 'Interview logged'}${job ? ` for ${job}` : ''}${d.at ? ` <span class="s">${esc(fmtWhen(d.at))}</span>` : ''}`];
    case 'followup': return ['send', d.status === 'done' ? 'up' : 'act', d.planned ? `Planned ${d.planned} follow-up${d.planned === 1 ? '' : 's'}` : d.status === 'done' ? `Follow-up sent${job ? ` for ${job}` : ''}` : d.status === 'dismissed' ? `Follow-up dismissed${job ? ` for ${job}` : ''}` : d.status === 'drafted' ? `Follow-up drafted${job ? ` for ${job}` : ''}` : `${esc(FU_KIND[d.kind] || 'Follow-up')} due${job ? ` for ${job}` : ''}${d.due_at ? ` <span class="s">${esc(relFuture(d.due_at))}</span>` : ''}`];
    case 'interview_prep': return ['file', d.status === 'ready' ? 'up' : 'act', `Interview prep pack ${d.status === 'ready' ? 'ready' : esc(d.status || 'updated')}${job ? ` for ${job}` : ''}`];
    case 'warm_path': return ['usercheck', 'act', `${d.drafted ? 'Outreach note drafted' : `Saved ${d.added || ''} warm path${d.added === 1 ? '' : 's'}`}${job ? ` for ${job}` : ''}`];
    case 'profile_view': return ['eye', '', `Profile view logged${job ? ` for ${job}` : ''}`];
    case 'receipt': return ['file', d.step === 'finish' ? 'up' : '', d.step === 'finish' ? `Receipt saved${job ? ` for ${job}` : ''}${d.fields ? ` <span class="s">(${d.fields} fields)</span>` : ''}` : `Apply started${job ? ` for ${job}` : ''}`];
    case 'applied': return ['send', 'up', job ? `Applied to ${job}` : 'Applied'];
    case 'tailored': return ['pen', 'act', `Resume tailored${job ? ` for ${job}` : ''}${d.template ? ` <span class="s">(${esc(tplName(d.template))})</span>` : d.pages ? ` <span class="s">(${d.pages} page${d.pages > 1 ? 's' : ''})</span>` : ''}`];
    case 'question': return ['help', 'attn', `${d.source === 'drafted' ? 'Drafted an answer to confirm' : 'New question'}${why(d.question)}`];
    case 'resume': return ['resume', 'act', `New ${esc((KIND[d.kind] || 'resume').toLowerCase())} resume${d.name ? ` <b>${esc(d.name)}</b>` : ''}${d.template ? ` <span class="s">in ${esc(tplName(d.template))}</span>` : ''}`];
    case 'run': return ['play', d.phase === 'end' ? 'up' : 'act', d.phase === 'end' ? `${esc(cap1(d.kind || 'run'))} run finished${d.note ? ` <span class="s">${esc(d.note)}</span>` : ''}` : `${esc(cap1(d.kind || 'run'))} run started`];
    case 'task': {
      const t = S.taskInfo.get(+d.task_id), kind = d.kind || t?.kind, what = t ? `<span class="s">${esc(taskTitle(t))}</span>` : '';
      const st = d.step ? (t && !['running', 'queued'].includes(t.status) ? t.status : 'running') : d.status, a = t?.result?.ats;
      if (st === 'done') return ['bot', 'up', `<b>${TASK_DONE[kind] || 'Studio task finished'}</b> ${what}${a && a.score != null ? ` <span class="s">coverage</span> ${atsTxt(a.before, a.score)}` : ''}`];
      if (st === 'failed') return ['bot', 'down', `<b>${esc(TASK[kind] || 'Studio task')} did not finish</b> ${what}`];
      if (st === 'cancelled') return ['bot', 'down', `<b>${esc(TASK[kind] || 'Studio task')} cancelled</b> ${what}`];
      if (st === 'queued') return ['bot', 'act', `<b>${esc(TASK[kind] || 'Studio task')} waiting to start</b> ${what}`];
      return ['bot', 'act', `<b>${TASK_ING[kind] || 'Working'}</b> ${what}${d.step ? `<span class="sub">${esc(d.step)}</span>` : ''}`];
    }
    case 'status': {
      const s = d.status, lead = job ? `${job}: ` : '';
      if (d.outcome) return ['flag', ['interview', 'offer', 'assessment'].includes(d.outcome) ? 'up' : d.outcome === 'rejected' ? 'down' : 'act', `${job ? lead : 'Outcome: '}<b>${esc(OUTCOME[d.outcome] || d.outcome)}</b>`];
      const prev = d.from || e._prev;   // new events carry the old status; older ones fall back to the history walk
      if (isRestore(d) || (['tailored', 'shortlisted'].includes(s) && ['queued', 'skipped', 'failed'].includes(prev))) {
        const where = s === 'tailored' ? 'in Ready' : 'in the pipeline';
        const how = { queued: 'approval removed', skipped: 'restored from Skipped', failed: 'restored after a failed attempt' }[prev];
        return ['undo', '', `${job ? `${job}: back` : 'Back'} ${where}${how ? ` <span class="s">(${how})</span>` : ''}`];
      }
      if (s === 'tailored') return ['pen', 'act', `Resume tailored${job ? ` for ${job}` : ''}`];
      if (s === 'queued') return ['check', 'act', job ? `Approved ${job} for the next session` : 'Approved for the next session'];
      if (s === 'needs_you') return ['alert', 'attn', `${job ? `${job} needs you` : 'Needs you'}${why(d.status_reason)}`];
      if (s === 'applied') return ['send', 'up', job ? `Applied to ${job}` : 'Applied'];
      if (s === 'filtered_out') return ['ban', '', `Filtered out${job ? ` ${job}` : ''}${why(d.status_reason)}`];
      if (s === 'failed') return ['xc', 'down', `${job ? `${job} failed` : 'Failed'}${why(d.status_reason)}`];
      if (s === 'skipped') return ['skip', '', d.status_reason === 'skipped on dashboard' ? `You skipped${job ? ` ${job}` : ' this job'}` : `Skipped${job ? ` ${job}` : ''}${why(d.status_reason)}`];
      return ['chev', '', `${job ? lead : 'Status: '}${esc(STATUS[s] || s || 'updated')}${d.status_reason ? ` <span class="s">(${esc(reasonText(d.status_reason))})</span>` : ''}`];
    }
    default: return ['info', '', `${esc(cap1(e.kind || 'update'))}${job ? ` ${job}` : ''}`];
  }
}
// a stage move also writes the outcome as a status event in the same second: show one line ("Moved to Interview")
function collapseStage(evs) {
  const moved = new Set(evs.filter(e => e.kind === 'stage').map(e => `${e.job_id}|${String(e.ts).slice(0, 19)}`));
  return evs.filter(e => !(e.kind === 'status' && e.detail && e.detail.outcome && !e.detail.status && moved.has(`${e.job_id}|${String(e.ts).slice(0, 19)}`)));
}
const isStep = e => e.kind === 'task' && e.detail && e.detail.step;
const taskOf = e => e.kind === 'task' && e.detail ? String(e.detail.task_id) : null;
function compactTape(evs) {   // newest first: one line per studio task (its latest state)
  const seen = new Set();
  return collapseStage(evs).filter(e => {
    const t = taskOf(e); if (!t) return true;
    if (isStep(e) && e.detail.step === 'Done') return false;
    if (seen.has(t)) return false;
    seen.add(t); return true;
  });
}
async function learnTasks(evs) {
  if (!evs.some(e => e.kind === 'task')) return;
  try { (await api('/api/tasks')).forEach(t => S.taskInfo.set(t.id, t)); } catch (ex) { /* the line falls back to generic wording */ }
}
const catOf = e => ['task', 'resume'].includes(e.kind) ? 'studio' : 'jobs';
function tapeItem(e, fresh) {
  const [icon, tone, text] = describe(e), t = taskOf(e);
  return `<li class="${fresh ? 'fresh' : ''}" data-ev="${e.id}" data-cat="${catOf(e)}"${t ? ` data-task="${esc(t)}"` : ''}>${when(e.ts, false)}<span class="k ${tone}" aria-hidden="true">${ic(icon)}</span><span class="t">${text}</span></li>`;
}
async function loadTape() {
  const evs = withPrev(await api('/api/events?limit=40'));
  await learnTasks(evs);
  S.tapeStatus = {}; evs.slice().reverse().forEach(e => { if (e.kind === 'status' && e.detail?.status && e.job_id) S.tapeStatus[e.job_id] = e.detail.status; });
  S.lastEvent = evs.length ? evs[0].id : 0;
  $('#tape').innerHTML = evs.length ? compactTape(evs).map(e => tapeItem(e)).join('') : `<li class="tape-empty">Quiet so far. Runs, resumes and applications appear here live.</li>`;
}
async function pullEvents() {
  if (!S.lastEvent && !$('#tape').children.length) return loadTape();
  const evs = await api(`/api/events?since=${S.lastEvent}&limit=50`);
  if (!evs.length) return [];
  S.tapeStatus = S.tapeStatus || {};
  evs.slice().reverse().forEach(e => { if (e.kind === 'status' && e.detail?.status && e.job_id) { e._prev = S.tapeStatus[e.job_id]; S.tapeStatus[e.job_id] = e.detail.status; } });
  S.lastEvent = evs[0].id;
  await learnTasks(evs);
  const tape = $('#tape'), fresh = !REDUCED.matches;
  $('.tape-empty', tape)?.remove();
  const add = compactTape(evs);
  add.slice().reverse().forEach(e => {
    const t = taskOf(e), old = t && $(`[data-task="${CSS.escape(t)}"]`, tape);
    if (old) old.outerHTML = tapeItem(e, fresh);    // a studio task keeps one line, updated where it is
    else tape.insertAdjacentHTML('afterbegin', tapeItem(e, fresh));
  });
  while (tape.children.length > 80) tape.lastElementChild.remove();
  const say = add.filter(e => !isStep(e)).slice(0, 3).map(e => { const d = document.createElement('div'); d.innerHTML = describe(e)[2]; return d.textContent; });
  if (say.length) $('#tape-say').textContent = say.join('. ');
  return evs;
}
$('#tape-f').addEventListener('click', e => {
  const b = e.target.closest('[data-tf]'); if (!b) return;
  $$('[data-tf]', $('#tape-f')).forEach(x => x.setAttribute('aria-pressed', x === b));
  $('#tape').dataset.f = b.dataset.tf;
});

// ---------- Jobs ----------
const JOB_TABS = [
  { k: 'ready', l: 'Ready', s: 'tailored,queued' }, { k: 'needs', l: 'Needs you', s: 'needs_you', attn: true }, { k: 'questions', l: 'Questions', attn: true },
  { k: 'applied', l: 'Applied', s: 'applied' }, { k: 'followups', l: 'Follow-ups', attn: true }, { k: 'shortlist', l: 'Shortlist', s: 'shortlisted,maybe,applying,scored,new' },
  { k: 'closed', l: 'Closed', s: 'closed' },
];
function jobCounts() {
  const sc = S.stats?.status_counts || {};
  return { ready: (sc.tailored || 0) + (sc.queued || 0), needs: sc.needs_you || 0, questions: S.questions.length, applied: sc.applied || 0,
    followups: S.fu ? S.fu.items.filter(f => f.is_due && !['done', 'dismissed'].includes(f.status)).length : '',
    shortlist: (sc.shortlisted || 0) + (sc.maybe || 0) + (sc.applying || 0) + (sc.scored || 0) + (sc.new || 0),
    closed: ['skipped', 'failed', 'closed', 'low_fit', 'filtered_out', 'duplicate'].reduce((a, k) => a + (sc[k] || 0), 0) };
}
function renderJobTabs() {
  const c = jobCounts();
  if (!JOB_TABS.some(t => t.k === S.jobTab)) S.jobTab = 'ready';
  $('#jobtabs').innerHTML = JOB_TABS.map(t => `<button class="tab" role="tab" id="jt-${t.k}" aria-controls="jobpanel" aria-selected="${t.k === S.jobTab}" tabindex="${t.k === S.jobTab ? 0 : -1}" data-jt="${t.k}">
    ${esc(t.l)}<span class="n${t.attn && c[t.k] ? ' attn' : ''}">${c[t.k] ?? ''}</span></button>`).join('');
  $('#jobpanel').setAttribute('aria-labelledby', 'jt-' + S.jobTab);
  revealTabs();
}
$('#jobtabs').addEventListener('click', e => { const b = e.target.closest('[data-jt]'); if (b) location.hash = 'jobs/' + b.dataset.jt; });
$('#jobq').addEventListener('input', debounce(e => { S.jobQ = e.target.value.trim(); loadJobs(); }, 250));
const JOB_PAGE = 100;
let jobsCall = 0;
$('#jobpanel').addEventListener('click', e => { if (e.target.closest('#jobs-more')) { S.jobMax += JOB_PAGE; e.target.closest('#jobs-more').classList.add('busy'); loadJobs(); } });
const moreRow = (shown, total, what) => `<div class="list-more"><span class="quiet">Showing ${shown}${total ? ` of ${total}` : ''} ${what}</span><button class="btn sm" type="button" id="jobs-more">${ic('chev', 's')}Show ${JOB_PAGE} more</button></div>`;
async function loadJobs() {
  const p = $('#jobpanel'), me = ++jobsCall, stale = () => me !== jobsCall;   // a slow answer for the last tab or search must not overwrite this one
  const listKey = S.jobTab + '|' + S.jobQ;
  if (S.jobKey !== listKey) { S.jobKey = listKey; S.jobMax = JOB_PAGE; }
  try {
    const qa = S.jobTab === 'questions';
    const [qs] = await Promise.all([api('/api/questions'), loadStats(), loadFollowups().catch(() => null), loadHealth(),
      qa ? loadAnswerLabels() : null, qa && S.qTab === 'answers' ? loadBank() : null]);
    if (stale()) return;
    S.questions = qs; renderJobTabs(); badges();
    const t0 = JOB_TABS.find(x => x.k === S.jobTab);
    $('#jobq').closest('.search').hidden = qa || S.jobTab === 'followups';
    $('#job-export').innerHTML = qa ? '' : S.jobTab === 'followups' ? exportBtn('followups', { all: S.fuAll ? 1 : '' }) : S.jobTab === 'applied' ? exportBtn('applied', { q: S.jobQ }) : exportBtn('jobs', { status: t0.s, q: S.jobQ });
    if (qa) { renderQuestionsArea(); if (S.qFocus) { const c = $(`[data-q="${S.qFocus}"] input, [data-q="${S.qFocus}"] textarea, [data-q="${S.qFocus}"] button`); S.qFocus = null; c?.focus(); c?.scrollIntoView({ block: 'center' }); } return; }
    if (S.jobTab === 'followups') return renderFollowupsTab();
    p.classList.add('loading-dim');
    const q = S.jobQ ? '&q=' + encodeURIComponent(S.jobQ) : '';
    if (S.jobTab === 'ready') {
      const d = await api('/api/queue'); if (stale()) return;
      const ql = S.jobQ.toLowerCase(), list = d.jobs.filter(j => !ql || `${j.title} ${j.company} ${j.location}`.toLowerCase().includes(ql));
      remember(list);
      const own = remember((d.no_link || []).filter(j => !ql || `${j.title} ${j.company} ${j.location}`.toLowerCase().includes(ql)));
      p.innerHTML = `<section class="sheet"><header class="sheet-h"><div><h2>Ready to apply</h2><p class="sub">${list.length} tailored and coverage-checked, best fit first, newer posts ahead. ${d.cap_left} left in today's cap.</p></div></header>
        <ol class="qlist" aria-label="Ready jobs. J and K move between rows; A approves, S skips.">${list.slice(0, S.jobMax).map(queueRow).join('') || `<li class="empty">${ic('search')}<b>No ready jobs${S.jobQ ? ' match' : ''}</b><p>${S.jobQ ? 'Try another search.' : 'The daily run fills this list.'}</p></li>`}</ol>${list.length > S.jobMax ? moreRow(S.jobMax, list.length, 'jobs') : ''}</section>
        ${own.length ? `<section class="sheet"><header class="sheet-h"><div><h2>Apply to these yourself</h2><p class="sub">No web link was saved with ${own.length === 1 ? 'this job' : 'these jobs'}, so the apply session cannot open ${own.length === 1 ? 'it' : 'them'}. Send the resume yourself, then mark it.</p></div></header><ol class="qlist" aria-label="Jobs without a link">${own.map(queueRow).join('')}</ol></section>` : ''}`;
    } else {
      const t = JOB_TABS.find(x => x.k === S.jobTab);
      const all = await api(`/api/jobs?status=${t.s}${q}&limit=${S.jobMax + 1}`), list = remember(all.slice(0, S.jobMax));
      if (S.jobTab === 'applied') { try { const b = S.pipe = await api('/api/pipeline'); b.columns.forEach(c => c.jobs.forEach(x => { const j = JOBS.get(x.id); if (j) Object.assign(j, { stage: x.stage, next_step: x.next_step, next_step_at: x.next_step_at }); })); } catch (ex) { /* stage column falls back to Applied */ } }
      if (stale()) return;
      p.innerHTML = `<section class="sheet">${list.length ? jobTable(S.jobTab, list) : emptyJobs(S.jobTab)}${all.length > list.length ? moreRow(list.length, S.jobQ ? 0 : jobCounts()[S.jobTab], 'jobs') : ''}</section>`;
    }
  } catch (ex) { if (!stale()) { showError(ex); if (!p.children.length || S.jobShown !== listKey) { renderJobTabs(); p.innerHTML = `<section class="sheet">${cantLoad(ex)}</section>`; } } }
  finally { if (!stale()) S.jobShown = listKey; if (!stale()) p.classList.remove('loading-dim'); }
}
function emptyJobs(tab) {
  const m = { needs: ['checkc', 'Nothing needs you', 'When an application stops for a login, a cover letter or a question, it waits here.'],
    applied: ['send', 'No applications yet', 'Approve jobs on Today, then run /job-hunt:apply in Claude Code.'],
    shortlist: ['target', 'Shortlist is empty', 'Shortlisted jobs wait here until their resume is tailored.'],
    closed: ['ban', 'Nothing closed', 'Skipped, filtered and failed jobs land here, with the reason.'] }[tab];
  return `<div class="empty">${ic(m[0])}<b>${S.jobQ ? 'No matches' : m[1]}</b><p>${S.jobQ ? 'Try another search.' : esc(m[2])}</p></div>`;
}
function jobCell(j) {
  return `<td>${jobTitle(j)}<div class="job-m">${jobMeta(j)}</div>${['tailored', 'queued', 'needs_you', 'shortlisted', 'maybe', 'new', 'scored'].includes(j.status) ? qualityChips(j) : ''}</td>`;
}
function jobTable(tab, list) {
  const head = { needs: ['Job', 'Platform', 'Fit', 'Why it stopped', ''], applied: ['Job', 'Platform', 'Applied', 'Coverage', 'Outcome', 'Pipeline stage', ''],
    shortlist: ['Job', 'Platform', 'Fit', 'Status', 'Found', ''], closed: ['Job', 'Status', 'Reason', 'Found', ''] }[tab];
  const plat = j => `<td data-l="Platform">${esc(PLAT[j.platform] || j.platform)}</td>`;
  const rows = list.map(j => {
    if (tab === 'needs') return `<tr>${jobCell(j)}${plat(j)}<td class="r" data-l="Fit">${n0(j.fit_score)}</td>
      <td data-l="Why it stopped"><span class="st attn">${esc(j.status_reason || 'Needs a decision')}</span></td>
      <td class="r nowrap">${web(j.url) ? `<a class="btn sm icon" href="${esc(web(j.url))}" target="_blank" rel="noopener" aria-label="Open posting" title="Open posting">${ic('ext', 's')}</a> ` : ''}${pdfBtn(j.resume_url)}
        <button class="btn sm" type="button" data-act="done_by_me" data-id="${esc(j.id)}" aria-label="I applied myself to ${esc(j.title)}">${ic('usercheck', 's')}I applied myself</button>
        <button class="btn sm icon ghost" type="button" data-act="skip" data-id="${esc(j.id)}" aria-label="Skip ${esc(j.title)}" title="Skip">${ic('skip', 's')}</button></td></tr>`;
    if (tab === 'applied') return `<tr>${jobCell(j)}${plat(j)}<td data-l="Applied" class="nowrap">${when(j.applied_at)}</td>
      <td data-l="Coverage" class="r">${n0(j.ats_after)}</td>
      <td data-l="Outcome"><label class="sr" for="oc-${esc(j.id)}">Outcome for ${esc(j.title)}</label><span class="oc ${outTone(j.outcome || 'no_response')}"><select class="select sm" id="oc-${esc(j.id)}" data-outcome="${esc(j.id)}">${Object.entries(OUTCOME).map(([k, v]) => `<option value="${k}" ${k === (j.outcome || 'no_response') ? 'selected' : ''}>${v}</option>`).join('')}</select></span></td>
      <td data-l="Pipeline stage"><label class="sr" for="sg-${esc(j.id)}">Pipeline stage for ${esc(j.title)}</label><span class="oc ${STAGE_TONE[j.stage || 'applied'] || ''}"><select class="select sm" id="sg-${esc(j.id)}" data-stagesel="${esc(j.id)}">${[...STAGES, ...CLOSED_ST].map(s => `<option value="${s}"${s === (j.stage || 'applied') ? ' selected' : ''}>${CLOSED_ST.includes(s) ? 'Closed: ' : ''}${esc(stageL(s))}</option>`).join('')}</select></span>
        ${j.next_step_at ? `<div class="job-m">${ic('clock', 's')} ${esc(fmtWhen(j.next_step_at))}</div>` : ''}</td>
      <td class="r nowrap"><a class="btn sm icon ghost" href="#pipeline" data-pipefocus="${esc(j.id)}" aria-label="Show ${esc(j.title)} on the pipeline board" title="Show on the pipeline board">${ic('pipeline', 's')}</a> ${pdfBtn(j.resume_url)}${j.screenshot ? ` <a class="btn sm icon" href="${esc(fileUrl(j.screenshot))}" target="_blank" rel="noopener" aria-label="Proof of submission" title="Proof of submission">${ic('eye', 's')}</a>` : ''}</td></tr>`;
    if (tab === 'shortlist') return `<tr>${jobCell(j)}${plat(j)}<td class="r" data-l="Fit">${n0(j.fit_score)}</td>
      <td data-l="Status"><span class="st ${stTone(j.status)}">${esc(STATUS[j.status] || j.status)}</span></td><td data-l="Found" class="nowrap">${when(j.found_at)}</td>
      <td class="r"><button class="btn sm icon ghost" type="button" data-act="skip" data-id="${esc(j.id)}" aria-label="Skip" title="Skip">${ic('skip', 's')}</button></td></tr>`;
    return `<tr>${jobCell(j)}<td data-l="Status"><span class="st ${stTone(j.status)}">${esc(STATUS[j.status] || j.status)}</span></td>
      <td data-l="Reason" class="muted">${esc(reasonText(j.status_reason))}</td><td data-l="Found" class="nowrap">${when(j.found_at)}</td>
      <td class="r">${['skipped', 'failed'].includes(j.status) ? `<button class="btn sm" type="button" data-act="restore" data-id="${esc(j.id)}">${ic('undo', 's')}Restore</button>` : ''}</td></tr>`;
  }).join('');
  return `<div class="tbl-wrap"><table class="tbl rows"><thead><tr>${head.map(h => `<th${['Fit', 'Coverage'].includes(h) ? ' class="r"' : ''}>${h ? esc(h) : '<span class="sr">Actions</span>'}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>`;
}

// questions: answer once, saved to the form-answer bank
function srcLabel(q) {
  const ev = q.evidence || '', m = ev.match(/^(\w+):\s*/), src = m ? m[1].toLowerCase() : '';
  const from = { resume: 'your resume', website: 'your website', linkedin: 'your LinkedIn', memory: 'Claude memory', facts: 'your facts file', portfolio: 'your portfolio' }[src];
  return { from, text: m ? ev.slice(m[0].length) : ev };
}
const KEY_SECTION = { work_authorization: 'Work authorization', availability: 'Availability', experience: 'Experience', profile: 'Profile',
  salary: 'Salary', compensation: 'Pay', education: 'Education', relocation: 'Relocation', contact: 'Contact details', eeo: 'Voluntary disclosures' };
const KEY_LEAF = { years_product: 'years in product management', notice_period: 'notice period', languages: 'languages' };
function keyLabel(k) {
  if (!k) return '';
  const [sec, ...rest] = String(k).split('.'), leaf = rest.join(' ').replace(/_/g, ' ');
  const head = KEY_SECTION[sec] || cap1(sec.replace(/_/g, ' '));
  if (!rest.length) return head;
  if (sec === 'work_authorization') return `${head} in ${cap1(leaf)}`;
  return `${head}, ${KEY_LEAF[rest.join('.')] || leaf}`;
}
function qCard(q) {
  const blocking = q.source === 'needs_you' || q.blocking > 0;
  const { from, text } = srcLabel(q);
  const jobs = q.jobs || [];
  const byYou = /^you:/i.test(q.evidence || '');
  const source = byYou ? 'You added this question' : q.answer_key && /^facts_gap\./.test(q.answer_key) ? 'From the career audit: describe where you used it, or answer No'
    : q.source === 'drafted' ? (from ? `Suggested from ${from}` : q.suggestion ? 'Drafted by Claude for you to confirm' : 'Waiting for your answer')
    : `Needed to finish ${q.jobs_waiting || jobs.length || 1} application${(q.jobs_waiting || jobs.length) > 1 ? 's' : ''}`;
  const val = S.drafts[q.id] ?? q.suggestion ?? q.answer ?? '';
  const long = q.field_type === 'textarea' || val.length > 90;
  let ctl;
  if (q.options && q.options.length) {
    ctl = `<div class="opt-row" role="group" aria-label="Answer">${q.options.map(o => `<button class="btn${val === o ? ' is-on' : ''}" type="button" data-opt="${esc(o)}">${esc(o)}</button>`).join('')}</div>`;
  } else if (long) {
    ctl = `<label class="sr" for="qa-${q.id}">Your answer</label><textarea class="textarea" id="qa-${q.id}" name="a" rows="3" style="min-height:96px">${esc(val)}</textarea>`;
  } else {
    ctl = `<label class="sr" for="qa-${q.id}">Your answer</label><input class="input" id="qa-${q.id}" name="a" type="text" value="${esc(val)}" autocomplete="off" placeholder="Type your answer">`;
  }
  const isOpt = q.options && q.options.length;
  return `<article class="qcard${blocking ? ' blocking' : ''}" data-q="${q.id}" aria-labelledby="qt-${q.id}">
    <div>${blocking ? `<span class="chip attn blk">${ic('alert', 's')}Holding up ${q.jobs_waiting || jobs.length || 1} application${(q.jobs_waiting || jobs.length) > 1 ? 's' : ''}</span>` : ''}<p class="q" id="qt-${q.id}">${esc(q.question)}</p><p class="src">${esc(source)}</p>${q.answer_key && !/^facts_gap\./.test(q.answer_key) ? `<p class="src">Saves to: ${esc(bankLabel(q.answer_key))}</p>` : ''}
      ${text && !byYou ? `<p class="ev">${ic('info', 's')}<span>${esc(text)}</span></p>` : ''}
      ${jobs.length ? `<div class="jobs">${jobs.slice(0, 4).map(j => `<span>${ic('jobs', 's')} ${esc(j.title)}${j.company ? ` at ${esc(j.company)}` : ''}</span>`).join('')}${jobs.length > 4 ? `<span>and ${jobs.length - 4} more</span>` : ''}</div>` : ''}</div>
    <form data-qf="${q.id}">${ctl}
      ${isOpt ? '<span class="quiet">Pick one to save it</span>' : `<div class="acts">
        <button class="btn primary" type="submit">${ic('check', 's')}${q.source === 'drafted' && val ? 'Confirm' : 'Save answer'}</button>
        <span class="quiet key-hint">${long ? 'Ctrl or Cmd + Enter saves' : 'Enter saves'}</span></div>`}
    </form></article>`;
}
function renderQuestions() {
  const qs = S.questions, p = $('#qa-body') || $('#jobpanel');
  if (!qs.length) { p.innerHTML = `<section class="sheet"><div class="empty">${ic('checkc')}<b>No questions waiting</b><p>When a form asks something your answer bank does not know, it shows up here. Each answer is saved and reused on future forms, even when the question is worded differently.</p></div></section>`; return; }
  const blocking = qs.filter(q => q.source === 'needs_you' || q.blocking > 0), sugg = qs.filter(q => !blocking.includes(q));
  p.innerHTML = (blocking.length ? `<section class="qgroup" aria-labelledby="qg-b"><h3 id="qg-b"><span class="h-ic" style="background:var(--attn-wash);color:var(--attn-ink)">${ic('alert', 's')}</span>Blocking jobs</h3>
      <p>Applications are waiting on these. Answering one puts its jobs back in Ready.</p>${blocking.map(qCard).join('')}</section>` : '') +
    (sugg.length ? `<section class="qgroup sugg" aria-labelledby="qg-s"><div class="qg-h"><h3 id="qg-s"><span class="h-ic">${ic('sparkles', 's')}</span>${sugg.some(q => q.suggestion) ? 'Suggested answers to confirm' : 'Other questions'}</h3>
      ${sugg.length > 1 ? `<button class="btn sm" type="button" id="confirm-all">${ic('check', 's')}Confirm all ${sugg.length} suggestions</button>` : ''}</div>
      <p>${sugg.some(q => q.suggestion) ? 'Claude drafted these from your sources. Confirm or edit; confirmed answers' : 'Not holding up an application. Answers'} fill future forms automatically.</p>${sugg.map(qCard).join('')}</section>` : '');
  $('#confirm-all')?.addEventListener('click', confirmAll);
}
async function saveAnswer(id, answer, card) {
  if (!String(answer).trim()) { toast('Type an answer first', { bad: true }); return; }
  const btns = $$('button', card); btns.forEach(b => b.disabled = true);
  try {
    const r = await post(`/api/question/${id}`, { answer });
    delete S.drafts[id];
    const n = (r.unblocked_jobs || []).length;
    toast(`Saved to your answers.${n ? ` ${n} job${n > 1 ? 's' : ''} back in Ready.` : ''}${r.answered_questions > 1 ? ` Answered ${r.answered_questions} similar questions.` : ''}`);
    const cards = $$('.qcard'), next = cards[cards.indexOf(card) + 1];
    card.classList.add('done');
    setTimeout(async () => {
      const nid = next?.dataset.q;
      await afterChange();
      const f = nid && $(`[data-q="${nid}"] input, [data-q="${nid}"] textarea, [data-q="${nid}"] button`);
      if (f) f.focus();
    }, REDUCED.matches ? 0 : 280);
  } catch (ex) { btns.forEach(b => b.disabled = false); showError(ex); }
}
document.addEventListener('submit', e => {
  const f = e.target.closest('[data-qf]'); if (!f) return;
  e.preventDefault(); saveAnswer(f.dataset.qf, f.elements.a.value, f.closest('.qcard'));
});
document.addEventListener('click', e => {
  const o = e.target.closest('[data-opt]'); if (!o) return;
  const card = o.closest('.qcard'); saveAnswer(card.dataset.q, o.dataset.opt, card);
});
document.addEventListener('keydown', e => {
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && e.target.matches('.qcard textarea')) { e.preventDefault(); e.target.form.requestSubmit(); }
});
document.addEventListener('input', e => { if (e.target.matches('.qcard [name=a]')) S.drafts[e.target.closest('.qcard').dataset.q] = e.target.value; });
// confirm every suggestion at once; nothing is saved until the Undo window closes
async function confirmAll() {
  const items = $$('.qgroup.sugg .qcard').map(c => ({ id: c.dataset.q, card: c,
    v: String($('[name=a]', c)?.value ?? $('.btn.is-on', c)?.dataset.opt ?? '').trim() })).filter(x => x.v);
  if (!items.length) return toast('Nothing to confirm yet', { bad: true });
  const btn = $('#confirm-all'); btn.disabled = true;
  items.forEach(x => x.card.classList.add('confirming'));
  let undone = false;
  toast(`Confirming ${items.length} suggestions`, { action: 'Undo', ms: 5000, onAction: () => {
    undone = true; items.forEach(x => x.card.classList.remove('confirming')); btn.disabled = false; toast('Kept them for review');
  } });
  await sleep(5000); if (undone) return;
  let ok = 0;
  for (const x of items) { try { await post(`/api/question/${x.id}`, { answer: x.v }); delete S.drafts[x.id]; ok++; } catch (ex) { showError(ex); break; } }
  toast(`Saved ${ok} answer${ok === 1 ? '' : 's'}. They fill future forms automatically.`);
  afterChange();
}

// ---------- Insights ----------
async function loadInsights() {
  const tab = insightsTabs();
  if (tab === 'audit') return loadAudit();
  if (tab === 'learning') return loadLearning();
  try { await loadStats(); } catch (ex) { if (!S.stats) ['#by-platform', '#by-family', '#by-mode', '#filtered', '#runs'].forEach(k => { $(k).innerHTML = cantLoad(ex); }); return showError(ex); }
  const s = S.stats;
  breakdown('#by-platform', s.by_platform, k => PLAT[k] || k, 'Platform');
  breakdown('#by-family', s.by_family, k => FAM[k] || k || 'Not classified', 'Role family');
  breakdown('#by-mode', s.by_mode, k => MODE[k] || k || 'Not stated', 'Mode');
  const fr = s.filtered_reasons || [];
  if (!fr.length) $('#filtered').innerHTML = `<div class="empty">${ic('ban')}<b>Nothing filtered yet</b><p>Jobs your rules reject show here with the reason.</p></div>`;
  else {
    const max = Math.max(...fr.map(r => r.n));
    $('#filtered').innerHTML = `<div class="hbars" role="list">${fr.map((r, i) => `<span class="l" role="listitem" title="${esc(r.reason)}">${esc(cap1((r.reason || '').replace(/\s*\(.*$/, '')))}</span>
      <span class="b"><i style="width:${Math.max(2, 100 * r.n / max)}%;animation-delay:${i * 40}ms"></i><span>${r.n}</span></span>`).join('')}</div>
      <p class="quiet" style="margin-top:12px">Example: ${esc(fr[0].reason)}</p>`;
  }
  const runs = s.runs || [];
  $('#runs').innerHTML = runs.length ? `<div class="tbl-wrap"><table class="tbl rows"><thead><tr><th>Run</th><th>Started</th><th>Took</th><th>Result</th></tr></thead><tbody>${runs.map(r => {
    const a = parseTs(r.started), b = parseTs(r.finished);
    return `<tr><td><span class="st ${r.finished ? 'good' : 'act'}">${esc(cap1(r.kind))} #${r.id}</span></td><td data-l="Started" class="nowrap">${when(r.started)}</td>
      <td data-l="Took" class="nowrap num">${b && a ? Math.max(1, Math.round((b - a) / 60000)) + ' min' : '<span class="st act">Running</span>'}</td><td data-l="Result" class="muted">${esc(r.note || '')}</td></tr>`;
  }).join('')}</tbody></table></div>` : `<div class="empty">${ic('play')}<b>No runs yet</b><p>The daily run and apply sessions log here.</p></div>`;
}
function breakdown(sel, rows, label, head) {
  const el = $(sel);
  if (!rows || !rows.length) { el.innerHTML = `<div class="empty">${ic('insights')}<b>No applications yet</b><p>Shows once you have applied.</p></div>`; return; }
  const max = Math.max(...rows.map(r => r.applied));
  const few = rows.some(r => r.applied < 3);
  const rate = (n, of) => of < 3 ? '<span class="quiet" title="Fewer than 3 applications: a rate would mislead"><span aria-hidden="true">–</span><span class="sr">too few to tell</span></span>' : Math.round(100 * (n || 0) / of) + '%';
  el.innerHTML = `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>${head}</th><th>Applied</th><th class="r">Replies</th><th class="r">Reply rate</th><th class="r">Interviews</th><th class="r">Interview rate</th></tr></thead><tbody>${rows.map(r => `
    <tr><td>${esc(label(r.k))}</td><td><span class="ibar"><i style="width:${Math.max(3, 64 * r.applied / max)}px"></i><span>${r.applied}</span></span></td>
    <td class="r">${r.responses || 0}</td><td class="r">${rate(r.responses, r.applied)}</td><td class="r">${r.interviews || 0}</td><td class="r">${rate(r.interviews, r.applied)}</td></tr>`).join('')}</tbody></table></div>
    ${few ? '<p class="quiet tbl-note">– means fewer than 3 applications: too few for a rate.</p>' : ''}`;
}

// ---------- Studio ----------
const tplName = k => S.templates.find(t => t.key === k)?.name || cap1(k || '');
async function loadStudio() {
  const tab = ['generate', 'ats', 'tailor', 'library'].includes(S.studioTab) ? S.studioTab : 'generate';
  if (tab !== S.studioTab || tab !== S.lastStudioTab) S.pinned = false;
  S.studioTab = tab; S.lastStudioTab = tab;
  $$('#studiotabs [role=tab]').forEach(b => { const on = b.dataset.st === tab; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
  ['generate', 'ats', 'tailor', 'library'].forEach(k => { $('#sp-' + k).hidden = k !== tab; });
  $('#studio').classList.toggle('full', tab === 'library');
  $('#studio-side').hidden = tab === 'library';
  const jobs = [];
  if (!S.templates.length) jobs.push(api('/api/templates').then(t => { S.templates = t; }));
  if (!S.sources) jobs.push(api('/api/profile-sources').then(s => { S.sources = s; }));
  jobs.push(api('/api/resumes').then(r => { S.resumes = r; }), loadTasks(), loadClaude());
  await Promise.all(jobs.map(p => p.catch(showError)));
  renderTemplates(); renderSources(); renderResumeSelect();
  $('#lib-n').textContent = S.resumes.length || '';
  if (tab === 'library') renderLibrary();
  revealTabs();
}
$('#studiotabs').addEventListener('click', e => { const b = e.target.closest('[data-st]'); if (b) location.hash = 'studio/' + b.dataset.st; });

async function loadClaude(force) {
  if (!force && S.claude && Date.now() - S.claude.at < 60000) return renderClaude();
  try { S.claude = { ...(await api('/api/claude-status')), at: Date.now() }; } catch (ex) { S.claude = null; }
  renderClaude();
}
function renderClaude() {
  const c = S.claude, el = $('#claude-banner');
  if (!c || c.ok) { el.innerHTML = ''; return; }
  const cmd = 'claude auth login --claudeai';
  el.innerHTML = `<div class="banner" role="status">${ic('info')}
    <b>Sign Claude Code in to your Claude subscription to generate resumes</b>
    <p>Resume Studio runs Claude Code in the background on this computer, using your own Claude plan. ${c.detail ? `Status: ${esc(c.detail.replace(/:?\s*run `?claude auth login[^`]*`?.*$/i, '').replace(/`/g, ''))}.` : ''} Run this once in a terminal, then come back. Re-rendering in another template and the Library work without it.</p>
    <div><span class="cmd"><code>${cmd}</code><button class="btn sm ghost" type="button" data-copy="${cmd}">${ic('copy', 's')}Copy</button></span>
      <button class="btn sm ghost" type="button" id="claude-recheck">${ic('refresh', 's')}Check again</button></div></div>`;
  $('#claude-recheck').onclick = async () => { await loadClaude(true); if (S.claude?.ok) toast('Claude Code is signed in'); };
}

function renderTemplates() {
  $$('.tpls').forEach(box => {
    const form = box.dataset.tpl;
    if (!S.tpl[form] || !S.templates.some(t => t.key === S.tpl[form])) S.tpl[form] = S.templates[0]?.key || 'classic';
    box.innerHTML = S.templates.map(t => `<div class="tpl-w"><button type="button" class="tpl" role="radio" aria-checked="${t.key === S.tpl[form]}" tabindex="${t.key === S.tpl[form] ? 0 : -1}" data-k="${esc(t.key)}" title="${esc(t.description || '')}">
      <span class="pg">${t.preview ? `<img src="${esc(t.preview)}" alt="" loading="lazy">` : phPage()}<span class="ok">${ic('check')}</span></span>
      <span class="nm">${esc(t.name)}${t.ats && t.ats !== 'safe' ? '<span class="tag-ats warn" title="May not read cleanly in every ATS">Check ATS</span>' : ''}</span>
      <span class="ds">${esc(TPL_USE[t.key] || t.description || '')}</span></button>
      ${t.preview ? `<button type="button" class="tpl-zoom" tabindex="-1" data-zoom="${esc(t.key)}" aria-label="Enlarge the ${esc(t.name)} preview" title="Enlarge (V)">${ic('expand', 's')}</button>` : ''}</div>`).join('');
    $$('.tpl', box).forEach(b => { b.setAttribute('aria-keyshortcuts', 'V'); b.setAttribute('aria-description', 'Press V or Space to see a large preview'); });
  });
}
const TPL_USE = { classic: 'Traditional and safe for any employer', modern: 'Teal accent; good for tech and product roles',
  executive: 'Formal serif; for senior and leadership roles', minimal: 'Quiet monochrome; lets the content lead',
  compact: 'Dense layout; fits a long history on fewer pages', elegant: 'Centered serif; for finance, consulting and client roles',
  technical: 'Cobalt accent; for engineering and data roles', bold: 'Strong colour header; for startups and creative teams' };
document.addEventListener('click', e => {
  const z = e.target.closest('[data-zoom]'); if (!z) return;
  openZoom(z.dataset.zoom, z.closest('.tpls')?.dataset.tpl);
});
function openZoom(key, form) {
  const t = S.templates.find(x => x.key === key); if (!t || !t.preview) return;
  S.zoom = { key, form, from: document.activeElement };
  $('#zoom-t').textContent = t.name; $('#zoom-pic').innerHTML = `<img src="${esc(t.preview)}" alt="${esc(t.name)} template, sample page">`;
  $('#zoom-d').textContent = TPL_USE[t.key] || t.description || ''; $('#zoom').showModal();
  $('#zoom-use').focus();
}
$('#zoom-use').addEventListener('click', () => {
  const z = S.zoom; $('#zoom').close(); if (!z?.form) return;
  const b = $(`.tpls[data-tpl="${z.form}"] .tpl[data-k="${CSS.escape(z.key)}"]`); if (b) { b.click(); b.focus(); }
});
$('#zoom').addEventListener('close', () => { if (S.zoom?.from && document.contains(S.zoom.from) && document.activeElement === document.body) S.zoom.from.focus(); });
document.addEventListener('keydown', e => {
  const t = e.target.closest?.('.tpl'); if (!t || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === ' ' || e.key.toLowerCase() === 'v') { e.preventDefault(); openZoom(t.dataset.k, t.closest('.tpls').dataset.tpl); }
});
$('#zoom').addEventListener('click', e => { if (e.target === $('#zoom') || e.target.closest('[data-close]')) $('#zoom').close(); });
const phPage = () => `<span class="ph" aria-hidden="true"><i></i><i></i><i class="h"></i><i class="w"></i><i class="m"></i><i class="w"></i><i class="h"></i><i class="w"></i><i class="m"></i><i class="w"></i></span>`;
document.addEventListener('click', e => {
  const t = e.target.closest('.tpl'); if (!t) return;
  const box = t.closest('.tpls'); S.tpl[box.dataset.tpl] = t.dataset.k;
  localStorage.setItem('jh-tpl', JSON.stringify(S.tpl));
  $$('.tpl', box).forEach(b => { const on = b === t; b.setAttribute('aria-checked', on); b.tabIndex = on ? 0 : -1; });
});
document.addEventListener('keydown', e => {
  const t = e.target.closest('.tpl'); if (!t || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
  const all = $$('.tpl', t.closest('.tpls')), i = all.indexOf(t), n = all[(i + (['ArrowRight', 'ArrowDown'].includes(e.key) ? 1 : -1) + all.length) % all.length];
  e.preventDefault(); n.focus(); n.click();
});

function renderSources() {
  const s = S.sources; if (!s) return;
  const vs = s.variants || [];
  $('#gen-known').textContent = vs.length ? `Your resumes so far: ${vs.map(v => `${v.key} (${v.title})`).join(', ')}` : 'No base resumes yet';
  const li = $('#g-linkedin'), web = $('#g-website');
  if (!li.value && s.links?.linkedin) li.value = s.links.linkedin;
  if (!web.value && s.links?.website) web.value = s.links.website;
  const base = $('#t-base'), cur = base.value;
  base.innerHTML = vs.map(v => `<option value="${esc(v.key)}">${esc(v.title)} (${esc(v.key)})</option>`).join('') || '<option value="">Best match</option>';
  if (cur) base.value = cur;
  const ideas = ['Product Manager', 'AI Product Lead', 'Program Manager', 'Business Development Manager', 'Digital Transformation Manager'];
  $('#role-ideas').innerHTML = ideas.map(r => `<button type="button" class="chip" data-role="${esc(r)}">${esc(r)}</button>`).join('');
  renderFiles('improve');
}
$('#role-ideas').addEventListener('click', e => { const b = e.target.closest('[data-role]'); if (b) { $('#g-role').value = b.dataset.role; $('#g-role').focus(); } });
function renderFiles(which) {
  const box = which === 'improve' ? $('#gen-files') : $('#ats-files');
  const sel = S.files[which];
  const known = which === 'improve' ? (S.sources?.uploads || []) : [];
  const all = [...sel.map(p => ({ path: p, name: p.split('/').pop() })), ...known.filter(u => !sel.includes(u.path))];
  box.innerHTML = all.map(f => {
    const on = sel.includes(f.path);
    return `<button type="button" class="file" aria-pressed="${on}" data-file="${esc(f.path)}" data-which="${which}" title="${on ? 'Used for this task. Click to leave it out' : 'Click to use this file'}">${ic(on ? 'checkc' : 'file', 's')}${esc(f.name)}<span class="sr">${on ? ', selected' : ''}</span></button>`;
  }).join('');
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-file]'); if (!b) return;
  const w = b.dataset.which, p = b.dataset.file, sel = S.files[w];
  if (w === 'ats') S.files.ats = sel.includes(p) ? [] : [p];
  else S.files[w] = sel.includes(p) ? sel.filter(x => x !== p) : [...sel, p];
  renderFiles(w);
});
async function uploadFiles(files, which) {
  for (const f of files) {
    if (f.size > 10 * 1024 * 1024) { toast(`${f.name} is larger than 10 MB`, { bad: true }); continue; }
    const data = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result).split(',')[1] || ''); r.onerror = rej; r.readAsDataURL(f); });
    try {
      const r = await post('/api/upload', { name: f.name, data });
      if (which === 'ats') S.files.ats = [r.path]; else S.files.improve = [...new Set([...S.files.improve, r.path])];
      S.sources = null; await api('/api/profile-sources').then(s => { S.sources = s; }).catch(() => {});
      renderFiles(which); toast(`Uploaded ${r.name}`);
    } catch (ex) { showError(ex); }
  }
}
$$('.drop').forEach(d => {
  const which = d.dataset.drop, input = $('input', d);
  input.addEventListener('change', () => { uploadFiles([...input.files], which); input.value = ''; });
  ['dragenter', 'dragover'].forEach(ev => d.addEventListener(ev, e => { e.preventDefault(); d.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => d.addEventListener(ev, () => d.classList.remove('over')));
  d.addEventListener('drop', e => { e.preventDefault(); uploadFiles([...e.dataTransfer.files], which); });
});
$$('[data-gen]').forEach(b => b.addEventListener('click', () => {
  S.gen = b.dataset.gen;
  $$('[data-gen]').forEach(x => x.setAttribute('aria-pressed', x === b));
  $('#f-improve').hidden = S.gen !== 'improve'; $('#f-role').hidden = S.gen !== 'role';
}));
$$('[data-src]').forEach(b => b.addEventListener('click', () => {
  S.atsSrc = b.dataset.src;
  $$('[data-src]').forEach(x => x.setAttribute('aria-pressed', x === b));
  $('#a-resume').hidden = S.atsSrc !== 'lib'; $('#a-up').hidden = S.atsSrc !== 'up'; renderFiles('ats');
}));
function renderResumeSelect() {
  const sel = $('#a-resume'), cur = sel.value;
  sel.innerHTML = S.resumes.length ? S.resumes.map(r => `<option value="${r.id}">${esc(resumeLabel(r))}, ${esc(tplName(r.template))}</option>`).join('') : '<option value="">No resumes yet: upload one</option>';
  if (cur) sel.value = cur;
}
const resumeLabel = r => r.kind === 'tailored' ? `${r.job_title || r.title}${r.company ? ` at ${r.company}` : ''}` : `${r.title || r.name}${r.kind !== 'base' ? ` (${KIND[r.kind].toLowerCase()})` : ''}`;

async function startTask(body, btn, label) {
  btn.classList.add('busy');
  try {
    const r = await post('/api/tasks', body);
    S.taskSel = r.task_id; S.sessionTasks.add(r.task_id); S.pinned = false;
    toast(`${label} started. Progress shows ${innerWidth < 1180 ? 'below' : 'on the right'}; you can keep working.`);
    await loadTasks(); selectTask(r.task_id);
    if (innerWidth < 1180) $('#runsheet').scrollIntoView({ behavior: REDUCED.matches ? 'auto' : 'smooth', block: 'start' });
  } catch (ex) { showError(ex); }
  finally { btn.classList.remove('busy'); }
}
function need(el, msg) {
  if (el.value.trim()) return true;
  const id = el.id + '-err';
  let m = document.getElementById(id);
  if (!m) { m = document.createElement('p'); m.className = 'field-err'; m.id = id; el.insertAdjacentElement('afterend', m); }
  m.innerHTML = `${ic('alert', 's')}<span>${esc(msg)}</span>`;
  el.setAttribute('aria-invalid', 'true'); el.setAttribute('aria-describedby', id); el.focus();
  return false;
}
document.addEventListener('input', e => {
  if (e.target.getAttribute('aria-invalid')) { e.target.removeAttribute('aria-invalid'); document.getElementById(e.target.id + '-err')?.remove(); e.target.removeAttribute('aria-describedby'); }
});
$('#f-improve').addEventListener('submit', e => {
  e.preventDefault();
  const links = { linkedin: $('#g-linkedin').value.trim(), website: $('#g-website').value.trim(), portfolio: $('#g-portfolio').value.trim() };
  if (!S.files.improve.length && !Object.values(links).some(Boolean) && !S.sources?.has_facts) return toast('Add your resume file or a link first', { bad: true });
  startTask({ kind: 'improve', template: S.tpl.improve, uploads: S.files.improve, links, notes: $('#g-notes').value.trim() }, e.submitter || $('button[type=submit]', e.target), 'Improving your resume');
});
$('#f-role').addEventListener('submit', e => {
  e.preventDefault(); if (!need($('#g-role'), 'Type the role, for example Product Manager')) return;
  startTask({ kind: 'role', template: S.tpl.role, role: $('#g-role').value.trim(), notes: $('#g-rnotes').value.trim(), add_to_search: $('#g-search').checked },
    e.submitter || $('button[type=submit]', e.target), 'Role version');
});
$('#f-ats').addEventListener('submit', e => {
  e.preventDefault(); if (!need($('#a-desc'), 'Paste the job description: the score compares your resume with it')) return;
  const body = { kind: 'ats', job_title: $('#a-title').value.trim(), job_description: $('#a-desc').value.trim() };
  if (S.atsSrc === 'up') { if (!S.files.ats.length) return toast('Upload the resume to check', { bad: true }); body.upload = S.files.ats[0]; }
  else { if (!$('#a-resume').value) return toast('Pick a resume or upload one', { bad: true }); body.resume_id = +$('#a-resume').value; }
  startTask(body, e.submitter || $('button[type=submit]', e.target), 'Coverage check');
});
$('#f-tailor').addEventListener('submit', e => {
  e.preventDefault(); const okT = need($('#t-desc'), 'Paste the job description: the score and the tailoring come from it'), okD = need($('#t-title'), 'Add the job title');
  if (!okT || !okD) return;
  startTask({ kind: 'tailor', template: S.tpl.tailor, job_title: $('#t-title').value.trim(), company: $('#t-company').value.trim(),
    job_description: $('#t-desc').value.trim(), job_url: $('#t-url').value.trim(), base: $('#t-base').value }, e.submitter || $('button[type=submit]', e.target), 'Tailoring');
});

// tasks: list, run sheet, live progress
const TAB_KINDS = { generate: ['improve', 'role', 'profile_align'], ats: ['ats'], tailor: ['tailor'], library: ['render'] };
const isLive = t => ['running', 'queued'].includes(t.status);
const tabTasks = () => S.tasks.filter(t => (TAB_KINDS[S.studioTab] || []).includes(t.kind));
async function loadTasks() {
  S.tasks = await api('/api/tasks');
  S.tasks.forEach(t => S.taskInfo.set(t.id, t));
  const mine = tabTasks(), sel = S.tasks.find(t => t.id === S.taskSel);
  if (!sel || (!S.pinned && !mine.includes(sel))) S.taskSel = (mine.find(isLive) || mine.find(t => S.sessionTasks.has(t.id)))?.id || null;
  renderTasks(); renderRunsheet();
  watchTask();
}
function taskTitle(t) {
  const q = t.request || {};
  if (t.kind === 'tailor') return `${q.job_title || 'Job'}${q.company ? ` at ${q.company}` : ''}`;
  if (t.kind === 'ats') {
    const r = q.resume_id != null ? S.resumes.find(x => x.id === q.resume_id) : null;
    const mine = r ? `${resumeLabel(r)} in ${tplName(r.template)}` : q.upload ? String(q.upload).split('/').pop() : 'Your resume';
    const words = (q.job_description || '').trim().split(/\s+/);
    const vs = q.job_title || (words[0] ? words.slice(0, 6).join(' ').replace(/[:;,.]+$/, '') + (words.length > 6 ? '…' : '') : 'the job');
    return `${mine} vs ${vs}`;
  }
  if (t.kind === 'role') return q.role || 'Role version';
  if (t.kind === 'render') { const r = S.resumes.find(x => x.id === q.resume_id); return `${r ? resumeLabel(r) : 'Resume #' + q.resume_id} in ${tplName(q.template)}`; }
  return 'Improved master resume';
}
const taskIcon = s => ({ done: 'check', failed: 'x', cancelled: 'x', running: 'loader', queued: 'clock' }[s] || 'clock');
function renderTasks() {
  const list = tabTasks();
  $('#h-tasks').textContent = { generate: 'Recent generations', ats: 'Recent coverage checks', tailor: 'Recent tailoring' }[S.studioTab] || 'Recent tasks';
  $('#tasks').innerHTML = list.length ? list.slice(0, 8).map(t => `<li><button type="button" data-task="${t.id}" aria-current="${t.id === S.taskSel}">
      <span class="tk-ic ${t.status}">${ic(taskIcon(t.status), t.status === 'running' ? 'spin' : '')}</span>
      <span><b style="font-weight:580">${esc(TASK[t.kind] || t.kind)}</b><br><span class="muted">${esc(taskTitle(t))}</span></span>
      <span class="when">${esc(rel(t.created_at, true))}</span></button></li>`).join('')
    : `<li class="tape-empty">None yet. Each one you start is kept here with its result.</li>`;
  studioLock();
}
$('#tasks').addEventListener('click', e => { const b = e.target.closest('[data-task]'); if (b) { S.pinned = true; selectTask(+b.dataset.task); } });
// one task runs at a time: while one runs, the start buttons wait and say why
function studioLock() {
  const run = S.tasks.find(isLive);
  $$('#v-studio form button[type=submit]').forEach(b => {
    b.disabled = !!run;
    let n = b.parentElement.querySelector('.lock-note');
    if (!run) { n?.remove(); return; }
    if (!n) { n = document.createElement('span'); n.className = 'lock-note'; b.insertAdjacentElement('afterend', n); }
    const st = parseTs(run.started_at || run.created_at);
    n.dataset.start = st ? st.getTime() : '';
    n.innerHTML = `${ic('loader', 's spin')}Another task is running${st ? ` <span class="num">${mmss(Date.now() - st)}</span>` : ''}`;
  });
}
async function selectTask(id) {
  S.taskSel = id;
  try { const t = await api(`/api/tasks/${id}`); const i = S.tasks.findIndex(x => x.id === id); if (i >= 0) S.tasks[i] = t; else S.tasks.unshift(t); } catch (ex) { showError(ex); }
  renderTasks(); renderRunsheet(); watchTask();
}

const IDLE = {
  generate: ['sparkles', 'What you get', ['An improved master resume, or a version aimed at one role', 'Rendered in the template you pick, as a PDF', 'A truth check: every claim must be in your facts file'], 'Usually 2 to 5 minutes'],
  ats: ['gauge', 'What you get', ['Requirement coverage from 0 to 100: how much of what this job asks for your resume shows', 'Which required and preferred terms are found, as synonyms, or missing', 'A parse check: your name, contact details and headings read cleanly, with no hidden text'], 'Usually under a minute'],
  tailor: ['pen', 'What you get', ['A tailored resume PDF built from your real bullets', 'Requirement coverage before and after tailoring, and what is still missing', 'The job added to your tracker, ready to approve'], 'Usually 1 to 5 minutes'],
};
const WAIT = {
  ats: 'Usually under a minute. Nothing is saved; the score shows here.',
  tailor: 'Usually 1 to 5 minutes. You can leave this page; the task keeps running, the resume lands in your Library and the job joins your tracker.',
  improve: 'Usually 2 to 5 minutes. You can leave this page; the task keeps running and the result lands in your Library.',
  role: 'Usually 2 to 5 minutes. You can leave this page; the task keeps running and the result lands in your Library.',
  render: 'Usually under a minute. The new PDF lands in your Library.',
};
let lastSteps = { id: null, n: 0 };
function renderRunsheet() {
  const el = $('#runsheet'), t = S.tasks.find(x => x.id === S.taskSel);
  if (!t) {
    const [icn, h, pts, time] = IDLE[S.studioTab] || IDLE.generate;
    el.innerHTML = `<header class="sheet-h"><div><h2 id="h-run">${h}</h2><p class="sub">${esc(time)}. It runs in the background on your own Claude subscription; each step shows here.</p></div></header>
      <ul class="idle">${pts.map(x => `<li>${ic('check', 's')}<span>${esc(x)}</span></li>`).join('')}</ul>`;
    studioLock();
    return;
  }
  const live = ['running', 'queued'].includes(t.status);
  const start = parseTs(t.started_at || t.created_at), end = parseTs(t.finished_at);
  const steps = (t.steps || []).filter(s => s.text !== 'Done');
  const fresh = lastSteps.id === t.id ? steps.length - lastSteps.n : 0;
  lastSteps = { id: t.id, n: steps.length };
  const stateTxt = { queued: 'Waiting to start', running: 'Working', done: 'Done', failed: 'Failed', cancelled: 'Cancelled' }[t.status] || t.status;
  const t0 = start ? start.getTime() : null;
  const stepList = `<ol class="steps"${live ? ' aria-live="polite" aria-label="Progress"' : ' aria-label="Steps"'}>${steps.map((s, i) => {
      const cur = live && i === steps.length - 1, ts = parseTs(s.ts);
      return `<li class="${cur ? 'cur' : ''}${live && i >= steps.length - fresh && !REDUCED.matches ? ' new' : ''}"><span class="m">${cur ? ic('loader', 'spin') : ic('check')}</span><span class="t">${esc(s.text)}</span><span class="at" title="${esc(abs(s.ts))}">${ts && t0 ? '+' + mmss(ts - t0) : ''}</span></li>`;
    }).join('')}</ol>`;
  const took = start ? mmss((end || new Date()) - start) : '';
  el.innerHTML = `<header class="sheet-h"><div><h2 id="h-run">${esc(TASK[t.kind] || t.kind)}</h2><p class="sub">${esc(taskTitle(t))}</p></div>
      <div class="tools"><span class="task-state ${t.status}">${live ? ic('loader', 's spin') : ic(t.status === 'done' ? 'check' : 'x', 's')}${esc(stateTxt)}</span></div></header>
    ${live ? `<div class="run-meta">
      <span class="elapsed" id="elapsed" data-start="${t0 || ''}" data-end="" aria-label="Elapsed time">${ic('clock', 's')} ${took}</span>
      <button class="btn sm ghost danger" type="button" id="task-cancel">${ic('x', 's')}Cancel</button></div>
      <div class="progress" aria-hidden="true"><i></i></div>${stepList}
      <p class="wait-note">${WAIT[t.kind] || WAIT.improve}</p>` : ''}
    ${t.status === 'done' ? resultHtml(t) : ''}
    ${t.status === 'failed' || t.status === 'cancelled' ? failHtml(t) : ''}
    ${!live && steps.length ? `<details class="steps-sum"><summary>${steps.length} step${steps.length === 1 ? '' : 's'}${took ? `, took ${took}` : ''}</summary>${stepList}</details>` : ''}`;
  $('#task-cancel')?.addEventListener('click', async () => {
    if (!await confirmBox({ title: 'Cancel this task?', text: 'Claude stops working on it. Nothing is saved from a cancelled task.', ok: 'Cancel task' })) return;
    try { await post(`/api/tasks/${t.id}/cancel`); toast('Task cancelled'); selectTask(t.id); } catch (ex) { showError(ex); }
  });
  if (t.status === 'done') animateRing();
  const jid = t.result?.job_id;
  if (jid && !S.jobCache[jid]) api(`/api/job/${encodeURIComponent(jid)}`).then(j => { S.jobCache[jid] = j; JOBS.set(j.id, j); if (S.taskSel === t.id) renderRunsheet(); }).catch(() => { S.jobCache[jid] = { missing: true }; });
  studioLock();
}
function ring(score, before) {
  const C = 2 * Math.PI * 40, off = C * (1 - (score || 0) / 100), tone = score >= 75 ? 'var(--up)' : score >= 60 ? 'var(--attn)' : 'var(--down)';
  return `<div class="ring" style="--c:${tone}" role="img" aria-label="Requirement coverage ${score} out of 100${before != null ? `, up from ${before}` : ''}">
    <svg viewBox="0 0 100 100"><circle class="trk" cx="50" cy="50" r="40"/>
    ${before != null ? `<circle class="was" cx="50" cy="50" r="46" stroke-dasharray="${2 * Math.PI * 46 * before / 100} 999"/>` : ''}
    <circle class="val" cx="50" cy="50" r="40" stroke-dasharray="${C}" stroke-dashoffset="${REDUCED.matches ? off : C}" data-off="${off}"/></svg><b>${score}</b></div>`;
}
function animateRing() { requestAnimationFrame(() => requestAnimationFrame(() => $$('.ring .val').forEach(c => { c.style.strokeDashoffset = c.dataset.off; }))); }
function resultHtml(t) {
  const r = t.result || {}, a = r.ats || null, res = S.resumes.find(x => x.id === r.resume_id);
  const pdf = r.pdf_url ? fileUrl(r.pdf_url.replace(/^\/files\//, '').split('/').map(decodeURIComponent).join('/')) : res?.pdf_url;
  let h = '<div class="result">';
  if (a && a.blocked) h += blockedHtml(a);
  else if (a && a.score != null) {
    const d = a.before != null ? a.score - a.before : null;
    h += `<div class="scorebox">${ring(a.score, a.before)}<div class="ba">
      <p class="ring-cap"><b>${esc(a.label || 'Requirement coverage')}</b>${infoTip(a.explain || COVERAGE_EXPLAIN, 'What is requirement coverage?')}${d != null ? ` <span class="delta ${d >= 0 ? 'up' : 'down'}">${d >= 0 ? '+' : ''}${d} vs base</span>` : ''}</p>
      ${a.before != null ? `<div class="row"><span>Base</span><i style="width:${a.before}%"></i><b>${a.before}</b></div>` : ''}
      ${a.before != null ? `<div class="row after"><span>Tailored</span><i style="width:${a.score}%"></i><b>${a.score}</b></div>
      ${a.required_pct != null ? `<span class="quiet">Required terms ${a.required_pct}%, preferred ${a.preferred_pct ?? '–'}%</span>` : ''}`
      : `${a.required_pct != null ? `<div class="row terms"><span>Required terms</span><i style="width:${a.required_pct}%"></i><b>${a.required_pct}%</b></div>` : ''}
      ${a.preferred_pct != null ? `<div class="row terms"><span>Preferred terms</span><i style="width:${a.preferred_pct}%"></i><b>${a.preferred_pct}%</b></div>` : ''}`}</div></div>`;
  }
  if (pdf) {
    h += `<div class="res-acts"><a class="btn sm" href="${esc(pdf)}" target="_blank" rel="noopener">${ic('ext', 's')}Open</a><a class="btn sm" href="${esc(dl(pdf))}">${ic('download', 's')}Download</a>
      ${r.resume_id ? `<button class="btn sm" type="button" data-reveal="${r.resume_id}">${ic('folder', 's')}Show in ${FOLDER}</button>` : ''}
      <a class="btn sm ghost" href="#studio/library">${ic('library', 's')}Library</a>
      ${r.resume_id && res && t.kind !== 'ats' ? `<label class="sr" for="rs-rr">Re-render in another template</label><select class="select sm" id="rs-rr" data-rerender="${r.resume_id}"><option value="">Another template</option>${S.templates.filter(x => x.key !== res.template).map(x => `<option value="${esc(x.key)}">${esc(x.name)}</option>`).join('')}</select>` : ''}</div>`;
  }
  if (t.kind === 'ats' && t.request?.job_description) {
    h += `<div class="next"><span class="quiet">Next</span><button class="btn sm primary" type="button" data-tailor-from="${t.id}">${ic('pen', 's')}Tailor to this job</button></div>`;
  }
  const job = r.job_id ? S.jobCache[r.job_id] : null;
  if (t.kind === 'tailor' && job && !job.missing) {
    h += `<div class="next"><span class="quiet">Next</span><button class="btn sm" type="button" data-open="${esc(job.id)}">${ic('eye', 's')}View job</button>
      ${['tailored', 'queued'].includes(job.status) && !web(job.url) ? `<button class="btn sm" type="button" data-act="done_by_me" data-id="${esc(job.id)}">${ic('usercheck', 's')}I applied myself</button><span class="quiet">No job link was given, so the apply session cannot open it.</span>`
        : job.status === 'tailored' ? `<button class="btn sm primary" type="button" data-act="approve" data-id="${esc(job.id)}" aria-label="Approve ${esc(job.title)} for the next session">${ic('check', 's')}Approve for next session</button>`
        : job.status === 'queued' ? `<span class="approved-tag">${ic('checkc', 's')}Approved for the next session</span>` : ''}</div>`;
  }
  if (a && a.gaps && a.gaps.length) h += `<div><h3 class="h-sm">Missing terms <span class="quiet">(add only what you really have)</span></h3><div class="chips">${a.gaps.map(g => `<button type="button" class="chip gap" data-gap="${esc(g)}" aria-describedby="gap-hint">${ic('x', 's')}${esc(g)}</button>`).join('')}</div>
    <p class="quiet" id="gap-hint">Only add a term if it is true for you: put it in your facts file, then tailor again.</p></div>`;
  if (a && a.parse_checks) { const bad = Object.entries(a.parse_checks).filter(([, v]) => !v); h += `<p class="quiet">${bad.length ? `Parse check problems: ${bad.map(([k]) => esc(k.replace(/_/g, ' '))).join(', ')}` : 'Parse check passed: name, email, phone and section headings read cleanly.'}</p>`; }
  if (r.notes) h += `<p class="notes">${esc(r.notes)}</p>`;
  (r.warnings || []).forEach(w => { h += `<p class="warn">${ic('alert', 's')}<span>${esc(w)}</span></p>`; });
  if (pdf) h += `<iframe class="pdf" src="${esc(pdf)}#view=FitH&toolbar=0" title="Resume preview" loading="lazy"></iframe>`;
  return h + '</div>';
}
document.addEventListener('click', e => {
  const g = e.target.closest('[data-gap]'); if (!g) return;
  const r = g.getBoundingClientRect();
  tipShow(`Only add <b>${esc(g.dataset.gap)}</b> if it is true for you.<br>Put it in your facts file, then tailor again.`, r.left + r.width / 2, r.top);
  clearTimeout(S.gapT); S.gapT = setTimeout(tipHide, 4500);
});
document.addEventListener('focusout', e => { if (e.target.closest?.('[data-gap]')) tipHide(); });
// ATS result -> Tailor tab with the same job filled in
document.addEventListener('click', e => {
  const b = e.target.closest('[data-tailor-from]'); if (!b) return;
  const q = S.tasks.find(x => x.id === +b.dataset.tailorFrom)?.request || {};
  S.pinned = false; S.taskSel = null;
  location.hash = '#studio/tailor';
  setTimeout(() => {
    $('#t-title').value = q.job_title || ''; $('#t-desc').value = q.job_description || '';
    ['#t-title', '#t-desc'].forEach(k => $(k).dispatchEvent(new Event('input', { bubbles: true })));
    const f = q.job_title ? $('#t-company') : $('#t-title');
    f.focus(); f.scrollIntoView({ block: 'center', behavior: REDUCED.matches ? 'auto' : 'smooth' });
    toast(q.job_title ? 'Job filled in. Add the company if you know it, then tailor.' : 'Description filled in. Add the job title, then tailor.');
  }, 80);
});
function failHtml(t) {
  const e = t.error || (t.status === 'cancelled' ? 'You cancelled this task.' : 'The task stopped without a result.');
  const signin = /sign|login|log in|auth|api key/i.test(e);
  return `<div class="result"><div class="err" role="alert"><b>${t.status === 'cancelled' ? 'Cancelled' : 'This task did not finish'}</b>${esc(e)}</div>
    ${signin ? `<p class="notes">Generation needs Claude Code signed in with your Claude subscription. Run this in a terminal, then start the task again:</p>
      <span class="cmd"><code>claude auth login --claudeai</code><button class="btn sm ghost" type="button" data-copy="claude auth login --claudeai">${ic('copy', 's')}Copy</button></span>` : ''}</div>`;
}
function watchTask() {
  clearTimeout(S.taskPoll);
  const t = S.tasks.find(x => x.id === S.taskSel);
  if (!t || !['running', 'queued'].includes(t.status) || S.view !== 'studio') return;
  S.taskPoll = setTimeout(async () => {
    if (document.hidden) return watchTask();
    try {
      const n = await api(`/api/tasks/${t.id}`); const i = S.tasks.findIndex(x => x.id === t.id); S.tasks[i] = n; S.taskInfo.set(n.id, n);
      if (n.status !== t.status || (n.steps || []).length !== (t.steps || []).length) {
        if (n.status === 'done') { S.resumes = await api('/api/resumes'); toast(`${TASK[n.kind] || 'Task'} finished`); $('#lib-n').textContent = S.resumes.length; renderResumeSelect(); }
        if (n.status === 'failed') toast(`${TASK[n.kind] || 'Task'} did not finish`, { bad: true });
        renderTasks(); renderRunsheet();
      }
    } catch (ex) { /* the pulse shows connection problems */ }
    watchTask();
  }, 1500);
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-reveal]'); if (!b) return;
  try { await post(`/api/resumes/${b.dataset.reveal}/reveal`); toast(`Opened in ${FOLDER}`); } catch (ex) { showError(ex); }
});

// library
function renderLibrary() {
  const kinds = ['all', 'base', 'improved', 'role', 'tailored'];
  const cnt = k => k === 'all' ? S.resumes.length : S.resumes.filter(r => r.kind === k).length;
  $('#lib-kinds').innerHTML = kinds.map(k => `<button type="button" class="chip" aria-pressed="${S.libKind === k}" data-kind="${k}">${k === 'all' ? 'All' : KIND[k]} <span class="num">${cnt(k)}</span></button>`).join('');
  const q = S.libQ.toLowerCase();
  const list = S.resumes.slice().sort((a, b) => String(b.created_at).localeCompare(String(a.created_at))).filter(r => (S.libKind === 'all' || r.kind === S.libKind) &&
    (!q || [r.name, r.title, r.job_title, r.company, r.template, r.file_name].join(' ').toLowerCase().includes(q)));
  const el = $('#lib');
  if (!list.length) { el.innerHTML = `<div class="sheet" style="grid-column:1/-1"><div class="empty">${ic('library')}<b>${S.resumes.length ? 'No resumes match' : 'No resumes yet'}</b><p>${S.resumes.length ? 'Try another filter or search.' : 'Generate one in the Generate or Tailor tab. Base resumes appear after setup.'}</p></div></div>`; return; }
  el.innerHTML = list.map(r => {
    const tp = S.templates.find(t => t.key === r.template), missing = r.exists === false;
    return `<article class="doc${missing ? ' missing' : ''}" aria-label="${esc(resumeLabel(r))}">
      <a class="thumb" ${missing ? '' : `href="${esc(r.pdf_url)}" target="_blank" rel="noopener"`} tabindex="-1" aria-hidden="true">
        <span class="kind"><span class="kind-tag ${r.kind}">${esc(KIND[r.kind] || r.kind)}</span></span>
        ${tp?.preview ? `<img src="${esc(tp.preview)}" alt="" loading="lazy">` : phPage()}</a>
      <div class="body"><span class="nm">${esc(r.kind === 'tailored' ? (r.job_title || r.title) : (r.title || r.name))}</span>
        <span class="for">${r.kind === 'tailored' ? `For ${esc(r.company || 'a job')}` : r.kind === 'base' ? `Base resume ${esc(r.name)}` : r.kind === 'role' ? `Role version ${esc(r.name)}` : 'Improved master'}</span>
        <span class="meta"><span>${esc(tplName(r.template))}</span>${r.ats_score != null ? `<span title="Requirement coverage">Coverage <b>${r.ats_score}</b></span>` : ''}${r.pages ? `<span>${r.pages} page${r.pages > 1 ? 's' : ''}</span>` : ''}<span>${esc(rel(r.created_at, true))}</span>${missing ? '<span class="st bad">File missing</span>' : ''}</span></div>
      <div class="acts">
        <a class="btn sm" ${missing ? 'aria-disabled="true"' : `href="${esc(r.pdf_url)}" target="_blank" rel="noopener"`}>${ic('ext', 's')}Open</a>
        <a class="btn sm icon" ${missing ? 'aria-disabled="true"' : `href="${esc(dl(r.pdf_url))}"`} aria-label="Download ${esc(r.file_name || 'PDF')}" title="Download">${ic('download', 's')}</a>
        <button class="btn sm icon" type="button" data-reveal="${r.id}" aria-label="Show in ${FOLDER}" title="Show in ${FOLDER}"${missing ? ' disabled' : ''}>${ic('folder', 's')}</button>
        <label class="sr" for="rr-${r.id}">Re-render in another template</label>
        <select class="select sm" id="rr-${r.id}" data-rerender="${r.id}"${missing ? ' disabled' : ''}><option value="">Re-render</option>${S.templates.filter(t => t.key !== r.template).map(t => `<option value="${esc(t.key)}">${esc(t.name)}</option>`).join('')}</select>
      </div></article>`;
  }).join('');
}
$('#lib-kinds').addEventListener('click', e => { const b = e.target.closest('[data-kind]'); if (b) { S.libKind = b.dataset.kind; renderLibrary(); } });
$('#libq').addEventListener('input', debounce(e => { S.libQ = e.target.value.trim(); renderLibrary(); }, 150));
document.addEventListener('change', async e => {
  const s = e.target.closest('[data-rerender]'); if (!s || !s.value) return;
  const id = +s.dataset.rerender, tpl = s.value; s.value = '';
  try {
    const r = await post('/api/tasks', { kind: 'render', template: tpl, resume_id: id });
    toast(`Re-rendering in ${tplName(tpl)}. It appears in the Library in a few seconds.`);
    if (S.studioTab === 'library') { S.taskSel = r.task_id; S.pinned = true; }
    await loadTasks();
  } catch (ex) { showError(ex); }
});

// ---------- job detail drawer: see views.js (openJob, renderDrawer) ----------
const safeJson = s => { try { return JSON.parse(s); } catch (e) { return {}; } };
$('#drawer').addEventListener('click', e => {
  const d = $('#drawer');
  if (e.target === d || e.target.closest('[data-close]')) d.close();
  if (e.target.closest('[data-act]') && !e.target.closest('[data-act="blacklist"]')) setTimeout(() => d.open && d.close(), 50);
});

// ---------- live: pulse every 4 s, pause when hidden ----------
function badges() {
  const p = S.pulse?.counts, needs = p ? p.needs_you : S.stats?.kpi.needs_you || 0;
  const attn = (needs || 0) + S.questions.length, nb = $('#nav-attn');
  nb.hidden = !attn; nb.textContent = attn; nb.title = `${needs} applications and ${S.questions.length} questions need you`;
  const tr = S.pulse?.tasks_running || 0, tb = $('#nav-task');
  tb.hidden = !tr; tb.textContent = tr; tb.title = `${tr} studio task running`;
}
// first run, or a settings file that cannot be read: say what to do, on every page
function renderSetup() {
  const s = S.pulse?.setup, el = $('#setup-note'), key = s ? s.kind + s.file : '';
  if (el.dataset.k === key) return;
  const was = el.dataset.k; el.dataset.k = key; el.hidden = !s;
  if (was) { S.sources = null; refreshView(); }   // setup was finished, or moved on: load the real content
  el.innerHTML = !s ? '' : s.kind === 'home' ? `<div class="banner" role="status">${ic('alert')}<b>Your job-hunt folder was not found</b><p>${esc(s.text)}</p></div>` : s.kind === 'broken' ? `<div class="banner" role="status">${ic('alert')}<b>${esc(s.file)} needs a fix</b><p>${esc(s.text)} The file is in <code>${esc(s.home)}</code>. This page works again as soon as it is saved.</p></div>`
    : `<div class="banner" role="status">${ic('info')}<b>${s.kind === 'sample' ? 'These are still the sample details' : 'Finish setup to start'}</b>
      <p>Setup takes your resume and your search rules, and saves them in <code>${esc(s.home)}</code> on this computer. Run this in Claude Code, then come back: this page updates by itself.</p>
      <div><span class="cmd"><code>/job-hunt:setup</code><button class="btn sm ghost" type="button" data-copy="/job-hunt:setup">${ic('copy', 's')}Copy</button></span></div></div>`;
}
function renderRunChip() {
  const p = S.pulse, el = $('#runchip'); if (!p) return;
  const run = p.run && !p.run.finished ? p.run : null;
  if (run) el.innerHTML = `<a class="run-chip" href="#today">${ic('loader', 's spin')}<span class="lbl">${esc(cap1(run.kind))} run in progress</span></a>`;
  else if (p.tasks_running) el.innerHTML = `<a class="run-chip" href="#studio">${ic('loader', 's spin')}<span class="lbl">Studio task running</span></a>`;
  else el.innerHTML = '';
}
async function pulse(force) {
  if (document.hidden && !force) return;
  try {
    const p = await api('/api/pulse');
    S.pulse = p; S.pulseAt = Date.now();
    if (!S.online) { S.online = true; $('#live').title = ''; toast('Back in touch with the dashboard server'); liveRefresh(); }
    $('#live').classList.remove('err', 'paused'); $('#live b').textContent = 'Live';
    renderRunChip(); badges(); renderSetup();
    if (S.version !== null && p.version !== S.version && !force) {
      S.version = p.version;
      if (parseInt(p.version, 10) < S.lastEvent) { S.resumes = []; await loadTape().catch(() => {}); }   // the tracker was wiped: start the feed again
      await pullEvents().catch(() => {});
      await liveRefresh();
      if (S.stats && S.view !== 'studio') renderKpis();
    } else {
      S.version = p.version;
      if (S.pending && !force && !isBusy()) await liveRefresh();
    }
    if (S.stats && S.view !== 'studio' && force) renderKpis();
  } catch (ex) {
    S.online = false; $('#live').classList.add('err'); $('#live-ago').textContent = ex.status ? 'server error, retrying' : 'server stopped, retrying';
    $('#live').title = ex.message; $('#live b').textContent = 'Offline';
  }
}
function tickClock() {
  if (S.online && S.pulseAt) {
    const s = Math.round((Date.now() - S.pulseAt) / 1000);
    $('#live-ago').textContent = document.hidden ? 'paused' : s < 3 ? 'updated just now' : `updated ${s}s ago`;
  }
  const el = $('#elapsed');
  if (el && el.dataset.start && !el.dataset.end) el.innerHTML = `${ic('clock', 's')} ${mmss(Date.now() - +el.dataset.start)}`;
  $$('.lock-note[data-start] .num').forEach(n => { const st = +n.parentElement.dataset.start; if (st) n.textContent = mmss(Date.now() - st); });
}
function tickTimes() { $$('time[data-rel]').forEach(t => { t.textContent = rel(t.getAttribute('datetime'), t.dataset.rel === 'l'); }); }
setInterval(() => pulse(), 4000);
setInterval(tickClock, 1000);
setInterval(tickTimes, 30000);
document.addEventListener('visibilitychange', () => {
  $('#live').classList.toggle('paused', document.hidden);
  if (!document.hidden) { pulse(); watchTask(); }
});

// ---------- boot ----------
addEventListener('DOMContentLoaded', async function boot() {
  await pulse(true);
  loadTape().catch(showError);
  if (!location.hash) history.replaceState(null, '', '#today');
  route();
  api('/api/templates').then(t => { S.templates = t; }).catch(() => {});
  if (S.view !== 'jobs') api('/api/questions').then(q => { S.questions = q; badges(); }).catch(() => {});
});
