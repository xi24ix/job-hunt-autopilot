/* Job Hunt Autopilot dashboard, part 2: pipeline board, answer bank, settings, follow-ups, career audit,
   receipts, platform health, job quality, export. Loaded after app.js and shares its helpers ($, api, post, esc, ic, S, ...).
   API contract: scripts/dashboard/API.md. */
'use strict';

// ---------- shared bits ----------
const STAGES = ['applied', 'screening', 'interview', 'final', 'offer', 'accepted'];
const CLOSED_ST = ['rejected', 'withdrawn', 'ghosted'];
const STAGE_L = { applied: 'Applied', screening: 'Screening', interview: 'Interview', final: 'Final round', offer: 'Offer', accepted: 'Accepted',
  rejected: 'Rejected', withdrawn: 'Withdrawn', ghosted: 'Ghosted' };
const stageL = s => STAGE_L[s] || cap1(s || '');
const STAGE_TONE = { screening: 'act', interview: 'good', final: 'good', offer: 'good', accepted: 'good', rejected: 'bad', ghosted: '', withdrawn: '' };
const IKIND = { phone: 'Phone', video: 'Video', onsite: 'Onsite', take_home: 'Take-home', other: 'Other' };
const IRES = { pending: 'Pending', passed: 'Passed', failed: 'Not passed', cancelled: 'Cancelled' };
const HGROUP = { greenhouse: 'direct', lever: 'direct', ashby: 'direct', manual: 'direct', remotive: 'remote_board', remoteok: 'remote_board',
  himalayas: 'remote_board', wwr: 'remote_board', remote_boards: 'remote_board' };
const PLATG = k => ({ remote_board: 'Remote boards', direct: 'Company sites' }[k] || PLAT[k] || cap1(k));
const plural = (n, w, ws) => `${n} ${n === 1 ? w : (ws || w + 's')}`;
const isDateOnly = s => /^\d{4}-\d{2}-\d{2}$/.test(String(s || ''));
function fmtWhen(s) {
  if (!s) return '';
  if (isDateOnly(s)) return new Date(s + 'T12:00').toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' });
  const d = parseTs(s); if (!d) return String(s);
  return d.toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}
function isPast(s) { if (!s) return false; const d = isDateOnly(s) ? new Date(s + 'T23:59') : parseTs(s); return !!d && d < new Date(); }
function splitAt(s) {   // ISO -> {date, time} in local time, for date + time inputs
  if (!s) return { date: '', time: '' };
  if (isDateOnly(s)) return { date: s, time: '' };
  const d = parseTs(s); if (!d) return { date: '', time: '' };
  const p = n => String(n).padStart(2, '0');
  return { date: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`, time: `${p(d.getHours())}:${p(d.getMinutes())}` };
}
const joinAt = (date, time) => date ? (time ? `${date}T${time}` : date) : '';
function relFuture(s) {   // "in 2 days", "tomorrow", "today"
  const d = isDateOnly(s) ? new Date(s + 'T12:00') : parseTs(s); if (!d) return '';
  const days = Math.round((new Date(d.toDateString()) - new Date(new Date().toDateString())) / 864e5);
  return days === 0 ? 'today' : days === 1 ? 'tomorrow' : days === -1 ? 'yesterday' : days > 0 ? `in ${days} days` : `${-days} days ago`;
}
// tooltips for small (i) buttons and chips: hover or focus
const COVERAGE_EXPLAIN = 'Requirement coverage: the share of the job\'s required and preferred terms your resume shows, in its exact or synonym wording. '
  + 'It is our own estimate, not a score any applicant tracking system gives. The parse check confirms your name, contact details and headings can be read.';
const infoTip = (text, label = 'What does this mean?') => `<button class="info-tip" type="button" data-tip="${esc(text)}" aria-label="${esc(label)}">${ic('info', 's')}</button>`;
function showTipFor(el) { const r = el.getBoundingClientRect(); tipShow(esc(el.dataset.tip), r.left + r.width / 2, r.top); }
document.addEventListener('pointerover', e => { const t = e.target.closest?.('[data-tip]'); if (t) showTipFor(t); });
document.addEventListener('pointerout', e => { if (e.target.closest?.('[data-tip]')) tipHide(); });
document.addEventListener('focusin', e => { const t = e.target.closest?.('[data-tip]'); if (t) showTipFor(t); });
document.addEventListener('focusout', e => { if (e.target.closest?.('[data-tip]')) tipHide(); });
document.addEventListener('click', e => { const t = e.target.closest('.info-tip'); if (t) { showTipFor(t); clearTimeout(S.tipT); S.tipT = setTimeout(tipHide, 6000); } });

// ---------- export: a menu of Markdown / JSON downloads (GET /api/export) ----------
function exportUrl(view, params, fmt) {
  const q = new URLSearchParams({ view, format: fmt });
  Object.entries(params || {}).forEach(([k, v]) => { if (v != null && v !== '') q.set(k, v); });
  return '/api/export?' + q;
}
function exportBtn(view, params = {}, label = 'Export', cls = 'sm') {
  return `<button class="btn ${cls} ghost" type="button" data-export="${esc(view)}" data-ep="${esc(JSON.stringify(params))}" aria-haspopup="menu" aria-expanded="false">${ic('download', 's')}${esc(label)}</button>`;
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-export]'); if (!b) return;
  const params = safeJson(b.dataset.ep || '{}'), v = b.dataset.export;
  menu(b, [{ icon: 'file', label: 'Markdown (.md)', run: () => saveFile(exportUrl(v, params, 'md')) },
    { icon: 'terminal', label: 'JSON (.json)', run: () => saveFile(exportUrl(v, params, 'json')) }]);
});

// ---------- platform health ----------
async function loadHealth() { try { S.health = await api('/api/health'); } catch (ex) { S.health = null; } return S.health; }
// backend reasons carry raw timestamps ("captcha at 2026-12-18T02:54:16+03:00: ..."): show them as people read them
const hReason = t => cap1(String(t || '').replace(/(\bat )?\b(\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:[+-]\d\d:\d\d|Z)?)/g, (m, at, ts) => isPast(ts) ? rel(ts, true) : (at || '') + fmtWhen(ts)));
function healthText(h) {
  if (!h) return ['', '', ''];
  const until = h.until ? fmtWhen(h.until) : '';
  const midnight = h.until && /T00:00/.test(h.until);
  switch (h.status) {
    case 'ramping': return ['act', 'trend', h.ramp_day ? `New account, day ${h.ramp_day}: ${h.cap_today} a day` : `New account: starts at ${h.cap_today} a day`];
    case 'cooling_down': return ['attn', 'pause', midnight ? 'Resting until midnight' : `Resting until ${until}`];
    case 'paused': return ['bad', 'pause', `Paused until ${until || 'you resume it'}`];
    case 'needs_login': return ['bad', 'usercheck', 'Needs you to sign in'];
    default: return ['good', 'checkc', 'OK'];
  }
}
function healthBadge(h) {
  const [tone, icon, text] = healthText(h);
  return `<span class="hb ${tone}"${h.reason ? ` title="${esc(hReason(h.reason))}"` : ''}>${ic(icon, 's')}${esc(text)}</span>`;
}
const healthOf = platform => S.health?.[HGROUP[platform] || platform] || null;
function healthStrip() {
  const el = $('#queue-health'); if (!el) return;
  const bad = Object.values(S.health || {}).filter(h => h.status !== 'ok');
  el.hidden = !bad.length;
  el.innerHTML = bad.map(h => `<span class="hs${h.status === 'ramping' ? ' calm' : ''}">${ic(h.status === 'ramping' ? 'info' : 'alert', 's')}<b>${esc(PLATG(h.platform))}</b> ${healthBadge(h)}${h.reason ? `<span class="quiet">${esc(hReason(h.reason))}</span>` : ''}
    ${h.status === 'needs_login' ? `<button class="btn sm" type="button" data-resume-p="${esc(h.platform)}">${ic('usercheck', 's')}I've signed in, resume</button>` : ''}</span>`).join('');
}
function renderPlatforms() {
  const hs = Object.values(S.health || {});
  if ($('#plat-sheet')) $('#plat-sheet').hidden = !hs.length;
  $$('.platlist').forEach(el => {
    el.innerHTML = hs.map(h => {
      const left = h.cap_today ? `${h.applied_today} of ${h.cap_today} today` : `${h.applied_today} today`;
      return `<li><span class="pn">${esc(PLATG(h.platform))}</span>${healthBadge(h)}<span class="pc num">${esc(left)}</span>
        ${h.status === 'needs_login' ? `<button class="btn sm" type="button" data-resume-p="${esc(h.platform)}">${ic('usercheck', 's')}I've signed in, resume</button>`
          : ['cooling_down', 'paused'].includes(h.status) ? `<button class="btn sm ghost" type="button" data-resume-all="${esc(h.platform)}">${ic('play', 's')}Resume early</button>` : ''}
        ${h.reason || h.notes?.length ? `<span class="quiet pnote">${esc(hReason([h.reason, ...(h.notes || []).filter(n => !(h.reason || '').includes(n))].filter(Boolean).join('. ')))}</span>` : ''}</li>`;
    }).join('') || '<li class="quiet">No platforms yet.</li>';
  });
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-resume-p], [data-resume-all]'); if (!b) return;
  const p = b.dataset.resumeP || b.dataset.resumeAll, all = !!b.dataset.resumeAll;
  if (all && !await confirmBox({ title: `Resume ${PLATG(p)} early?`, text: 'The rest period was set after a warning from the site (a captcha or a limit). Resuming early raises the chance of another block. The halved daily cap stays for its 7 days.', ok: 'Resume now' })) return;
  b.classList.add('busy');
  try {
    await post(`/api/health/${encodeURIComponent(p)}/resume`, all ? { all: true, note: 'resumed on the dashboard' } : {});
    toast(all ? `${PLATG(p)} resumed` : `Thanks. ${PLATG(p)} is back in the apply session.`);
    await loadHealth(); healthStrip(); renderPlatforms();
  } catch (ex) { showError(ex); } finally { b.classList.remove('busy'); }
});

// ---------- job quality: chips on rows, a Checks section in the drawer ----------
function postedLine(j) {
  if (j.posted_hours == null) return '';
  const h = j.posted_hours, age = h < 1 ? 'posted under an hour ago' : h < 48 ? `posted ${Math.round(h)} h ago` : `posted ${Math.round(h / 24)} days ago`;
  const by = j.apply_by ? parseTs(j.apply_by) : null, late = by && by < new Date();
  const soon = by && !late && by - Date.now() < 12 * 3600e3;
  return `<span class="tg-age${late ? ' late' : soon ? ' soon' : ''}">${esc(age)}${by ? ` · ${late ? 'apply-by passed' : 'apply by ' + esc(by.toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' }))}` : ''}</span>`;
}
function qualityChips(j) {
  const out = [];
  if (j.risk === 'high' || j.risk === 'medium') {
    const flags = typeof j.risk_flags === 'string' ? safeJson(j.risk_flags) : j.risk_flags;
    const t = Array.isArray(flags) && flags.length ? flags.map(f => cap1(f.text)).join('. ') : 'Signs this posting may not be genuine';
    out.push(`<span class="qchip ${j.risk === 'high' ? 'bad' : 'attn'}" data-tip="${esc(t)}" tabindex="0">${ic('alert', 's')}${j.risk === 'high' ? 'Likely scam' : 'Check this posting'}</span>`);
  }
  if (j.eligibility === 'unknown' || j.eligibility === 'fail') {
    const kos = typeof j.knockouts === 'string' ? safeJson(j.knockouts) : j.knockouts;
    const open = Array.isArray(kos) ? kos.filter(k => k.status !== 'met') : [];
    const t = open.length ? open.map(k => cap1(k.requirement)).join('. ') : 'A requirement could not be checked against your answers';
    out.push(`<span class="qchip ${j.eligibility === 'fail' ? 'bad' : 'attn'}" data-tip="${esc(t)}" tabindex="0">${ic('help', 's')}${j.eligibility === 'fail' ? 'Not eligible' : 'Check: ' + esc(open[0] ? open[0].requirement : 'eligibility')}</span>`);
  }
  if (j.nat_status === 'unknown' && !out.some(x => /nation|citizen/i.test(x))) out.push(`<a class="qchip attn" href="#jobs/answers" data-absearch="nationality">${ic('help', 's')}Nationals only? Set your nationality</a>`);
  if (j.salary_check && j.salary_check !== 'ok') out.push(salaryChip(j));
  const h = j.platform && healthOf(j.platform);
  if (h && h.status !== 'ok' && ['tailored', 'queued'].includes(j.status)) out.push(`<span class="qchip ${h.status === 'ramping' ? '' : 'attn'}">${ic(h.status === 'ramping' ? 'trend' : 'pause', 's')}${esc(PLATG(h.platform))}: ${esc(healthText(h)[2].toLowerCase())}</span>`);
  return out.length ? `<span class="qchips">${out.join('')}</span>` : '';
}
const KO_ICON = { met: ['ok', 'check', 'met'], unmet: ['gap', 'x', 'not met'], unknown: ['attn', 'help', 'not known yet'] };
const ROUTE = { employer: 'Company site', regional: 'Regional board', indeed: 'Indeed', board: 'Job board', linkedin: 'LinkedIn' };
async function qualitySection(id) {
  let q; try { q = await api(`/api/job/${encodeURIComponent(id)}/quality`); } catch (ex) { return ''; }
  const flags = q.risk_flags || [], kos = q.knockouts || [], src = (q.sources || []).filter(s => s.job_id !== id || (q.sources || []).length > 1);
  const parts = [];
  if (q.risk === 'high' || q.risk === 'medium' || flags.length) {
    parts.push(`<div class="chk"><p class="chk-h"><span class="qchip ${q.risk === 'high' ? 'bad' : q.risk === 'medium' ? 'attn' : ''}">${ic('alert', 's')}${q.risk === 'high' ? 'High risk' : q.risk === 'medium' ? 'Medium risk' : 'Low risk'}</span>
      <span class="quiet">${q.risk === 'high' ? 'Filtered out. Never pay a fee or move to a chat app for an interview.' : 'Kept in your list. Look at these before you apply.'}</span></p>
      <ul class="flags">${flags.map(f => `<li><b>${esc(cap1(f.text))}</b>${f.evidence ? `<q>${esc(f.evidence)}</q>` : ''}</li>`).join('')}</ul></div>`);
  }
  if (kos.length) {
    parts.push(`<div class="chk"><p class="chk-h"><span class="qchip ${q.eligibility === 'fail' ? 'bad' : q.eligibility === 'unknown' ? 'attn' : 'ok'}">${ic(q.eligibility === 'ok' ? 'checkc' : 'help', 's')}Eligibility: ${q.eligibility === 'ok' ? 'looks fine' : q.eligibility === 'fail' ? 'not eligible' : 'check'}</span></p>
      <ul class="kos">${kos.map(k => { const [c, g, l] = KO_ICON[k.status] || KO_ICON.unknown; return `<li><span class="ko ${c}" aria-hidden="true">${ic(g, 's')}</span>
        <span><b>${esc(cap1(k.requirement))}</b> <span class="sr">${l}</span>${k.strict ? '' : ' <span class="quiet">(nice to have)</span>'}<br><span class="quiet">${esc(k.source_text || '')}${k.why ? ` · ${esc(k.why)}` : ''}</span></span></li>`; }).join('')}</ul></div>`);
  }
  if (q.posted_hours != null) parts.push(`<p class="chk-line">${ic('clock', 's')}${postedLine(q)}<span class="quiet"> (${q.age_basis === 'posted_at' ? 'from the posting date' : 'from when it was found'})</span></p>`);
  if (src.length) {
    parts.push(`<p class="chk-line">${ic('globe', 's')}<span>Also on: ${src.filter(s => s.job_id !== id).map(s => esc(PLAT[s.platform] || s.platform)).join(', ') || '–'}.
      ${web(q.apply_url) ? `Best way to apply: <a href="${esc(web(q.apply_url))}" target="_blank" rel="noopener">${esc(ROUTE[q.apply_route] || 'this link')}${ic('ext', 's')}</a>` : ''}</span></p>`);
  }
  if (q.careers_status) {
    parts.push(`<p class="chk-line">${ic(q.careers_status === 'listed' ? 'checkc' : 'alert', 's')}<span>${q.careers_status === 'listed' ? 'Listed on the company\'s own careers page' : 'Not found on the company\'s own careers page'}${web(q.careers_url) ? ` · <a href="${esc(web(q.careers_url))}" target="_blank" rel="noopener">careers page${ic('ext', 's')}</a>` : ''}</span></p>`);
  }
  return parts.length ? `<section><h3>Checks</h3><div class="checks">${parts.join('')}</div></section>` : '';
}

// ---------- follow-ups ----------
const FU_KIND = { follow_up: 'Follow-up', thank_you: 'Thank-you note', check_in: 'Check-in' };
const FU_CH = { email: 'by email', linkedin: 'on LinkedIn', other: '' };
function fuDue(f) {
  if (f.status === 'done') return `Sent ${f.done_at ? rel(f.done_at, true) : ''}`;
  if (f.status === 'dismissed') return 'Dismissed';
  if (f.is_due) return f.overdue_days > 0 ? `${plural(f.overdue_days, 'day')} overdue` : 'Due today';
  return `Due ${relFuture(f.due_at)}`;
}
function fuCard(f, compact) {
  const run = f.task && ['queued', 'running'].includes(f.task.status), closed = ['done', 'dismissed'].includes(f.status);
  const draft = f.draft ? `<details class="fu-draft"${compact ? '' : ' open'}><summary>View draft</summary><pre class="draft" id="fud-${f.id}">${esc(f.draft)}</pre>
      <div class="row-act"><button class="btn sm" type="button" data-copyd="fud-${f.id}">${ic('copy', 's')}Copy draft</button><span class="quiet">You send it yourself${FU_CH[f.channel] ? ' ' + FU_CH[f.channel] : ''}.</span></div></details>` : '';
  return `<li class="fu${f.is_due && !closed ? ' due' : ''}${closed ? ' closed' : ''}" data-fu="${f.id}">
    <div class="fu-m"><p class="fu-k"><span class="chip ${f.kind === 'thank_you' ? 'ok' : f.is_due && !closed ? 'attn' : ''}">${esc(FU_KIND[f.kind] || f.kind)}</span>
      <span class="fu-when${f.overdue_days > 0 && !closed ? ' late' : ''}">${esc(fuDue(f))}</span></p>
      <button type="button" class="job-t" data-open="${esc(f.job_id)}" data-otab="pipeline" aria-haspopup="dialog">${esc(f.title)}</button>
      <div class="job-m">${esc(f.company || '')}${f.applied_at ? ` · applied ${esc(rel(f.applied_at, true))}` : ''}${f.outcome && f.outcome !== 'no_response' ? ` · ${esc(OUTCOME[f.outcome] || f.outcome)}` : ''}</div>
      ${run ? `<p class="fu-run">${ic('loader', 's spin')}Claude is drafting it. It appears here when ready.</p>` : ''}
      ${f.task?.status === 'failed' ? `<p class="fu-run bad">${ic('alert', 's')}The draft did not finish${f.task.error ? `: ${esc(f.task.error.slice(0, 120))}` : ''}</p>` : ''}
      ${draft}</div>
    ${closed ? '' : `<div class="row-act fu-a">
      ${run ? '' : `<button class="btn sm${f.draft ? '' : ' primary'}" type="button" data-fua="draft" data-id="${f.id}">${ic('sparkles', 's')}${f.draft ? 'Redraft' : 'Draft with Claude'}</button>`}
      <button class="btn sm" type="button" data-fua="done" data-id="${f.id}">${ic('check', 's')}Mark as sent</button>
      <button class="btn sm icon ghost" type="button" data-fua="dismiss" data-id="${f.id}" aria-label="Dismiss this ${esc((FU_KIND[f.kind] || 'follow-up').toLowerCase())}" title="Dismiss">${ic('x', 's')}</button></div>`}</li>`;
}
document.addEventListener('click', e => {
  const b = e.target.closest('[data-copyd]'); if (!b) return;
  const t = document.getElementById(b.dataset.copyd); if (!t) return;
  copy(t.textContent, true); toast('Draft copied. Paste it and send it yourself.');
});
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-fua]'); if (!b) return;
  const id = b.dataset.id, a = b.dataset.fua, li = b.closest('[data-fu]');
  const f = (S.fu?.items || []).concat(S.drFu || []).find(x => String(x.id) === id);
  if (a === 'dismiss' && !await confirmBox({ title: 'Dismiss this follow-up?', text: `No more follow-up reminders for ${f ? f.title : 'this job'}. Nothing is sent either way.`, ok: 'Dismiss' })) return;
  b.classList.add('busy');
  try {
    const r = await post(`/api/followups/${id}/${a}`, {});
    if (a === 'draft') toast(r.already_queued ? 'Already drafting. It appears here when ready.' : 'Claude is drafting it. It appears here when ready; nothing is sent.');
    else if (a === 'done') toast(`Marked as sent.${(r.next || []).length ? ' The next follow-up is planned.' : ''}`);
    else toast('Dismissed');
    if (a !== 'draft' && li && !REDUCED.matches) { li.classList.add('leaving'); await sleep(280); }
    await afterChange();
    if ($('#drawer').open && S.dr) drRefresh();
  } catch (ex) { showError(ex); b.classList.remove('busy'); }
});
async function loadFollowups() {
  S.fu = await api(`/api/followups${S.fuAll ? '?all=1' : ''}`);
  return S.fu;
}
function renderFollowupsTab() {
  const p = $('#jobpanel'), d = S.fu || { items: [] };
  const open = d.items.filter(f => !['done', 'dismissed'].includes(f.status));
  const due = open.filter(f => f.is_due), later = open.filter(f => !f.is_due), closed = d.items.filter(f => ['done', 'dismissed'].includes(f.status));
  const cfg = d.config || {};
  const list = (h, arr, sub) => arr.length ? `<section class="sheet fu-sheet"><header class="sheet-h"><div><h2>${h}</h2>${sub ? `<p class="sub">${sub}</p>` : ''}</div></header><ul class="fulist">${arr.map(f => fuCard(f)).join('')}</ul></section>` : '';
  p.innerHTML = `<div class="fu-intro"><p>${ic('info', 's')}<span>Drafts only. Nothing is ever sent for you: copy a draft, send it from your own email or LinkedIn, then mark it as sent.
      ${cfg.after_days ? ` A follow-up is planned ${cfg.after_days} days after you apply (and ${cfg.second_after_days} days for a second one) when no one has replied.` : ''}</span></p>
      <label class="check"><input type="checkbox" id="fu-all"${S.fuAll ? ' checked' : ''}> <span>Show sent and dismissed</span></label></div>
    ${list('Due now', due, due.length ? `${plural(due.length, 'message')} to send` : '')}
    ${list('Coming up', later, 'Planned by your follow-up rules')}
    ${S.fuAll ? list('Sent and dismissed', closed) : ''}
    ${!open.length && !(S.fuAll && closed.length) ? `<section class="sheet"><div class="empty">${ic('send')}<b>No follow-ups due</b><p>When an application gets no reply for ${cfg.after_days || 7} days, a follow-up shows here for you to draft and send.</p></div></section>` : ''}`;
  $('#fu-all').addEventListener('change', async e => { S.fuAll = e.target.checked; await loadFollowups().catch(showError); renderFollowupsTab(); });
}
function renderDueCard() {
  const el = $('#fu-card'); if (!el) return;
  const due = (S.fu?.items || []).filter(f => f.is_due && !['done', 'dismissed'].includes(f.status));
  el.hidden = !due.length;
  if (!due.length) return;
  $('#fu-sub').textContent = `${plural(due.length, 'message')} to send. Drafts only; you send them.`;
  $('#fu-due').innerHTML = due.slice(0, 3).map(f => fuCard(f, true)).join('');
  $('#fu-more').innerHTML = `All follow-ups${due.length > 3 ? ` (${due.length})` : ''} ${ic('chev', 's')}`;
}

// ---------- interview pipeline board ----------
S.pipeQ = ''; S.prep = {};
const ghostKept = () => { try { return new Set(JSON.parse(localStorage.getItem('jh-ghost-keep') || '[]')); } catch (e) { return new Set(); } };
async function loadPipeline() {
  try {
    const q = S.pipeQ ? '?q=' + encodeURIComponent(S.pipeQ) : '';
    const [d] = await Promise.all([api('/api/pipeline' + q), loadStats().catch(() => {})]);
    S.pipe = d;
    d.columns.forEach(c => c.jobs.forEach(j => JOBS.set(j.id, { ...JOBS.get(j.id), ...j, fit_score: j.fit })));
    renderBoard();
    badges();
    // prep pack status for jobs in an interview stage
    const iv = d.columns.filter(c => ['interview', 'final'].includes(c.stage)).flatMap(c => c.jobs);
    await Promise.all(iv.map(j => ivpLoad(j.id).catch(() => {})));
    iv.forEach(j => { const el = $(`.pcard[data-id="${CSS.escape(j.id)}"] .pc-prep`); if (el) el.outerHTML = prepChip(j.id); });
  } catch (ex) { showError(ex); }
}
function pcard(j, closed) {
  const kept = ghostKept().has(j.id), ghost = j.suggest_ghosted && !kept;
  const late = isPast(j.next_step_at);
  return `<li class="pcard${ghost ? ' ghosty' : ''}" draggable="true" data-id="${esc(j.id)}" data-stage="${esc(j.stage)}" tabindex="-1"
      aria-label="${esc(j.title)} at ${esc(j.company)}, ${esc(stageL(j.stage))}, ${plural(j.days_in_stage || 0, 'day')} in this stage">
    <div class="pc-h">${mono(j.company)}<div class="pc-t">${jobTitle({ id: j.id, title: j.title }).replace('data-open=', 'data-otab="pipeline" data-open=')}
      <div class="job-m">${esc(j.company)} · ${esc(PLAT[j.platform] || j.platform)}</div></div>
      <span class="grip" aria-hidden="true" title="Drag to another column">${ic('grip', 's')}</span></div>
    <p class="pc-meta"><span>${j.days_in_stage != null ? plural(j.days_in_stage, 'day') + ' here' : ''}</span>${j.interviews_count ? `<span>${plural(j.interviews_count, 'interview')}</span>` : ''}${j.fit != null ? `<span>fit ${j.fit}</span>` : ''}</p>
    ${j.next_step || j.next_step_at ? `<p class="pc-next${late && !closed ? ' late' : ''}">${ic('clock', 's')}<span>${esc(j.next_step || 'Next step')}${j.next_step_at ? `<b>${esc(fmtWhen(j.next_step_at))}</b>` : ''}${j.contact ? `<span class="quiet">${esc(j.contact)}</span>` : ''}</span></p>` : ''}
    ${['interview', 'final'].includes(j.stage) ? prepChip(j.id) : ''}
    ${ghost ? `<div class="pc-ghost"><p>${ic('clock', 's')}No reply in ${S.pipe?.ghost_after_days || 30} days: mark as ghosted?</p>
      <div class="row-act"><button class="btn sm" type="button" data-ghost="${esc(j.id)}">Mark as ghosted</button><button class="btn sm ghost" type="button" data-keep="${esc(j.id)}">Keep waiting</button></div></div>` : ''}
    <div class="pc-f"><button class="btn sm" type="button" data-moveto="${esc(j.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="Move ${esc(j.title)} to another stage">${ic('arrow', 's')}Move to…</button></div></li>`;
}
function pcol(c, closed) {
  const empty = closed ? 'Nothing here' : { applied: 'Applications waiting for a reply', screening: 'Recruiter calls, assessments', interview: 'Move a job here when you get an interview',
    final: 'Last round', offer: 'Offers to decide on', accepted: 'Your yes' }[c.stage] || 'Nothing here';
  return `<section class="pcol" data-stage="${c.stage}" aria-labelledby="pc-${c.stage}">
    <header><h2 id="pc-${c.stage}">${esc(stageL(c.stage))}</h2><span class="n num">${c.count}</span></header>
    <ol class="pcards" aria-labelledby="pc-${c.stage}">${c.jobs.map(j => pcard(j, closed)).join('') || `<li class="pempty">${esc(empty)}</li>`}</ol></section>`;
}
function renderBoard() {
  const d = S.pipe, el = $('#board'); if (!d || !el) return;
  const open = d.columns.filter(c => !c.closed), closed = d.columns.filter(c => c.closed);
  const nClosed = closed.reduce((a, c) => a + c.count, 0);
  $('#pipe-sub').textContent = d.total ? `${d.active} active, ${nClosed} closed. Move jobs by hand as replies come in: drag a card, or use Move to.` : S.pipeQ ? `No application matches “${S.pipeQ}”. Try another search.` : 'Applied jobs land here. Move them by hand as replies come in.';
  $('#pipe-tools').innerHTML = exportBtn('pipeline', { q: S.pipeQ });
  el.innerHTML = `<div class="board">${open.map(c => pcol(c)).join('')}</div>
    <details class="closed-g"${S.closedOpen ? ' open' : ''}><summary>${ic('chev', 's')}<b>Closed</b><span class="num">${nClosed}</span><span class="quiet">${closed.map(c => `${esc(stageL(c.stage))} ${c.count}`).join(' · ')}</span></summary>
      <div class="board closed">${closed.map(c => pcol(c, true)).join('')}</div></details>`;
  $('.closed-g', el).addEventListener('toggle', e => { S.closedOpen = e.target.open; });
  if (S.pipeFocus) { const c = $(`.pcard[data-id="${CSS.escape(S.pipeFocus)}"]`); S.pipeFocus = null; if (c) { c.focus({ preventScroll: true }); c.scrollIntoView({ block: 'nearest' }); c.classList.add('flash'); } }
}
$('#pipeq')?.addEventListener('input', debounce(e => { S.pipeQ = e.target.value.trim(); loadPipeline(); }, 250));
function stageItems(id, cur, run) {
  return [...STAGES, ...CLOSED_ST].filter(s => s !== cur).map(s => ({ icon: CLOSED_ST.includes(s) ? 'ban' : 'arrow', label: (CLOSED_ST.includes(s) ? 'Closed: ' : '') + stageL(s), run: () => run(s) }));
}
async function moveStage(id, to, opt = {}) {
  const j = JOBS.get(id) || {}, from = opt.from || j.stage;
  if (to === from) return;
  // optimistic: the card moves at once
  const card = $(`.pcard[data-id="${CSS.escape(id)}"]`), list = $(`.pcol[data-stage="${to}"] .pcards`);
  if (card && list) { $('.pempty', list)?.remove(); list.prepend(card); card.dataset.stage = to; if (CLOSED_ST.includes(to)) { S.closedOpen = true; card.closest('details')?.setAttribute('open', ''); } }
  try {
    const r = await post(`/api/job/${encodeURIComponent(id)}/stage`, { stage: to, ...(opt.note ? { note: opt.note } : {}) });
    JOBS.set(id, { ...j, stage: to });
    const prep = ['interview', 'final'].includes(to) && !ivpCount(S.prep[id]).n ? ' Use “Prepare for interview” when you are ready.' : '';
    if (!opt.undo) toast(`Moved ${j.title || 'the job'} to ${stageL(to)}.${prep}`, { action: 'Undo', onAction: () => moveStage(id, from, { undo: true, from: to }).then(ok => ok && toast(`Back in ${stageL(from)}`)) });
    S.pipeFocus = id;
    await afterChange();
    if ($('#drawer').open && S.dr?.id === id) drRefresh();
    return true;
  } catch (ex) { showError(ex); afterChange(); return false; }
}
document.addEventListener('click', e => {
  const m = e.target.closest('[data-moveto]');
  if (m) { const id = m.dataset.moveto, j = JOBS.get(id); return menu(m, stageItems(id, j?.stage, s => moveStage(id, s))); }
  const g = e.target.closest('[data-ghost]');
  if (g) return moveStage(g.dataset.ghost, 'ghosted', { note: 'no reply (suggested on the dashboard)' });
  const k = e.target.closest('[data-keep]');
  if (k) { const s = ghostKept(); s.add(k.dataset.keep); localStorage.setItem('jh-ghost-keep', JSON.stringify([...s])); renderBoard(); if ($('#drawer').open) drRefresh(); toast('Kept waiting. You can still move it any time.'); return; }
  const p = e.target.closest('[data-prep]');
  if (p) buildPrep(p.dataset.prep, p);
});
async function buildPrep(id, btn, force) {
  btn?.classList.add('busy');
  try {
    const r = await post(`/api/job/${encodeURIComponent(id)}/interview`, force ? { force: true } : {});
    toast(r.queued === false ? `Prep pack is ${r.status || 'already there'}` : 'Building the prep pack. It takes a few minutes; it appears here when ready.');
    S.prep[id] = { ...(S.prep[id] || {}), status: r.queued === false ? (r.status || 'ready') : 'queued' };
    await afterChange(); if ($('#drawer').open && S.dr?.id === id) drRefresh();
  } catch (ex) { showError(ex); } finally { btn?.classList.remove('busy'); }
}
// drag and drop between columns (keyboard users have Move to…)
document.addEventListener('dragstart', e => {
  const c = e.target.closest?.('.pcard'); if (!c) return;
  S.dragging = c.dataset.id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', c.dataset.id);
  requestAnimationFrame(() => c.classList.add('dragging'));
});
document.addEventListener('dragend', e => { e.target.closest?.('.pcard')?.classList.remove('dragging'); $$('.pcol.over').forEach(x => x.classList.remove('over')); S.dragging = null; });
document.addEventListener('dragover', e => {
  const col = S.dragging && e.target.closest?.('.pcol'); if (!col) return;
  e.preventDefault(); e.dataTransfer.dropEffect = 'move';
  $$('.pcol.over').forEach(x => x !== col && x.classList.remove('over')); col.classList.add('over');
});
document.addEventListener('drop', e => {
  const col = S.dragging && e.target.closest?.('.pcol'); if (!col) return;
  e.preventDefault(); col.classList.remove('over');
  const id = S.dragging; S.dragging = null;
  const j = JOBS.get(id); if (j && j.stage !== col.dataset.stage) moveStage(id, col.dataset.stage);
});

// ---------- salary check ----------
const SAL = { below_floor: ['bad', 'Below your floor'], near_floor: ['attn', 'Near your floor'], ok: ['good', 'Pay meets your floor'], above_market: ['act', 'Above market: check it'] };
function salaryChip(j) {
  const s = SAL[j.salary_check]; if (!s) return '';
  return `<span class="qchip ${s[0]}"${j.salary_note ? ` data-tip="${esc(j.salary_note)}" tabindex="0"` : ''}>${ic('gauge', 's')}${s[1]}</span>`;
}

// ---------- job detail drawer: Details, Pipeline, Receipt, People ----------
async function openJob(id, opts = {}) {
  const d = $('#drawer');
  d.innerHTML = `<div class="dr-h"><div style="flex:1"><span class="skel" style="width:60%;height:20px"></span><span class="skel" style="width:40%;margin-top:10px"></span></div>
    <button class="icon-btn" type="button" data-close aria-label="Close">${ic('x', 'l')}</button></div><div class="dr-b"><span class="skel"></span><span class="skel" style="width:80%"></span></div>`;
  if (!d.open) d.showModal();
  try {
    const j = await api(`/api/job/${encodeURIComponent(id)}`); JOBS.set(j.id, { ...JOBS.get(j.id), ...j });
    const tabs = drTabs(j);
    S.dr = { id: j.id, j, tab: tabs.some(t => t.k === opts.tab) ? opts.tab : 'details' };
    renderDrawer(j);
  } catch (ex) { showError(ex); d.close(); }
}
async function drRefresh() {
  if (!S.dr) return;
  try { const j = await api(`/api/job/${encodeURIComponent(S.dr.id)}`); JOBS.set(j.id, { ...JOBS.get(j.id), ...j }); S.dr.j = j; renderDrawer(j, true); } catch (ex) { showError(ex); }
}
const inPipe = j => j.status === 'applied' || !!j.stage;
function drTabs(j) {
  const t = [{ k: 'details', l: 'Details' }];
  if (inPipe(j)) t.push({ k: 'pipeline', l: 'Pipeline' });
  if (['interview', 'final', 'offer'].includes(j.stage) || ivpCount(S.prep[j.id]).n || S.dr?.tab === 'prep') t.push({ k: 'prep', l: 'Interview prep' });
  if (j.status === 'applied') t.push({ k: 'receipt', l: 'Receipt' });
  if (!['filtered_out', 'duplicate', 'low_fit'].includes(j.status)) t.push({ k: 'people', l: 'People' });
  return t;
}
function renderDrawer(j, keepScroll) {
  const d = $('#drawer'), tabs = drTabs(j);
  if (!S.dr || S.dr.id !== j.id) S.dr = { id: j.id, j, tab: 'details' };
  S.dr.j = j;
  if (!tabs.some(t => t.k === S.dr.tab)) S.dr.tab = 'details';
  const scroll = keepScroll ? $('.dr-b', d)?.scrollTop : 0;
  const foot = [];
  if (['tailored', 'queued'].includes(j.status) && !web(j.url)) foot.push(`<button class="btn primary lg" type="button" data-act="done_by_me" data-id="${esc(j.id)}">${ic('usercheck', 's')}I applied myself</button>`);
  else if (j.status === 'tailored') foot.push(`<button class="btn primary lg" type="button" data-act="approve" data-id="${esc(j.id)}">${ic('check', 's')}Approve for next session</button>`);
  if (j.status === 'queued') foot.push(`<button class="btn lg" type="button" data-act="restore" data-id="${esc(j.id)}">${ic('undo', 's')}Remove approval</button>`);
  if (j.status === 'needs_you') foot.push(`<button class="btn primary lg" type="button" data-act="done_by_me" data-id="${esc(j.id)}">${ic('usercheck', 's')}I applied myself</button>`);
  if (['skipped', 'failed'].includes(j.status)) foot.push(`<button class="btn primary lg" type="button" data-act="restore" data-id="${esc(j.id)}">${ic('undo', 's')}Restore</button>`);
  if (j.status === 'applied' && !j.stage && S.dr.tab !== 'pipeline') foot.push(`<button class="btn lg" type="button" data-drtab="pipeline">${ic('pipeline', 's')}Track in pipeline</button>`);
  if (j.resume_url) foot.push(`<a class="btn lg" href="${esc(j.resume_url)}" target="_blank" rel="noopener">${ic('file', 's')}Resume PDF</a>`);
  if (web(j.url)) foot.push(`<a class="btn lg" href="${esc(web(j.url))}" target="_blank" rel="noopener">${ic('ext', 's')}Open posting</a>`);
  const canSkip = ['tailored', 'queued', 'needs_you', 'shortlisted', 'maybe'].includes(j.status), canBan = !['applied', 'filtered_out'].includes(j.status);
  if (canSkip || canBan) foot.push(`<button class="btn lg icon ghost" type="button" data-drmore="${esc(j.id)}" aria-haspopup="menu" aria-expanded="false" aria-label="More actions" title="More">${ic('more')}</button>`);
  const st = j.stage || (j.status === 'applied' ? 'applied' : null);
  const h = healthOf(j.platform);
  d.innerHTML = `<div class="dr-h">${mono(j.company)}<div style="min-width:0"><h2 id="dr-title">${esc(j.title)}</h2><p class="job-m">${jobMeta(j)}</p>
      <div class="job-tags"><span class="st ${stTone(j.status)}">${esc(STATUS[j.status] || j.status)}</span>${st && j.status === 'applied' ? `<span class="st ${STAGE_TONE[st] || ''}">${esc(stageL(st))}</span>` : j.outcome ? `<span class="st ${outTone(j.outcome)}">${esc(OUTCOME[j.outcome])}</span>` : ''}
      <span class="chip">${esc(PLAT[j.platform] || j.platform)}</span>${j.salary_text ? `<span class="chip">${esc(j.salary_text)}</span>` : ''}${salaryChip(j)}
      ${h && h.status !== 'ok' && ['tailored', 'queued', 'needs_you'].includes(j.status) ? healthBadge(h) : ''}</div></div>
      <button class="icon-btn" type="button" data-close aria-label="Close details">${ic('x', 'l')}</button></div>
    ${tabs.length > 1 ? `<div class="dr-tabs"><div class="tabs" role="tablist" aria-label="Job detail">${tabs.map(t => `<button class="tab" role="tab" id="drt-${t.k}" aria-controls="dr-panel" aria-selected="${t.k === S.dr.tab}" tabindex="${t.k === S.dr.tab ? 0 : -1}" data-drtab="${t.k}">${esc(t.l)}</button>`).join('')}</div></div>` : ''}
    <div class="dr-b" id="dr-panel" role="tabpanel" aria-labelledby="drt-${S.dr.tab}">${drPanelHtml(j)}</div>
    ${foot.length ? `<div class="dr-f">${foot.join('')}</div>` : ''}`;
  wireDrawer(j);
  drLoadAsync(j);
  if (keepScroll) $('.dr-b', d).scrollTop = scroll;
  else if (!d.contains(document.activeElement) || document.activeElement === d) $('[data-close]', d).focus();
}
document.addEventListener('click', e => {
  const t = e.target.closest('[data-drtab]'); if (!t || !S.dr) return;
  S.dr.tab = t.dataset.drtab; renderDrawer(S.dr.j);
  $(`#drt-${S.dr.tab}`)?.focus();
});
function drPanelHtml(j) {
  const tab = S.dr.tab;
  if (tab === 'pipeline') return `<div id="dr-pipe"><span class="skel"></span><span class="skel" style="width:70%"></span></div>`;
  if (tab === 'receipt') return `<div id="dr-rcpt"><span class="skel"></span><span class="skel" style="width:70%"></span></div>`;
  if (tab === 'prep') return `<div id="dr-ivp"><span class="skel"></span><span class="skel" style="width:70%"></span></div>`;
  if (tab === 'people') return `<div id="dr-people"><span class="skel"></span><span class="skel" style="width:70%"></span></div>`;
  return detailsHtml(j);
}
function blockedHtml(a) {
  if (!a || !a.blocked) return '';
  const issues = a.hidden_text?.issues || [];
  return `<div class="err blocked" role="alert"><b>${ic('ban', 's')} Blocked: this resume has hidden text</b><span>${esc(a.blocked)}</span>
    ${issues.length ? `<ul class="bul">${issues.slice(0, 5).map(i => `<li>${esc(cap1(String(i.kind).replace(/_/g, ' ')))}${i.page ? `, page ${i.page}` : ''}${i.sample ? `: “${esc(i.sample)}”` : ''}</li>`).join('')}</ul>` : ''}
    ${(a.ai_instructions || []).length ? `<span>Instructions aimed at AI screeners: ${a.ai_instructions.map(x => `“${esc(x)}”`).join(', ')}</span>` : ''}
    ${a.coverage_ignoring_hidden_text != null ? `<span>Coverage if the hidden text is removed: <b>${a.coverage_ignoring_hidden_text}</b></span>` : ''}</div>`;
}
function detailsHtml(j) {
  const fr = j.fit_reasons || {}, ats = j.ats || {}, after = ats.after || {}, before = ats.before || {};
  const terms = after.terms || [];
  const glyph = t => t.status === 'present' ? ['ok', 'check', 'found'] : t.status === 'synonym' ? ['syn', 'syn', 'found as a synonym'] : ['gap', 'x', 'missing'];
  const explain = after.explain || COVERAGE_EXPLAIN;
  return `${j.status_reason && ['needs_you', 'failed', 'filtered_out', 'skipped'].includes(j.status) ? `<p class="${j.status === 'skipped' ? 'note' : 'warn'}">${ic(j.status === 'skipped' ? 'info' : 'alert', 's')}<span>${esc(reasonText(j.status_reason))}</span></p>` : ''}
    ${j.status === 'applied' ? `<div class="form-row"><div class="field"><label for="dr-out">Outcome</label><span class="oc ${outTone(j.outcome || 'no_response')}"><select class="select" id="dr-out" data-outcome="${esc(j.id)}">${Object.entries(OUTCOME).map(([k, v]) => `<option value="${k}" ${k === (j.outcome || 'no_response') ? 'selected' : ''}>${v}</option>`).join('')}</select></span></div>
      <div class="field"><label for="dr-stage">Pipeline stage</label>${stageSelect(j, 'dr-stage')}</div></div>` : ''}
    <div class="kv"><div><span>Fit</span><b>${n0(j.fit_score)}</b></div><div><span>Coverage, base</span><b>${n0(j.ats_before ?? before.score)}</b></div><div><span>Coverage, tailored ${infoTip(explain, 'What is requirement coverage?')}</span><b>${after.blocked ? 'Blocked' : n0(j.ats_after ?? after.score)}</b></div></div>
    ${blockedHtml(after)}
    <div id="dr-checks"></div>
    ${j.resume_url ? `<section><div class="h-row"><h3>Tailored resume</h3><a class="linkish" href="${esc(j.resume_url)}" target="_blank" rel="noopener">Open full</a></div>
      <iframe class="pdf dr-pdf" src="${esc(j.resume_url)}#view=FitH&toolbar=0" title="Tailored resume for ${esc(j.title)}" loading="lazy"></iframe></section>` : ''}
    ${fr.why || fr.must_haves_met || fr.gaps ? `<section><h3>Why it fits</h3>${fr.why ? `<p class="notes">${esc(fr.why)}</p>` : ''}
      ${(fr.must_haves_met || []).length ? `<p class="quiet" style="margin:10px 0 6px">Must-haves you meet</p><div class="chips">${fr.must_haves_met.map(x => `<span class="chip ok">${ic('check', 's')}${esc(x)}</span>`).join('')}</div>` : ''}
      ${(fr.gaps || []).length ? `<p class="quiet" style="margin:10px 0 6px">Gaps</p><div class="chips">${fr.gaps.map(x => `<span class="chip gap">${ic('x', 's')}${esc(x)}</span>`).join('')}</div>` : ''}</section>` : ''}
    ${terms.length ? `<section><h3>Requirement coverage of the tailored resume ${infoTip(explain, 'What is requirement coverage?')}</h3><div class="chips">${terms.map(t => { const [c, g, l] = glyph(t); return `<span class="chip ${c}" title="${esc(t.tier)} term, ${l}">${g === 'syn' ? '<span class="glyph" aria-hidden="true">≈</span>' : ic(g, 's')}${esc(t.term)}<span class="sr">, ${l}</span></span>`; }).join('')}</div>
      <p class="quiet" style="margin-top:8px">${ic('check', 's')} found, <span class="glyph">≈</span> found as a synonym, ${ic('x', 's')} missing. ${after.parse_ok === false ? 'Parse check: problems found.' : 'Parse check: name, contact details and headings read cleanly.'}</p></section>` : ''}
    ${(j.questions || []).length ? `<section><h3>Questions on this application</h3><ul class="tl">${j.questions.map(q => `<li><span class="quiet">${q.confirmed ? 'Answered' : 'Open'}</span><span>${esc(q.question)}${q.answer ? `<br><span class="muted">${esc(q.answer)}</span>` : ''}</span></li>`).join('')}</ul></section>` : ''}
    ${j.description ? `<section><h3>Job description</h3><div class="desc clamp" id="dr-desc">${esc(j.description)}</div><button class="linkish" type="button" id="dr-more" style="margin-top:6px">Show all</button></section>` : ''}
    ${(j.events || []).length ? `<section><div class="h-row"><h3>Timeline</h3>${exportBtn('activity', { job: j.id })}</div><ol class="tl">${jobEvents(j).slice().reverse().map(e => { const [, , t] = describe(e, true); return `<li>${when(e.ts)}<span>${t}</span></li>`; }).join('')}</ol></section>` : ''}`;
}
const jobEvents = j => collapseStage(withPrev(j.events.map((e, i) => ({ ...e, id: e.id ?? i, job_id: j.id, detail: typeof e.detail === 'string' ? safeJson(e.detail) : e.detail }))));
function stageSelect(j, id) {
  const cur = j.stage || 'applied';
  return `<select class="select" id="${id}" data-stagesel="${esc(j.id)}">${[...STAGES, ...CLOSED_ST].map(s => `<option value="${s}"${s === cur ? ' selected' : ''}>${CLOSED_ST.includes(s) ? 'Closed: ' : ''}${esc(stageL(s))}</option>`).join('')}</select>`;
}
document.addEventListener('change', e => {
  const s = e.target.closest('select[data-stagesel]'); if (!s) return;
  const id = s.dataset.stagesel, j = JOBS.get(id) || {};
  moveStage(id, s.value, { from: j.stage || 'applied' });
});
function wireDrawer(j) {
  const d = $('#drawer');
  $('#dr-more')?.addEventListener('click', e => { $('#dr-desc').classList.toggle('clamp'); e.target.textContent = $('#dr-desc').classList.contains('clamp') ? 'Show all' : 'Show less'; });
  $('[data-drmore]', d)?.addEventListener('click', e => {
    const canSkip = ['tailored', 'queued', 'needs_you', 'shortlisted', 'maybe'].includes(j.status), canBan = !['applied', 'filtered_out'].includes(j.status);
    const items = [];
    if (canSkip) items.push({ icon: 'skip', label: 'Skip this job', run: () => { d.close(); act(j.id, 'skip'); } });
    if (canBan) items.push({ icon: 'ban', label: `Never apply to ${j.company}`, danger: true, run: () => neverCompany(j.id) });
    menu(e.currentTarget, items);
  });
}
async function drLoadAsync(j) {
  const tab = S.dr.tab, id = j.id, still = () => S.dr && S.dr.id === id && S.dr.tab === tab && $('#drawer').open;
  if (tab === 'details') {
    const [q, nat] = await Promise.all([qualitySection(id), natSection(j)]);
    if (still() && $('#dr-checks')) $('#dr-checks').outerHTML = mergeChecks(q, nat);
  }
  if (tab === 'pipeline') { const h = await pipelinePanel(j); if (still()) $('#dr-pipe').innerHTML = h; }
  if (tab === 'receipt') { const h = await receiptPanel(j); if (still()) $('#dr-rcpt').innerHTML = h; }
  if (tab === 'people') { const h = await peoplePanel(j); if (still()) $('#dr-people').innerHTML = h; }
  if (tab === 'prep') ivpTab(j);
}
// nationalization: shown next to eligibility; the nationals-only knockout is not repeated
async function natSection(j) {
  if (!j.nat_status || j.nat_status === 'ok') return null;
  try { return await api(`/api/job/${encodeURIComponent(j.id)}/nationalization`); } catch (ex) { return null; }
}
function mergeChecks(qHtml, nat) {
  let h = qHtml || '';
  if (nat && (nat.flags || []).length) {
    // drop the job-quality nationals-only / citizenship rows: the nationalization block says it once, with its source
    h = h.replace(/<li><span class="ko[^]*?<\/li>/g, m => /nationals|citizenship/i.test(m) ? '' : m);
    const tone = nat.nat_status === 'restricted' ? 'bad' : nat.nat_status === 'unknown' || nat.nat_status === 'soft' ? 'attn' : '';
    const label = { restricted: 'Nationals only', unknown: 'May be for nationals only', soft: 'Nationalization quota', eligible: 'You are eligible' }[nat.nat_status] || 'Nationalization';
    const block = `<div class="chk"><p class="chk-h"><span class="qchip ${tone}">${ic('flag', 's')}${esc(label)}</span>
      ${nat.nat_status === 'unknown' ? `<a class="linkish" href="#jobs/answers" data-absearch="nationality">Set your nationality</a>` : ''}</p>
      <ul class="flags">${nat.flags.map(f => `<li><b>${esc(cap1(f.text))}</b>${f.evidence ? `<q>${esc(f.evidence)}</q>` : ''}${f.source || f.as_of ? `<span class="quiet">${f.source ? esc(f.source) : ''}${f.as_of && !String(f.text).includes(f.as_of) ? `${f.source ? ' · ' : ''}as of ${esc(f.as_of)}` : ''}${f.stale ? ' · may be out of date' : ''}</span>` : ''}</li>`).join('')}</ul></div>`;
    h = h ? h.replace('<div class="checks">', '<div class="checks">' + block) : `<section><h3>Checks</h3><div class="checks">${block}</div></section>`;
  }
  return h || '<div id="dr-checks" hidden></div>';
}
document.addEventListener('click', e => { const a = e.target.closest('[data-absearch]'); if (a) { S.abQ = a.dataset.absearch; S.qTab = 'answers'; if ($('#drawer').open) $('#drawer').close(); } });

// Pipeline tab: stage, next step, interviews, prep pack, follow-ups, history
async function pipelinePanel(j) {
  const id = encodeURIComponent(j.id);
  const [iv, prep, fus] = await Promise.all([api(`/api/job/${id}/interviews`).catch(() => null), api(`/api/job/${id}/interview`).catch(() => null),
    api(`/api/followups?all=1&job=${id}`).catch(() => null)]);
  S.drFu = fus?.items || [];
  const pd = ivpNorm(prep); if (pd) { S.ivp[j.id] = pd; S.prep[j.id] = pd; }
  const st = iv?.stage || j.stage || 'applied', since = iv?.stage_at || j.stage_at || j.applied_at;
  const days = since ? Math.max(0, Math.floor((Date.now() - parseTs(since)) / 864e5)) : null;
  const ivs = iv?.interviews || [];
  const ghostDays = S.pipe?.ghost_after_days || 30;
  const ghost = st === 'applied' && !ivs.length && days != null && days >= ghostDays && (j.outcome || 'no_response') === 'no_response' && !ghostKept().has(j.id);
  const ns = splitAt(iv?.next_step_at ?? j.next_step_at);
  const hist = jobEvents(j).filter(e => e.kind === 'stage').reverse();
  const showPrep = ['interview', 'final', 'offer'].includes(st) || ivpCount(pd).n > 0;
  return `<section><div class="stage-row"><div class="field"><label for="dp-stage">Stage</label>${stageSelect({ ...j, stage: st }, 'dp-stage')}</div>
      <p class="quiet">${days != null ? `${plural(days, 'day')} in ${esc(stageL(st))}` : ''}${j.applied_at ? ` · applied ${esc(rel(j.applied_at, true))}` : ''}</p></div>
    ${ghost ? `<div class="note ghost-note">${ic('clock', 's')}<span>No reply in ${ghostDays} days: mark as ghosted? <span class="row-act"><button class="btn sm" type="button" data-ghost="${esc(j.id)}">Mark as ghosted</button><button class="btn sm ghost" type="button" data-keep="${esc(j.id)}">Keep waiting</button></span></span></div>` : ''}</section>
    <section><h3>Next step</h3><form class="nsform" id="ns-form" novalidate>
      <div class="field"><label for="ns-text">What happens next</label><input class="input" id="ns-text" type="text" value="${esc(iv?.next_step ?? j.next_step ?? '')}" placeholder="e.g. Panel interview, send references" autocomplete="off"></div>
      <div class="form-row three"><div class="field"><label for="ns-date">Date</label><input class="input" id="ns-date" type="date" value="${esc(ns.date)}"></div>
        <div class="field"><label for="ns-time">Time <span class="quiet">(optional)</span></label><input class="input" id="ns-time" type="time" value="${esc(ns.time)}"></div>
        <div class="field"><label for="ns-contact">Contact</label><input class="input" id="ns-contact" type="text" value="${esc(iv?.contact ?? j.contact ?? '')}" placeholder="Recruiter or interviewer" autocomplete="off"></div></div>
      <div class="acts"><button class="btn primary" type="submit">${ic('check', 's')}Save next step</button>${(iv?.next_step || iv?.next_step_at || iv?.contact) ? `<button class="btn ghost" type="button" id="ns-clear">Clear</button>` : ''}</div></form></section>
    ${showPrep ? `<section><h3>Interview prep</h3>${ivpSummary(j, pd)}</section>` : ''}
    <section><div class="h-row"><h3>Interviews</h3><span class="quiet">${ivs.length ? plural(ivs.length, 'round') : ''}</span></div>
      <ul class="ivlist">${ivs.map(ivRow).join('') || '<li class="quiet ivempty">No interviews logged yet.</li>'}</ul>
      <details class="add-iv"${ivs.length ? '' : ' open'}><summary class="btn sm">${ic('plus', 's')}Add interview</summary>${ivForm({}, 'new')}</details></section>
    ${S.drFu.length ? `<section><h3>Follow-ups</h3><ul class="fulist in-dr">${S.drFu.map(f => fuCard(f, true)).join('')}</ul></section>` : ''}
    ${hist.length ? `<section><h3>Stage history</h3><ol class="tl">${hist.map(e => `<li>${when(e.ts)}<span>${describe(e, true)[2]}${e.detail?.note ? `<br><span class="muted">${esc(e.detail.note)}</span>` : ''}</span></li>`).join('')}</ol></section>` : ''}`;
}
// truth-check warnings come from Python: show ['A', 'B'] as A, B
const tidyWarn = w => String(w).replace(/\[((?:'[^']*'(?:, )?)+)\]/g, (m, x) => x.replace(/'/g, ''));
function ivpSummary(j, d) {
  const c = ivpCount(d);
  if (ivpLive(d)) return `<div class="prep"><p>${ic('loader', 's spin')}<b>Preparing your interview</b></p><p class="quiet">About 1–2 minutes. You can close this.</p><button class="btn sm" type="button" data-drtab="prep">${ic('eye', 's')}Watch progress</button></div>`;
  if (c.n) return `<div class="prep ready"><p>${ic('checkc', 's')}<b>${c.n} likely questions</b> <span class="quiet">${c.done} of ${c.n} practiced${d.company ? ', with a company brief' : ''}</span></p>
    <div class="row-act"><button class="btn sm primary" type="button" data-drtab="prep">${ic('mic', 's')}Open interview prep</button><button class="btn sm ghost" type="button" data-ivfull="${esc(j.id)}">${ic('expand', 's')}Full screen</button></div></div>`;
  return `<div class="prep"><p class="quiet">${esc(IVP_TIP)}</p>${d?.status === 'failed' ? `<p class="err">The last try did not finish${d.error ? `: ${esc(d.error)}` : ''}.</p>` : ''}
    <div class="row-act"><button class="btn sm primary" type="button" data-ivgo="${esc(j.id)}">${ic('mic', 's')}Prepare for interview</button></div></div>`;
}
function prepBlock(j, p) {
  if (!p) return '<p class="quiet">Prep pack status is not available.</p>';
  const run = ['queued', 'running'].includes(p.status);
  if (p.status === 'ready') return `<div class="prep ready"><p>${ic('checkc', 's')}<b>Ready</b>${p.updated_at ? ` <span class="quiet">updated ${esc(rel(p.updated_at, true))}</span>` : ''}</p>
    <p class="quiet">Company brief, how your experience maps, likely questions, STAR stories from your own bullets, questions to ask, a 30-60-90 outline.</p>
    ${(p.warnings || []).map(w => `<p class="warn">${ic('alert', 's')}<span>${esc(tidyWarn(w))}</span></p>`).join('')}
    <div class="row-act"><a class="btn sm primary" href="${esc(p.html_url)}" target="_blank" rel="noopener">${ic('ext', 's')}Open prep pack</a>
      <button class="btn sm" type="button" id="prep-view">${ic('eye', 's')}View here</button>
      <button class="btn sm ghost" type="button" data-prepforce="${esc(j.id)}">${ic('refresh', 's')}Rebuild</button></div>
    <div id="prep-frame"></div></div>`;
  if (run) return `<div class="prep"><p>${ic('loader', 's spin')}<b>${p.status === 'queued' ? 'Waiting to start' : 'Being prepared'}</b></p><p class="quiet">Claude writes it from the job and your facts file. It takes a few minutes; you can close this.</p></div>`;
  if (p.status === 'failed') return `<div class="prep"><p class="err"><b>The prep pack did not finish</b>${esc(p.task?.error || '')}</p><button class="btn sm" type="button" data-prepforce="${esc(j.id)}">${ic('refresh', 's')}Try again</button></div>`;
  return `<div class="prep"><p class="quiet">A one-page brief for this interview, built only from the job and your facts file.</p><button class="btn sm primary" type="button" data-prepforce="${esc(j.id)}">${ic('sparkles', 's')}Build prep pack</button></div>`;
}
document.addEventListener('click', e => {
  const f = e.target.closest('[data-prepforce]'); if (f) return buildPrep(f.dataset.prepforce, f, true);
  const v = e.target.closest('#prep-view'); if (!v) return;
  const box = $('#prep-frame'), p = S.dr && $('#prep-frame');
  if (box.innerHTML) { box.innerHTML = ''; v.lastChild.textContent = 'View here'; return; }
  const url = $('.prep.ready a.btn', $('#drawer'))?.getAttribute('href');
  box.innerHTML = `<iframe class="pdf" src="${esc(url)}" title="Interview prep pack" sandbox="" loading="lazy"></iframe>`;
  v.lastChild.textContent = 'Hide';
});
function ivRow(i) {
  const tone = i.result === 'passed' ? 'good' : i.result === 'failed' ? 'bad' : i.result === 'cancelled' ? '' : isPast(i.at) ? 'attn' : 'act';
  const res = i.result === 'pending' ? (isPast(i.at) ? 'Awaiting result' : 'Upcoming') : IRES[i.result];
  return `<li class="iv" data-iv="${i.id}"><div class="iv-m"><b>${esc(i.label || `${IKIND[i.kind] || i.kind}`)}</b><span class="st ${tone}">${esc(res)}</span>
      <p class="muted">${esc(fmtWhen(i.at))}${i.with_whom ? ` · ${esc(i.with_whom)}` : ''}</p>${i.notes ? `<p class="quiet">${esc(i.notes)}</p>` : ''}</div>
    <div class="row-act"><button class="btn sm icon ghost" type="button" data-ivedit="${i.id}" aria-label="Edit ${esc(i.label || 'interview')}" title="Edit">${ic('pen', 's')}</button>
      <button class="btn sm icon ghost" type="button" data-ivdel="${i.id}" aria-label="Delete ${esc(i.label || 'interview')}" title="Delete">${ic('x', 's')}</button></div>
    <script type="application/json" class="ivd">${JSON.stringify(i).replace(/</g, '\\u003c')}</script></li>`;
}
function ivForm(i, key) {
  const a = splitAt(i.at), k = esc(key);
  return `<form class="ivform" data-ivf="${k}" novalidate><div class="form-row three">
      <div class="field"><label for="iv-d-${k}">Date</label><input class="input" id="iv-d-${k}" name="date" type="date" value="${esc(a.date)}" required></div>
      <div class="field"><label for="iv-t-${k}">Time <span class="quiet">(optional)</span></label><input class="input" id="iv-t-${k}" name="time" type="time" value="${esc(a.time)}"></div>
      <div class="field"><label for="iv-k-${k}">Kind</label><select class="select" id="iv-k-${k}" name="kind">${Object.entries(IKIND).map(([v, l]) => `<option value="${v}"${v === (i.kind || 'video') ? ' selected' : ''}>${l}</option>`).join('')}</select></div></div>
    <div class="form-row three"><div class="field"><label for="iv-w-${k}">With whom</label><input class="input" id="iv-w-${k}" name="with_whom" type="text" value="${esc(i.with_whom || '')}" autocomplete="off"></div>
      <div class="field"><label for="iv-r-${k}">Round</label><input class="input" id="iv-r-${k}" name="round" type="number" min="1" value="${esc(i.round || '')}" placeholder="Next"></div>
      ${key === 'new' ? '' : `<div class="field"><label for="iv-x-${k}">Result</label><select class="select" id="iv-x-${k}" name="result">${Object.entries(IRES).map(([v, l]) => `<option value="${v}"${v === i.result ? ' selected' : ''}>${l}</option>`).join('')}</select></div>`}</div>
    <div class="field"><label for="iv-n-${k}">Notes</label><textarea class="textarea" id="iv-n-${k}" name="notes" rows="2" style="min-height:64px">${esc(i.notes || '')}</textarea></div>
    <div class="acts"><button class="btn primary" type="submit">${ic('check', 's')}${key === 'new' ? 'Add interview' : 'Save'}</button>${key === 'new' ? '' : '<button class="btn ghost" type="button" data-ivcancel>Cancel</button>'}</div></form>`;
}
document.addEventListener('submit', async e => {
  const f = e.target.closest('#ns-form, [data-ivf]'); if (!f || !S.dr) return;
  e.preventDefault();
  const id = encodeURIComponent(S.dr.id), btn = $('button[type=submit]', f);
  try {
    btn.classList.add('busy');
    if (f.id === 'ns-form') {
      await post(`/api/job/${id}/next-step`, { next_step: $('#ns-text').value.trim(), next_step_at: joinAt($('#ns-date').value, $('#ns-time').value), contact: $('#ns-contact').value.trim() });
      toast('Next step saved');
    } else {
      const v = Object.fromEntries(new FormData(f)); if (!v.date) { need(f.elements.date, 'Pick the interview date'); btn.classList.remove('busy'); return; }
      const body = { at: joinAt(v.date, v.time), kind: v.kind, with_whom: v.with_whom, notes: v.notes, ...(v.round ? { round: +v.round } : {}), ...(v.result ? { result: v.result } : {}) };
      if (f.dataset.ivf === 'new') {
        const r = await post(`/api/job/${id}/interviews`, body);
        const sug = r.suggested_stage && r.suggested_stage !== (S.dr.j.stage || 'applied') ? r.suggested_stage : null;
        toast(`Interview added${sug ? `. Move the job to ${stageL(sug)}?` : ''}`, sug ? { action: `Move to ${stageL(sug)}`, onAction: () => moveStage(S.dr.id, sug) } : {});
      } else { await post(`/api/interviews/${f.dataset.ivf}`, body); toast('Interview updated'); }
    }
    await afterChange(); await drRefresh();
  } catch (ex) { showError(ex); btn.classList.remove('busy'); }
});
document.addEventListener('click', async e => {
  if (e.target.closest('#ns-clear')) {
    try { await post(`/api/job/${encodeURIComponent(S.dr.id)}/next-step`, { next_step: '', next_step_at: '', contact: '' }); toast('Next step cleared'); await afterChange(); drRefresh(); } catch (ex) { showError(ex); }
    return;
  }
  const ed = e.target.closest('[data-ivedit]');
  if (ed) { const li = ed.closest('.iv'), i = JSON.parse($('.ivd', li).textContent); li.innerHTML = ivForm(i, String(i.id)); $('input', li).focus(); return; }
  if (e.target.closest('[data-ivcancel]')) return drRefresh();
  const del = e.target.closest('[data-ivdel]');
  if (del) {
    const i = JSON.parse($('.ivd', del.closest('.iv')).textContent);
    if (!await confirmBox({ title: `Delete ${i.label || 'this interview'}?`, text: 'It is removed from this job\'s interview list. This cannot be undone.', ok: 'Delete interview' })) return;
    try { await post(`/api/interviews/${i.id}/delete`, {}); toast('Interview deleted'); await afterChange(); drRefresh(); } catch (ex) { showError(ex); }
  }
});

// Receipt tab: what was sent
const SRC = { bank: 'Answer bank', learned: 'Saved answer', drafted: 'Drafted', facts: 'Facts file', profile: 'Profile', upload: 'File', other: 'Other' };
async function receiptPanel(j) {
  let r;
  try { r = await api(`/api/receipt/${encodeURIComponent(j.id)}`); }
  catch (ex) { return `<div class="empty">${ic('file')}<b>No receipt for this application</b><p>Receipts are saved when the apply session sends an application: the posting as it was, every field sent, the resume and the confirmation.</p></div>`; }
  const sn = r.job || {}, u = r.urls || {};
  return `<section><div class="h-row"><h3>Application receipt</h3>${exportBtn('receipts', { job: j.id })}</div>
      <p class="rc-st"><span class="st ${r.status === 'complete' ? 'good' : 'act'}">${r.status === 'complete' ? 'Complete' : 'In progress'}</span>
      <span class="muted">${r.applied_at ? `Sent ${esc(abs(r.applied_at))}` : r.started_at ? `Started ${esc(abs(r.started_at))}` : ''}</span></p>
      ${r.confirmation_text ? `<blockquote class="conf">${ic('checkc', 's')}<span>${esc(r.confirmation_text)}</span></blockquote>` : ''}
      <div class="row-act rc-files">${u.resume ? `<a class="btn sm" href="${esc(u.resume)}" target="_blank" rel="noopener">${ic('file', 's')}Resume sent</a>` : ''}
        ${u.cover_letter ? `<a class="btn sm" href="${esc(u.cover_letter)}" target="_blank" rel="noopener">${ic('file', 's')}Cover letter</a>` : ''}
        ${u.screenshot ? `<a class="btn sm" href="${esc(u.screenshot)}" target="_blank" rel="noopener">${ic('eye', 's')}Screenshot</a>` : '<span class="quiet">No screenshot saved</span>'}</div>
      ${u.screenshot ? `<a href="${esc(u.screenshot)}" target="_blank" rel="noopener" class="shot"><img src="${esc(u.screenshot)}" alt="Confirmation screenshot" loading="lazy"></a>` : ''}</section>
    <section><h3>Fields sent <span class="quiet">(${(r.fields || []).length})</span></h3>
      <div class="tbl-wrap"><table class="tbl rc"><thead><tr><th>Field</th><th>Value</th><th>From</th></tr></thead><tbody>${(r.fields || []).map(f => `<tr><td>${esc(f.label)}</td>
        <td class="${f.redacted ? 'muted' : ''}">${f.redacted ? `${ic('ban', 's')} Not stored` : esc(Array.isArray(f.value) ? f.value.join(', ') : f.value ?? '')}</td>
        <td><span class="chip src-${esc(f.source)}">${esc(SRC[f.source] || f.source)}</span></td></tr>`).join('')}</tbody></table></div></section>
    <section><h3>The posting as it was</h3><p class="muted">${esc([sn.title, sn.company, sn.location, sn.salary].filter(Boolean).join(' · '))}</p>
      <p class="quiet">${sn.posted_at ? `Posted ${esc(abs(sn.posted_at))} · ` : ''}${sn.snapshot_at ? `saved ${esc(abs(sn.snapshot_at))}` : ''}</p>
      ${sn.description ? `<div class="desc clamp" id="rc-desc">${esc(sn.description)}</div><button class="linkish" type="button" data-unclamp="rc-desc" style="margin-top:6px">Show all</button>` : ''}</section>`;
}
document.addEventListener('click', e => { const b = e.target.closest('[data-unclamp]'); if (!b) return; const d = document.getElementById(b.dataset.unclamp); d.classList.toggle('clamp'); b.textContent = d.classList.contains('clamp') ? 'Show all' : 'Show less'; });

// People tab: warm paths and outreach drafts (the user sends them)
const REL = { alumni: 'Alumni', ex_colleague: 'Former colleague', hiring_manager: 'Hiring manager', recruiter: 'Recruiter', team_member: 'Team member', other: 'Other' };
async function peoplePanel(j) {
  let w; try { w = await api(`/api/job/${encodeURIComponent(j.id)}/warm-paths`); } catch (ex) { return `<p class="quiet">${esc(ex.message)}</p>`; }
  const run = w.task && ['queued', 'running'].includes(w.task.status);
  const items = w.items || [];
  return `<p class="note">${ic('info', 's')}<span>Drafts only. Nothing is sent or browsed for you: open a search in your own browser, then copy a note and send it yourself.</span></p>
    <section><div class="h-row"><h3>People who could refer you</h3>
      ${run ? `<span class="quiet">${ic('loader', 's spin')} Claude is drafting</span>` : `<button class="btn sm${items.length ? '' : ' primary'}" type="button" data-outreach="${esc(j.id)}">${ic('sparkles', 's')}${items.length ? 'Draft again' : 'Draft outreach'}</button>`}</div>
      ${items.length ? `<ul class="wplist">${items.map(p => `<li class="wp"><div class="wp-h"><b>${esc(p.name)}</b><span class="chip">${esc(REL[p.relation] || p.relation || '')}</span>${p.role ? `<span class="quiet">${esc(p.role)}</span>` : ''}</div>
        ${p.note ? `<p class="muted">${esc(p.note)}</p>` : ''}
        ${web(p.profile_url) ? `<a class="btn sm" href="${esc(web(p.profile_url))}" target="_blank" rel="noopener">${ic('ext', 's')}${/\/search\//.test(p.profile_url) ? 'Open the search' : 'Open profile'}</a>` : ''}
        ${p.connect_note ? `<div class="wp-d"><span class="quiet">Connection note</span><pre class="draft" id="wpn-${p.id}">${esc(p.connect_note)}</pre><button class="btn sm ghost" type="button" data-copyd="wpn-${p.id}">${ic('copy', 's')}Copy note</button></div>` : ''}
        ${p.message ? `<div class="wp-d"><span class="quiet">Message</span><pre class="draft" id="wpm-${p.id}">${esc(p.message)}</pre><button class="btn sm ghost" type="button" data-copyd="wpm-${p.id}">${ic('copy', 's')}Copy message</button></div>` : ''}</li>`).join('')}</ul>`
        : `<div class="empty">${ic('usercheck')}<b>No warm paths yet</b><p>Claude looks at your employers and schools in facts.yaml and builds people searches at ${esc(j.company)}, with a short note for each.</p></div>`}</section>
    ${(w.searches || []).length ? `<section><h3>More people searches</h3><ul class="srch">${w.searches.map(s => `<li><a href="${esc(web(s.url))}" target="_blank" rel="noopener">${esc(s.label)}${ic('ext', 's')}</a></li>`).join('')}</ul>
      ${w.views ? `<p class="quiet">Profile views logged today: ${w.views.today} of ${w.views.day_max}. Keep it light so LinkedIn stays happy.</p>` : ''}</section>` : ''}`;
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-outreach]'); if (!b) return;
  b.classList.add('busy');
  try { const r = await post(`/api/job/${encodeURIComponent(b.dataset.outreach)}/outreach`, {}); toast(r.already_queued ? 'Already drafting' : 'Claude is drafting outreach notes. You send them yourself.'); drRefresh(); }
  catch (ex) { showError(ex); b.classList.remove('busy'); }
});

// ---------- Questions: open questions + answer bank ----------
S.qTab = 'open'; S.abQ = ''; S.abF = 'all';
async function loadAnswerLabels() {
  if (S.ansLabels) return;
  try { S.ansLabels = await api('/api/answers/labels'); } catch (ex) { S.ansLabels = null; }
}
function bankLabel(k) {   // same wording as the answer bank (labels computed in Python), with the old JS fallback
  const L = S.ansLabels; if (!k || !L) return keyLabel(k);
  const [sec, ...rest] = String(k).split('.');
  const head = L.sections?.[sec] || keyLabel(sec);
  if (!rest.length) return head;
  const leaf = L.leaves?.[rest.join('.')] || L.leaves?.[rest[rest.length - 1]] || rest.join(' ').replace(/_/g, ' ');
  return `${head}, ${leaf}`;
}
function renderQuestionsArea() {
  const p = $('#jobpanel');
  const seg = `<div class="qa-bar"><div class="seg" role="group" aria-label="Show"><button type="button" data-qtab="open" aria-pressed="${S.qTab === 'open'}">Open questions <span class="num">${S.questions.length}</span></button>
    <button type="button" data-qtab="answers" aria-pressed="${S.qTab === 'answers'}">Answer bank${S.ans ? ` <span class="num">${abAnswered()}</span>` : ''}</button></div>
    <div class="tools">${S.qTab === 'open' ? exportBtn('questions', { state: 'open' }) : exportBtn('answers')}</div></div><div id="qa-body"></div>`;
  p.innerHTML = seg;
  if (S.qTab === 'answers') return renderBank();
  renderQuestions();
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-qtab]'); if (!b) return;
  location.hash = b.dataset.qtab === 'answers' ? 'jobs/answers' : 'jobs/questions';
});
async function loadBank() { S.ans = await api('/api/answers'); return S.ans; }
// answers that are really there: "Ask me" and empty fields do not count
const abAnswered = () => S.ans.sections.reduce((n, x) => n + x.items.filter(i => !i.is_ask && !i.empty).length, 0) + S.ans.learned.length;
const AB_F = [['all', 'All'], ['answered', 'Answered'], ['ask', 'Ask me each time'], ['learned', 'Saved from forms']];
function abValue(it) {
  if (it.is_ask) return '<span class="chip attn">Ask me each time</span>';
  if (it.empty) return '<span class="quiet">Empty</span>';
  const v = Array.isArray(it.value) ? it.value.join(', ') : typeof it.value === 'boolean' ? (it.value ? 'Yes' : 'No') : String(it.value);
  return `<span class="abv">${esc(v)}</span>`;
}
const abSrc = s => s ? `<span class="chip src-${esc(s.source || s)}">${esc({ you: 'You', form: 'From a form', imported: 'In your file' }[s.source || s] || s.source || s)}</span>` : '';
function renderBank() {
  const b = $('#qa-body'), d = S.ans; if (!b || !d) return;
  const q = S.abQ.toLowerCase(), F = S.abF;
  const match = (...t) => !q || t.join(' ').toLowerCase().includes(q);
  const learned = d.learned.filter(l => (F === 'all' || F === 'learned' || F === 'answered') && match(l.question, l.answer));
  const secs = F === 'learned' ? [] : d.sections.map(s => ({ ...s, items: s.items.filter(it => (F === 'all' || (F === 'ask' ? it.is_ask : !it.is_ask && !it.empty)) && match(it.label, it.key, Array.isArray(it.value) ? it.value.join(' ') : it.value)) })).filter(s => s.items.length);
  const c = d.counts;
  b.innerHTML = `<div class="ab-tools"><div class="chips" role="group" aria-label="Filter answers">${AB_F.map(([k, l]) => `<button type="button" class="chip" aria-pressed="${F === k}" data-abf="${k}">${l} <span class="num">${{ all: c.structured + c.learned, answered: abAnswered(), ask: c.ask, learned: c.learned }[k]}</span></button>`).join('')}</div>
      <label class="search"><span class="sr">Search answers</span>${ic('search')}<input class="input" id="abq" type="search" value="${esc(S.abQ)}" placeholder="Search questions and answers" autocomplete="off"></label>
      <button class="btn primary" type="button" id="ab-add-btn" aria-expanded="${!!S.abAdd}" aria-controls="ab-add">${ic('plus', 's')}Add question</button></div>
    <section class="sheet ab-add" id="ab-add"${S.abAdd ? '' : ' hidden'}><header class="sheet-h"><div><h2>Add a question and its answer</h2><p class="sub">For questions you were asked on a call or a form outside the plugin. It is reused on future forms, even when worded differently.</p></div></header>
      <form class="form" id="ab-form" novalidate><div class="field"><label for="ab-q">Question</label><input class="input" id="ab-q" type="text" autocomplete="off" placeholder="e.g. Are you open to travel?" value="${esc(S.abDraft?.q || '')}"></div>
        <div class="field"><label for="ab-a">Answer</label><textarea class="textarea" id="ab-a" rows="3" style="min-height:80px">${esc(S.abDraft?.a || '')}</textarea></div>
        <div class="field"><label for="ab-o">Options <span class="quiet">(optional)</span></label><input class="input" id="ab-o" type="text" autocomplete="off" placeholder="Comma-separated, e.g. Yes, No" value="${esc(S.abDraft?.o || '')}"><span class="hint">Only when the form offers fixed choices.</span></div>
        <div id="ab-dup"></div><div class="form-foot"><button class="btn primary" type="submit">${ic('check', 's')}Save to answer bank</button><button class="btn ghost" type="button" id="ab-cancel">Cancel</button></div></form></section>
    ${learned.length ? `<section class="sheet ab-sec" aria-labelledby="ab-learned"><header class="sheet-h"><div><h2 id="ab-learned">Saved from forms and by you</h2><p class="sub">Answers to questions forms asked. Used whenever a question means the same.</p></div></header>
      <ul class="ablist">${learned.map(l => abLearnedRow(l)).join('')}</ul></section>` : ''}
    ${secs.map(s => `<section class="sheet ab-sec" aria-labelledby="abs-${esc(s.key)}"><header class="sheet-h"><div><h2 id="abs-${esc(s.key)}">${esc(s.label)}</h2><p class="sub">${s.items.filter(i => i.is_ask).length ? `${s.items.filter(i => i.is_ask).length} asked each time` : 'All answered'}</p></div></header>
      <ul class="ablist">${s.items.map(it => abRow(it)).join('')}</ul></section>`).join('')}
    ${!learned.length && !secs.length ? `<section class="sheet"><div class="empty">${ic('search')}<b>No answers match</b><p>Try another search or filter.</p></div></section>` : ''}`;
  $('#abq').addEventListener('input', debounce(e => { S.abQ = e.target.value.trim(); const pos = e.target.selectionStart; renderBank(); const n = $('#abq'); n.focus(); n.setSelectionRange(pos, pos); }, 200));
  if (S.abFocus) { const f = $(S.abFocus); S.abFocus = null; f?.focus(); }
}
function abRow(it) {
  const k = esc(it.key), editing = S.abEdit === it.key;
  return `<li class="abrow${editing ? ' editing' : ''}" data-abk="${k}"><div class="ab-l"><b>${esc(it.label)}</b>${it.hint ? `<span class="quiet">${esc(it.hint)}</span>` : ''}</div>
    ${editing ? abEditor(it.key, it.value, it.type, it.is_ask) : `<div class="ab-v">${abValue(it)}${abSrc(it.source)}</div>
    <div class="row-act"><button class="btn sm icon ghost" type="button" data-abedit="${k}" aria-label="Edit ${esc(it.label)}" title="Edit">${ic('pen', 's')}</button>
      ${!it.is_ask && !it.empty ? `<button class="btn sm icon ghost" type="button" data-abclear="${k}" aria-label="Clear ${esc(it.label)}: ask me each time" title="Clear (ask me each time)">${ic('undo', 's')}</button>` : ''}</div>`}</li>`;
}
function abLearnedRow(l) {
  const n = esc(l.norm), editing = S.abEdit === 'n:' + l.norm;
  return `<li class="abrow${editing ? ' editing' : ''}" data-abn="${n}"><div class="ab-l"><b>${esc(l.question)}</b><span class="quiet">${l.uses ? `Matched ${plural(l.uses, 'form question')}` : 'Not used yet'}${l.updated_at ? ` · updated ${esc(rel(l.updated_at, true))}` : ''}</span></div>
    ${editing ? abEditor('n:' + l.norm, l.answer, (l.answer || '').length > 80 ? 'long_text' : 'text', false, l.options) : `<div class="ab-v"><span class="abv">${esc(l.answer)}</span>${l.options ? `<span class="quiet">of ${esc(l.options.join(' / '))}</span>` : ''}${abSrc(l.source)}</div>
    <div class="row-act"><button class="btn sm icon ghost" type="button" data-abedit="n:${n}" aria-label="Edit the answer to ${esc(l.question)}" title="Edit">${ic('pen', 's')}</button>
      <button class="btn sm icon ghost" type="button" data-abdel="${n}" aria-label="Delete ${esc(l.question)}" title="Delete">${ic('x', 's')}</button></div>`}</li>`;
}
function abEditor(key, value, type, isAsk, options) {
  const v = isAsk ? '' : Array.isArray(value) ? value.join(', ') : typeof value === 'boolean' ? (value ? 'Yes' : 'No') : String(value ?? '');
  const id = 'abe-' + key.replace(/[^\w-]/g, '_');
  let ctl;
  if (options && options.length) ctl = `<select class="select" id="${id}">${options.map(o => `<option${o === v ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  else if (type === 'bool') ctl = `<select class="select" id="${id}"><option${v === 'Yes' ? ' selected' : ''}>Yes</option><option${v === 'No' ? ' selected' : ''}>No</option></select>`;
  else if (type === 'long_text') ctl = `<textarea class="textarea" id="${id}" rows="3" style="min-height:80px">${esc(v)}</textarea>`;
  else ctl = `<input class="input" id="${id}" type="${type === 'number' ? 'number' : 'text'}" value="${esc(v)}" autocomplete="off">`;
  return `<form class="ab-ed" data-abf-key="${esc(key)}" data-type="${esc(type)}" novalidate><label class="sr" for="${id}">New answer</label>${ctl}${type === 'list' ? '<span class="hint">Separate items with commas</span>' : ''}
    <div class="acts"><button class="btn sm primary" type="submit">${ic('check', 's')}Save</button><button class="btn sm ghost" type="button" data-abcancel>Cancel</button></div></form>`;
}
function abParse(type, raw) {
  if (type === 'list') return raw.split(',').map(x => x.trim()).filter(Boolean);
  if (type === 'number') return raw === '' ? '' : Number(raw);
  if (type === 'bool') return raw === 'Yes';
  return raw;
}
document.addEventListener('click', async e => {
  const f = e.target.closest('[data-abf]'); if (f) { S.abF = f.dataset.abf; return renderBank(); }
  if (e.target.closest('#ab-add-btn')) { S.abAdd = !S.abAdd; renderBank(); if (S.abAdd) $('#ab-q').focus(); return; }
  if (e.target.closest('#ab-cancel')) { S.abAdd = false; S.abDraft = null; renderBank(); $('#ab-add-btn').focus(); return; }
  const ed = e.target.closest('[data-abedit]');
  if (ed) { S.abEdit = ed.dataset.abedit; renderBank(); const r = $(`.abrow.editing`); $('input, textarea, select', r)?.focus(); return; }
  if (e.target.closest('[data-abcancel]')) { const k = S.abEdit; S.abEdit = null; renderBank(); $(`[data-abedit="${CSS.escape(k)}"]`)?.focus(); return; }
  const cl = e.target.closest('[data-abclear]');
  if (cl) {
    const key = cl.dataset.abclear, it = S.ans.sections.flatMap(s => s.items).find(x => x.key === key);
    try {
      await post('/api/answers/clear', { key });
      toast(`${it?.label || 'Answer'} cleared: you will be asked each time`, { action: 'Undo', onAction: async () => { await post('/api/answers/update', { key, answer: it.value }).catch(showError); await loadBank(); renderBank(); } });
      await loadBank(); renderBank();
    } catch (ex) { showError(ex); }
    return;
  }
  const del = e.target.closest('[data-abdel]');
  if (del) {
    const l = S.ans.learned.find(x => x.norm === del.dataset.abdel);
    try {
      await post('/api/answers/delete', { norm: l.norm });
      toast('Saved answer deleted', { action: 'Undo', onAction: async () => { await post('/api/answers', { question: l.question, answer: l.answer, ...(l.options ? { options: l.options } : {}) }).catch(showError); await loadBank(); renderBank(); } });
      await loadBank(); renderBank();
    } catch (ex) { showError(ex); }
  }
});
document.addEventListener('input', e => { if (e.target.closest('#ab-form')) S.abDraft = { q: $('#ab-q').value, a: $('#ab-a').value, o: $('#ab-o').value }; });
document.addEventListener('submit', async e => {
  const ed = e.target.closest('.ab-ed');
  if (ed) {
    e.preventDefault();
    const key = ed.dataset.abfKey, raw = ($('input, textarea, select', ed).value || '').trim(), val = abParse(ed.dataset.type, raw);
    if (raw === '') return toast('Type an answer, or use Clear to be asked each time', { bad: true });
    try {
      const r = key.startsWith('n:') ? await post('/api/answers/update', { norm: key.slice(2), answer: val }) : await post('/api/answers/update', { key, answer: val });
      if (r.ok === false && r.duplicate_of) { toast(r.message || 'Another saved answer means the same', { bad: true }); return; }
      S.abEdit = null; toast('Answer saved'); await loadBank(); renderBank();
      $(`[data-abedit="${CSS.escape(key)}"]`)?.focus();
    } catch (ex) { showError(ex); }
    return;
  }
  const f = e.target.closest('#ab-form'); if (!f) return;
  e.preventDefault();
  const q = $('#ab-q').value.trim(), a = $('#ab-a').value.trim(), o = $('#ab-o').value.split(',').map(x => x.trim()).filter(Boolean);
  const okQ = need($('#ab-q'), 'Type the question'), okA = okQ && need($('#ab-a'), 'Type your answer');
  if (!okQ || !okA) return;
  try {
    const r = await post('/api/answers', { question: q, answer: a, ...(o.length ? { options: o } : {}) });
    if (r.ok === false && r.duplicate_of) {
      const dup = r.duplicate_of;
      $('#ab-dup').innerHTML = `<div class="warn dup">${ic('info', 's')}<span><b>You already have an answer that means the same.</b><br>“${esc(dup.question)}”: ${esc(dup.answer)}
        <span class="row-act"><button class="btn sm primary" type="button" id="ab-upd">Update that answer</button><button class="btn sm ghost" type="button" id="ab-keep">Keep the old one</button></span></span></div>`;
      $('#ab-upd').onclick = async () => {
        try { await post('/api/answers/update', { norm: dup.norm, answer: a, ...(o.length ? { options: o } : {}) }); S.abAdd = false; S.abDraft = null; toast('Updated the saved answer'); await loadBank(); renderBank(); } catch (ex) { showError(ex); }
      };
      $('#ab-keep').onclick = () => { S.abAdd = false; S.abDraft = null; renderBank(); toast('Kept the saved answer'); };
      $('#ab-upd').focus();
      return;
    }
    const n = r.answered_open?.unblocked_jobs?.length || 0;
    S.abAdd = false; S.abDraft = null;
    toast(`Saved to your answer bank.${n ? ` ${plural(n, 'job')} back in Ready.` : ''}`);
    await afterChange();
  } catch (ex) { showError(ex); }
});

// ---------- Settings (profile.yaml as a form), privacy, cost ----------
S.setTab = 'search';
const fid = k => 'sf-' + String(k).replace(/[^\w-]/g, '-');
const clone = v => v == null ? v : JSON.parse(JSON.stringify(v));
async function loadSettings(force) {
  const tab = ['search', 'privacy', 'cost'].includes(S.setTab) ? S.setTab : 'search';
  S.setTab = tab;
  $$('#settabs [role=tab]').forEach(b => { const on = b.dataset.stt === tab; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
  ['search', 'privacy', 'cost'].forEach(k => { $('#stp-' + k).hidden = k !== tab; });
  revealTabs();
  if (tab === 'privacy') return loadPrivacy();
  if (tab === 'cost') return loadCost();
  if (S.setDirty && !force) return;
  try {
    const [d] = await Promise.all([api('/api/settings'), loadHealth()]);
    const vals = {}; d.sections.forEach(sec => sec.fields.forEach(f => { vals[f.key] = clone(f.value); }));
    S.set = { d, vals, orig: clone(vals), fams: famIndexes(d), famDirty: false, errors: S.set?.keepMsg ? S.set.errors : {}, msg: S.set?.msg || null };   // a live refresh must not wipe "Saved" and its warnings
    renderSettings();
  } catch (ex) { if (S.set) showError(ex); else $('#set-form').innerHTML = `<section class="sheet">${cantLoad(ex)}</section>`; }
}
$('#settabs')?.addEventListener('click', e => { const b = e.target.closest('[data-stt]'); if (b) location.hash = 'settings' + (b.dataset.stt === 'search' ? '' : '/' + b.dataset.stt); });
const famIndexes = d => [...new Set(d.sections.find(s => s.key === 'role_families')?.fields.map(f => +f.key.split('.')[1]) || [])];
function setDirtyKeys() {
  const st = S.set; if (!st) return [];
  return Object.keys(st.vals).filter(k => !(st.famDirty && k.startsWith('role_families.')) && JSON.stringify(st.vals[k]) !== JSON.stringify(st.orig[k]));
}
function updateSaveBar() {
  const n = setDirtyKeys().length + (S.set?.famDirty ? 1 : 0);
  S.setDirty = n > 0;
  const bar = $('#savebar'); if (!bar) return;
  bar.hidden = !n || S.view !== 'settings';
  $('#savebar-n').textContent = n ? `${plural(n, 'unsaved change')}` : '';
}
function fieldHtml(f) {
  const v = S.set.vals[f.key], id = fid(f.key), err = S.set.errors[f.key];
  const desc = [f.help ? `${id}-h` : '', err ? `${id}-e` : ''].filter(Boolean).join(' ');
  const aria = `${desc ? ` aria-describedby="${desc}"` : ''}${err ? ' aria-invalid="true"' : ''}`;
  const lab = `<label for="${id}">${esc(f.label)}${f.required ? '' : ''}</label>`;
  let ctl;
  if (f.type === 'toggle') {
    return `<div class="sf sf-toggle" data-field="${esc(f.key)}"><label class="switch"><input type="checkbox" role="switch" id="${id}" data-sk="${esc(f.key)}"${v ? ' checked' : ''}${aria}><span class="sw" aria-hidden="true"></span><span>${esc(f.label)}</span></label>
      ${f.help ? `<span class="hint" id="${id}-h">${esc(f.help)}</span>` : ''}${err ? `<p class="field-err" id="${id}-e">${ic('alert', 's')}<span>${esc(err)}</span></p>` : ''}</div>`;
  }
  if (f.type === 'number') ctl = `<input class="input num" id="${id}" type="number" data-sk="${esc(f.key)}" value="${esc(v ?? '')}"${f.min != null ? ` min="${f.min}"` : ''}${f.max != null ? ` max="${f.max}"` : ''}${aria}>`;
  else if (f.type === 'select') ctl = `<select class="select" id="${id}" data-sk="${esc(f.key)}"${aria}>${(f.options || []).map(o => `<option${o === v ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  else if (f.type === 'money') ctl = `<div class="money"><label class="sr" for="${id}-c">Currency</label><select class="select" id="${id}-c" data-sk="${esc(f.key)}" data-part="currency">${(f.options || []).map(o => `<option${o === v?.currency ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select>
      <input class="input num" id="${id}" type="number" min="0" step="50" data-sk="${esc(f.key)}" data-part="monthly" value="${esc(v?.monthly ?? '')}" aria-label="${esc(f.label)}, monthly amount"${aria}><span class="quiet">a month</span></div>`;
  else if (f.type === 'list' && f.item_type === 'number') ctl = `<div class="money"><input class="input num" id="${id}" type="number" data-sk="${esc(f.key)}" data-part="0" value="${esc(v?.[0] ?? '')}" aria-label="${esc(f.label)}, from"${aria}><span class="quiet">to</span>
      <input class="input num" type="number" data-sk="${esc(f.key)}" data-part="1" value="${esc(v?.[1] ?? '')}" aria-label="${esc(f.label)}, to"></div>`;
  else if (f.type === 'list' && f.key === 'platform_order') ctl = `<ol class="sortl" id="${id}" aria-label="${esc(f.label)}">${(v || []).map((o, i) => `<li><span class="num quiet">${i + 1}</span><span>${esc(PLATG(o === 'remote_boards' ? 'remote_board' : o))}</span>
      <button class="btn sm icon ghost" type="button" data-sort="${esc(f.key)}" data-i="${i}" data-dir="-1" aria-label="Move ${esc(o)} up"${i ? '' : ' disabled'}>${ic('up', 's')}</button>
      <button class="btn sm icon ghost" type="button" data-sort="${esc(f.key)}" data-i="${i}" data-dir="1" aria-label="Move ${esc(o)} down"${i < v.length - 1 ? '' : ' disabled'}>${ic('down', 's')}</button></li>`).join('')}</ol>`;
  else if (f.type === 'list' && f.options) ctl = `<div class="chips" role="group" id="${id}" aria-label="${esc(f.label)}">${f.options.map(o => `<button type="button" class="chip" aria-pressed="${(v || []).includes(o)}" data-multi="${esc(f.key)}" data-v="${esc(o)}">${esc(FAM[o] || o)}</button>`).join('')}</div>`;
  else if (f.type === 'list') ctl = `<div class="chipin${err ? ' bad' : ''}"><ul class="chips" aria-label="${esc(f.label)}">${(v || []).map((o, i) => `<li class="chip">${esc(o)}<button type="button" data-chiprm="${esc(f.key)}" data-i="${i}" aria-label="Remove ${esc(o)}">${ic('x', 's')}</button></li>`).join('')}</ul>
      <input class="chipadd" id="${id}" type="text" data-chipadd="${esc(f.key)}" placeholder="Add, then press Enter" autocomplete="off"${aria}></div>`;
  else ctl = `<input class="input" id="${id}" type="text" data-sk="${esc(f.key)}" value="${esc(v ?? '')}" autocomplete="off"${aria}>`;
  return `<div class="sf${f.type === 'list' && !f.item_type ? ' wide' : ''}" data-field="${esc(f.key)}">${f.type === 'list' && (f.options || f.key === 'platform_order') ? `<span class="lab" id="${id}-l">${esc(f.label)}</span>` : lab}${ctl}
    ${f.help ? `<span class="hint" id="${id}-h">${esc(f.help)}</span>` : ''}${err ? `<p class="field-err" id="${id}-e">${ic('alert', 's')}<span>${esc(err)}</span></p>` : ''}</div>`;
}
function famFields(i) {
  const sec = S.set.d.sections.find(s => s.key === 'role_families'), tpl = sec.fields.filter(f => f.key.startsWith('role_families.0.') || f.key.startsWith(`role_families.${S.set.fams[0]}.`));
  const base = sec.fields.filter(f => +f.key.split('.')[1] === i);
  if (base.length) return base;
  return tpl.filter((f, n, a) => a.findIndex(x => x.key.split('.')[2] === f.key.split('.')[2]) === n).map(f => ({ ...f, key: `role_families.${i}.${f.key.split('.')[2]}`, group: 'New role family' }));
}
function renderSettings() {
  const st = S.set, el = $('#set-form'); if (!st || !el) return;
  const secs = st.d.sections;
  $('#set-nav').innerHTML = secs.map(s => `<button type="button" data-goto="set-${esc(s.key)}">${esc(s.title)}${Object.keys(st.errors).some(k => k.startsWith(s.key) || st.d.sections.find(x => x.key === s.key)?.fields.some(f => f.key === k)) ? ' <span class="dot-err" aria-label="has errors"></span>' : ''}</button>`).join('')
    + `<button type="button" data-goto="set-health">Platform health</button>`;
  $('#set-path').innerHTML = `Saved to <code title="${esc(st.d.path || '')}">profile.yaml</code> in your data folder. Comments and layout in the file are kept. The first save of a session backs the file up next to it (the last 5 are kept).`;
  el.innerHTML = (st.msg ? st.msg : '') + secs.map(sec => {
    let body;
    if (sec.key === 'role_families') {
      body = st.fams.map(i => {
        const fs = famFields(i), name = st.vals[`role_families.${i}.label`] || 'New role family';
        return `<fieldset class="fam"><legend>${esc(name)}</legend><button class="btn sm ghost danger fam-rm" type="button" data-famrm="${i}">${ic('x', 's')}Remove</button><div class="sf-grid">${fs.map(fieldHtml).join('')}</div></fieldset>`;
      }).join('') + `<button class="btn" type="button" id="fam-add">${ic('plus', 's')}Add a role family</button>`;
    } else {
      const groups = []; sec.fields.forEach(f => { const g = f.group || ''; let x = groups.find(y => y.g === g); if (!x) groups.push(x = { g, fs: [] }); x.fs.push(f); });
      body = groups.map(g => `${g.g ? `<h3 class="sf-g">${esc(g.g)}</h3>` : ''}<div class="sf-grid">${g.fs.map(fieldHtml).join('')}</div>`).join('');
    }
    return `<section class="sheet set-sec" id="set-${esc(sec.key)}" aria-labelledby="seth-${esc(sec.key)}"><header class="sheet-h"><div><h2 id="seth-${esc(sec.key)}">${esc(sec.title)}</h2>${sec.help ? `<p class="sub">${esc(sec.help.replace(/ To add or remove a family, send the whole list as "role_families"\./, ''))}</p>` : ''}</div></header>
      <div class="sheet-b">${body}</div></section>`;
  }).join('') + `<section class="sheet set-sec" id="set-health" aria-labelledby="seth-health"><header class="sheet-h"><div><h2 id="seth-health">Platform health</h2><p class="sub">Daily caps in use today, new-account ramps, rest periods after a captcha, and sign-ins the apply session needs.</p></div></header>
      <ul class="platlist wide"></ul></section>`;
  renderPlatforms();
  updateSaveBar();
}
function setVal(key, v) { S.set.vals[key] = v; if (S.set.errors[key]) { delete S.set.errors[key]; } updateSaveBar(); }
function rerenderField(key, focusSel) {
  const f = S.set.d.sections.flatMap(s => s.fields).find(x => x.key === key) || S.set.extra?.[key];
  const el = $(`.sf[data-field="${CSS.escape(key)}"]`);
  if (f && el) { el.outerHTML = fieldHtml(f); if (focusSel) $(focusSel)?.focus(); }
}
document.addEventListener('input', e => {
  const t = e.target.closest('#set-form [data-sk]'); if (!t) return;
  const key = t.dataset.sk, part = t.dataset.part, f = S.set.d.sections.flatMap(s => s.fields).find(x => x.key === key) || { type: key.endsWith('.priority') ? 'number' : 'text' };
  let v;
  if (t.type === 'checkbox') v = t.checked;
  else if (part === 'currency' || part === 'monthly') { v = { ...(S.set.vals[key] || {}) }; v[part] = part === 'monthly' ? (t.value === '' ? null : Number(t.value)) : t.value; }
  else if (part === '0' || part === '1') { v = [...(S.set.vals[key] || [null, null])]; v[+part] = t.value === '' ? null : Number(t.value); }
  else if (f.type === 'number') v = t.value === '' ? null : Number(t.value);
  else v = t.value;
  if (t.getAttribute('aria-invalid')) { t.removeAttribute('aria-invalid'); $(`#${fid(key)}-e`)?.remove(); }
  setVal(key, v);
  if (key.endsWith('.label') && key.startsWith('role_families.')) { const lg = t.closest('fieldset')?.querySelector('legend'); if (lg) lg.textContent = t.value || 'New role family'; }
});
document.addEventListener('change', e => { const t = e.target.closest('#set-form [data-sk]'); if (t && (t.type === 'checkbox' || t.tagName === 'SELECT')) t.dispatchEvent(new Event('input', { bubbles: true })); });
function addChip(input) {
  const key = input.dataset.chipadd, parts = input.value.split(',').map(x => x.trim()).filter(Boolean);
  if (!parts.length) return;
  const cur = [...(S.set.vals[key] || [])]; parts.forEach(x => { if (!cur.includes(x)) cur.push(x); });
  setVal(key, cur); rerenderField(key, '#' + CSS.escape(fid(key)));
}
document.addEventListener('keydown', e => {
  const t = e.target.closest?.('[data-chipadd]'); if (!t) return;
  if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); addChip(t); }
  else if (e.key === 'Backspace' && !t.value) { const key = t.dataset.chipadd, cur = [...(S.set.vals[key] || [])]; if (cur.length) { const gone = cur.pop(); setVal(key, cur); rerenderField(key, '#' + CSS.escape(fid(key))); toast(`Removed ${gone}`); } }
});
document.addEventListener('focusout', e => { const t = e.target.closest?.('[data-chipadd]'); if (t && t.value.trim()) addChip(t); });
document.addEventListener('click', e => {
  const rm = e.target.closest('[data-chiprm]');
  if (rm) { const key = rm.dataset.chiprm, cur = [...(S.set.vals[key] || [])]; cur.splice(+rm.dataset.i, 1); setVal(key, cur); rerenderField(key, '#' + CSS.escape(fid(key))); return; }
  const mu = e.target.closest('[data-multi]');
  if (mu) { const key = mu.dataset.multi, cur = new Set(S.set.vals[key] || []); cur.has(mu.dataset.v) ? cur.delete(mu.dataset.v) : cur.add(mu.dataset.v); setVal(key, [...cur]); mu.setAttribute('aria-pressed', cur.has(mu.dataset.v)); return; }
  const so = e.target.closest('[data-sort]');
  if (so) { const key = so.dataset.sort, i = +so.dataset.i, j = i + +so.dataset.dir, cur = [...S.set.vals[key]]; [cur[i], cur[j]] = [cur[j], cur[i]]; setVal(key, cur); rerenderField(key, `[data-sort="${key}"][data-i="${j}"][data-dir="${so.dataset.dir}"]`); return; }
  const go = e.target.closest('[data-goto]');
  if (go) { const t = document.getElementById(go.dataset.goto); t?.scrollIntoView({ behavior: REDUCED.matches ? 'auto' : 'smooth', block: 'start' }); $('h2', t)?.setAttribute('tabindex', '-1'); $('h2', t)?.focus({ preventScroll: true }); return; }
  if (e.target.closest('#fam-add')) {
    const st = S.set, i = Math.max(-1, ...st.fams) + 1;
    famFields(i).forEach(f => { st.vals[f.key] = f.type === 'list' ? [] : f.type === 'number' ? 1 : f.type === 'select' ? (f.options || [])[0] : ''; });
    st.fams.push(i); st.famDirty = true; renderSettings(); $(`#${fid(`role_families.${i}.label`)}`)?.focus(); return;
  }
  const fr = e.target.closest('[data-famrm]');
  if (fr) {
    const st = S.set, i = +fr.dataset.famrm, name = st.vals[`role_families.${i}.label`] || 'this family';
    st.fams = st.fams.filter(x => x !== i); st.famDirty = true; renderSettings();
    toast(`Removed ${name}. Save to apply.`, { action: 'Undo', onAction: () => { st.fams.push(i); st.fams.sort((a, b) => a - b); renderSettings(); } });
  }
});
async function saveSettings() {
  $$('#set-form [data-chipadd]').forEach(i => { if (i.value.trim()) addChip(i); });   // typed but not confirmed with Enter
  const st = S.set, keys = setDirtyKeys(), changes = {};
  keys.forEach(k => { changes[k] = st.vals[k]; });
  if (st.famDirty) changes.role_families = st.fams.map(i => ({ label: st.vals[`role_families.${i}.label`], key: st.vals[`role_families.${i}.key`],
    priority: st.vals[`role_families.${i}.priority`], variant: st.vals[`role_families.${i}.variant`], queries: st.vals[`role_families.${i}.queries`] || [] }));
  if (!Object.keys(changes).length) return;
  const btn = $('#savebar-save'); btn.classList.add('busy');
  try {
    const r = await post('/api/settings', { changes, profile_version: st.d.profile_version });
    if (r.ok === false && (r.errors || []).some(x => /changed since you opened/i.test(x.error))) throw new Error('profile.yaml changed, reload');
    if (r.ok === false) {
      st.errors = {}; (r.errors || []).forEach(x => { st.errors[x.key] = x.error; });
      st.msg = `<div class="err set-msg" role="alert"><b>Not saved: ${plural((r.errors || []).length, 'problem')} to fix</b>${(r.errors || []).filter(x => !$(`.sf[data-field="${CSS.escape(x.key)}"]`)).map(x => `<span>${esc(x.error)}</span>`).join('')}</div>`;
      renderSettings();
      const first = (r.errors || [])[0]; const fe = first && document.getElementById(fid(first.key));
      if (fe) { fe.scrollIntoView({ block: 'center' }); fe.focus(); }
      return;
    }
    const warn = (r.warnings || []).map(w => `<p class="warn">${ic('alert', 's')}<span>${esc(w)}</span></p>`).join('');
    S.setDirty = false;
    S.set = { ...st, keepMsg: true, errors: {}, msg: `<div class="set-ok" role="status"><p>${ic('checkc', 's')}<b>Saved ${plural((r.changed || keys).length || 1, 'change')} to profile.yaml.</b>${r.backup ? ` Backup: <code>${esc(r.backup)}</code>.` : ''} The next daily run uses them.</p>${warn}</div>` };
    toast(`Settings saved${(r.warnings || []).length ? ', with a warning to read' : ''}`);
    await loadSettings(true);
    S.set.keepMsg = false;
    scrollTo({ top: 0, behavior: REDUCED.matches ? 'auto' : 'smooth' });
  } catch (ex) {
    if (/changed|version|reload/i.test(ex.message)) {
      st.msg = `<div class="err set-msg" role="alert"><b>profile.yaml changed since you opened this page</b><span>Another session or an editor saved it. Reload to see the current values, then make your change again.</span><span><button class="btn sm" type="button" id="set-reload">${ic('refresh', 's')}Reload settings</button></span></div>`;
      renderSettings();
    } else showError(ex);
  } finally { btn.classList.remove('busy'); }
}
$('#savebar-save')?.addEventListener('click', saveSettings);
$('#savebar-discard')?.addEventListener('click', async () => {
  if (!await confirmBox({ title: 'Discard your changes?', text: 'The settings go back to what profile.yaml says now.', ok: 'Discard changes' })) return;
  S.setDirty = false; S.set.msg = null; await loadSettings(true); updateSaveBar();
});
document.addEventListener('click', e => { if (e.target.closest('#set-reload')) { S.setDirty = false; S.set.msg = null; loadSettings(true); } });
addEventListener('beforeunload', e => { if (S.setDirty) { e.preventDefault(); e.returnValue = ''; } });

// privacy: what is stored, what leaves the machine, export all, wipe (phrase typed by the user)
const fmtBytes = b => b == null ? '–' : b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(b < 10240 ? 1 : 0)} KB` : `${(b / 1048576).toFixed(1)} MB`;
async function loadPrivacy() {
  const el = $('#stp-privacy');
  try { S.priv = await api('/api/privacy'); } catch (ex) { el.innerHTML = `<section class="sheet"><div class="empty">${ic('alert')}<b>Privacy details are not available</b><p>${esc(ex.message)}</p></div></section>`; return; }
  const d = S.priv;
  el.innerHTML = `<div class="duo">
    <section class="sheet" aria-labelledby="pv-st"><header class="sheet-h"><div><h2 id="pv-st">What is stored, and where</h2><p class="sub">All of it in <code>${esc(d.home)}</code> on this computer: ${plural(d.total?.files || 0, 'file')}, ${fmtBytes(d.total?.bytes)}.</p></div></header>
      <div class="tbl-wrap"><table class="tbl rows"><thead><tr><th>What</th><th>Where</th><th class="r">Size</th></tr></thead><tbody>${(d.stored || []).map(x => `<tr><td>${esc(x.label)}${x.count != null ? `<div class="job-m">${plural(x.count, 'item')}</div>` : ''}</td>
        <td data-l="Where"><code>${esc(x.path)}</code>${x.part_of ? ` <span class="quiet">(part of ${esc(x.part_of)})</span>` : ''}</td><td class="r num" data-l="Size">${x.part_of && !x.bytes ? '–' : fmtBytes(x.bytes)}</td></tr>`).join('')}</tbody></table></div>
      ${d.retention ? `<p class="quiet tbl-note">${esc(d.retention)}</p>` : ''}</section>
    <div class="stack">
      <section class="sheet" aria-labelledby="pv-lv"><header class="sheet-h"><div><h2 id="pv-lv">What leaves this computer</h2><p class="sub">Only when you run something, and only to where it says.</p></div></header>
        <ul class="leaves">${(d.leaves || []).map(x => `<li>${ic('send', 's')}<span><b>${esc(x.what)}</b><br><span class="muted">${esc(x.detail || '')}</span></span></li>`).join('')}</ul></section>
      <section class="sheet" aria-labelledby="pv-ex"><header class="sheet-h"><div><h2 id="pv-ex">Export everything</h2><p class="sub">One zip of your data folder (without the trash and earlier exports), saved in <code>exports/</code> and downloaded.</p></div></header>
        <div class="sheet-b"><button class="btn primary" type="button" id="pv-export">${ic('download', 's')}Export everything</button><span class="quiet" id="pv-ex-r"></span></div></section>
    </div></div>
    <section class="sheet danger-zone" aria-labelledby="pv-wp"><header class="sheet-h"><div><h2 id="pv-wp">Wipe data</h2><p class="sub">Wiping moves files to <code>.trash/</code> in your data folder, so you can still restore them by moving them back. Nothing is deleted outright.</p></div></header>
      <ul class="wipes">${(d.wipe || []).map(w => `<li><div><b>${esc(cap1(w.what))}</b><p class="muted">Moves ${esc(w.moves || w.what)}.${w.what === 'all' ? ' This includes profile.yaml, answers.yaml and facts.yaml: run setup again afterwards.' : ''}</p></div>
        <button class="btn${w.what === 'all' ? ' danger' : ''}" type="button" data-wipe="${esc(w.what)}" data-phrase="${esc(w.confirm)}">${ic('ban', 's')}Wipe ${esc(w.what)}…</button></li>`).join('')}</ul></section>`;
  $('#pv-export').onclick = async ev => {
    const b = ev.currentTarget; b.classList.add('busy');
    try {
      const r = await post('/api/privacy/export-all', {});
      $('#pv-ex-r').innerHTML = ` Saved ${esc(String(r.path || '').split('/').pop())} (${fmtBytes(r.bytes)}, ${plural(r.files || 0, 'file')}). <a href="${esc(r.url)}" download>Download again</a>`;
      const a = document.createElement('a'); a.href = r.url; a.download = ''; document.body.append(a); a.click(); a.remove();
      toast('Export ready. It is downloading now.');
    } catch (ex) { showError(ex); } finally { b.classList.remove('busy'); }
  };
}
document.addEventListener('click', e => { const b = e.target.closest('[data-wipe]'); if (b) wipeDialog(b.dataset.wipe, b.dataset.phrase, b); });
function wipeDialog(what, phrase, from) {
  const dlg = document.createElement('dialog'); dlg.className = 'confirm'; dlg.setAttribute('aria-labelledby', 'wp-t');
  dlg.innerHTML = `<form method="dialog" novalidate><h2 id="wp-t">Wipe ${esc(what)}?</h2>
    <p>${what === 'all' ? 'Everything in your data folder except exports moves to .trash, including profile.yaml, answers.yaml and facts.yaml. The plugin will not work until you run setup again.' : `Your ${esc(what)} files move to .trash in your data folder.`} You can restore them by moving them back.</p>
    <div class="field"><label for="wp-in">Type <code>${esc(phrase)}</code> to confirm</label><input class="input" id="wp-in" type="text" autocomplete="off" spellcheck="false"></div>
    <div class="acts"><button class="btn" value="cancel">Cancel</button><button class="btn primary danger-btn" value="ok" id="wp-ok" disabled>Wipe ${esc(what)}</button></div></form>`;
  document.body.append(dlg); dlg.showModal(); $('#wp-in', dlg).focus();
  $('#wp-in', dlg).addEventListener('input', e => { $('#wp-ok', dlg).disabled = e.target.value.trim() !== phrase; });
  dlg.addEventListener('close', async () => {
    const typed = $('#wp-in', dlg).value.trim(); dlg.remove(); from?.focus();
    if (dlg.returnValue !== 'ok' || typed !== phrase) return;
    try { const r = await post('/api/privacy/wipe', { what, confirm: typed }); toast(`Moved ${plural((r.moved || []).length, 'item')} to .trash`); await afterChange(); }
    catch (ex) { showError(ex); }
  });
}

// cost: what Studio tasks would cost at API prices (subscriptions are not billed per token)
const usd = v => v == null ? '–' : '$' + (v < 1 ? v.toFixed(2) : v.toFixed(2));
const tok = v => v == null ? '–' : v >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : v >= 1e3 ? Math.round(v / 1e3) + 'k' : String(v);
async function loadCost() {
  const el = $('#stp-cost');
  let d; try { d = await api('/api/cost?days=30'); } catch (ex) { el.innerHTML = `<section class="sheet"><div class="empty">${ic('alert')}<b>Usage is not available</b><p>${esc(ex.message)}</p></div></section>`; return; }
  const t = d.totals || {};
  el.innerHTML = `<section class="sheet" aria-labelledby="co-h"><header class="sheet-h"><div><h2 id="co-h">Claude usage, last ${d.days} days</h2><p class="sub">Measured from Resume Studio tasks since ${esc(d.since || '')}.</p></div></header>
    <div class="sheet-b"><p class="note">${ic('info', 's')}<span>${esc(d.note || 'With a Claude subscription you are not billed per token; these are API-price equivalents.')}</span></p>
    <div class="kv four"><div><span>Studio tasks</span><b>${t.tasks ?? 0}</b></div><div><span>API-price equivalent</span><b>${usd(t.cost_usd)}</b></div><div><span>Tokens in / out</span><b>${tok(t.input_tokens)} / ${tok(t.output_tokens)}</b></div><div><span>Average per task</span><b>${usd(d.avg_cost_per_task_usd)}</b></div></div>
    ${(d.by_kind || []).length ? `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Task</th><th class="r">Tasks</th><th class="r">Average tokens</th><th class="r">API-price equivalent</th></tr></thead><tbody>${d.by_kind.map(k => `<tr><td>${esc(TASK[k.kind] || k.kind)}</td><td class="r">${k.tasks}</td><td class="r">${tok(k.avg_tokens)}</td><td class="r">${usd(k.cost_usd)}</td></tr>`).join('')}</tbody></table></div>` : ''}
    ${d.unmeasured_tasks ? `<p class="quiet">${plural(d.unmeasured_tasks, 'task')} did not report usage.</p>` : ''}
    ${t.runs ? `<p class="quiet">Daily and apply runs in your own Claude Code session are counted (${t.runs}), not measured.</p>` : ''}</div></section>`;
}

// ---------- Insights: career audit and what's working ----------
S.insTab = 'overview';
function insightsTabs() {
  const tab = ['overview', 'audit', 'learning'].includes(S.insTab) ? S.insTab : 'overview'; S.insTab = tab;
  $$('#instabs [role=tab]').forEach(b => { const on = b.dataset.it === tab; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
  ['overview', 'audit', 'learning'].forEach(k => { $('#ip-' + k).hidden = k !== tab; });
  $('#ins-tools').innerHTML = tab === 'overview' ? exportBtn('insights') : '';
  revealTabs();
  return tab;
}
$('#instabs')?.addEventListener('click', e => { const b = e.target.closest('[data-it]'); if (b) location.hash = 'insights' + (b.dataset.it === 'overview' ? '' : '/' + b.dataset.it); });
const AUDIT_ST = { asked: ['attn', 'Asked: answer it in Questions'], confirmed: ['ok', 'You have this (in facts_additions.md)'], declined: ['', 'You said you do not have this'] };
async function loadAudit() {
  const el = $('#ip-audit');
  let d; try { d = S.audit = await api('/api/audit'); } catch (ex) { el.innerHTML = `<section class="sheet"><div class="empty">${ic('alert')}<b>The career audit is not available</b><p>${esc(ex.message)}</p></div></section>`; return; }
  const ex = g => (g.examples || []).slice(0, 2).map(x => `<button type="button" class="linkish" data-open="${esc(x.job_id)}">${esc(x.title)}${x.company ? ` at ${esc(x.company)}` : ''}</button>`).join(', ') + ((g.examples || []).length > 2 ? ` <span class="quiet">and more</span>` : '');
  const max = Math.max(1, ...d.gaps.map(g => g.jobs), ...(d.maybe_have || []).map(g => g.jobs));
  const act = g => g.status && AUDIT_ST[g.status] ? `<span class="chip ${AUDIT_ST[g.status][0]}">${esc(AUDIT_ST[g.status][1])}</span>` + (g.status === 'asked' ? ` <a class="linkish" href="#jobs/questions">Answer</a>` : '')
    : g.can_confirm ? `<button class="btn sm" type="button" data-have="${esc(g.term)}">${ic('check', 's')}I have this</button>` : g.avoid ? '<span class="quiet">You avoid this</span>' : '';
  const rows = (list, maybe) => `<div class="tbl-wrap"><table class="tbl rows audit"><thead><tr><th>Requirement</th><th>Matched jobs asking</th><th>Examples</th><th><span class="sr">Action</span></th></tr></thead><tbody>${list.map(g => `
    <tr><td><b>${esc(cap1(g.term))}</b>${maybe && g.closest ? `<div class="job-m">Closest in your facts: “${esc(g.closest)}”</div>` : ''}${g.required != null ? `<div class="job-m">${g.required} required, ${g.preferred} preferred</div>` : ''}</td>
      <td data-l="Matched jobs asking"><span class="ibar"><i style="width:${Math.max(3, 90 * g.jobs / max)}px"></i><span>${g.jobs}</span></span></td>
      <td data-l="Examples" class="muted">${ex(g)}</td><td class="r nowrap">${act(g)}</td></tr>`).join('')}</tbody></table></div>`;
  el.innerHTML = `<section class="sheet" aria-labelledby="au-h"><header class="sheet-h"><div><h2 id="au-h">Career audit</h2><p class="sub">What ${d.jobs_considered} matched jobs (fit ${d.min_fit} or more, last ${d.window_days} days) keep asking for, checked against your facts file.</p></div>
      <div class="tools">${infoTip('The audit only reads. It never changes facts.yaml or a resume. “I have this” asks you to describe where you used it; your answer goes to facts_additions.md for you to review and copy over yourself.', 'How the audit works')}</div></header>
      ${(d.actions || []).length ? `<ol class="actions">${d.actions.map(a => `<li>${esc(a)}</li>`).join('')}</ol>` : ''}</section>
    <section class="sheet" aria-labelledby="au-g"><header class="sheet-h"><div><h2 id="au-g">Top gaps</h2><p class="sub">Asked for often, not in your facts. Only claim what is true.</p></div></header>
      ${d.gaps.length ? rows(d.gaps) : !d.jobs_considered ? `<div class="empty">${ic('target')}<b>Nothing to compare yet</b><p>The audit needs scored jobs. Run /job-hunt:daily in Claude Code, then come back.</p></div>`
      : `<div class="empty">${ic('checkc')}<b>No recurring gaps</b><p>Your facts cover what matched jobs ask for.</p></div>`}</section>
    ${(d.maybe_have || []).length ? `<section class="sheet" aria-labelledby="au-m"><header class="sheet-h"><div><h2 id="au-m">Maybe you have these</h2><p class="sub">Close to something in your facts, worded differently. If they mean the same, use the job's wording in facts.yaml.</p></div></header>${rows(d.maybe_have, true)}</section>` : ''}
    ${(d.strengths || []).length ? `<section class="sheet" aria-labelledby="au-s"><header class="sheet-h"><div><h2 id="au-s">Your proven strengths</h2><p class="sub">In your facts and in demand. Lead with them.</p></div></header>
      <div class="sheet-b"><div class="chips">${d.strengths.map(s => `<span class="chip ok">${ic('check', 's')}${esc(cap1(s.term))} <span class="num">${s.jobs}</span></span>`).join('')}</div></div></section>` : ''}`;
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-have]'); if (!b) return;
  b.classList.add('busy');
  try {
    const r = await post('/api/audit/gap', { term: b.dataset.have });
    toast('Question added. Describe where you used it; nothing in your facts changes until you copy it over.', { action: 'Answer now', onAction: () => { S.qFocus = r.question_id; location.hash = 'jobs/questions'; } });
    await loadAudit();
    S.questions = await api('/api/questions').catch(() => S.questions); badges();
  } catch (ex) { showError(ex); b.classList.remove('busy'); }
});
const DIM_L = { platform: 'Source', family: 'Role family', variant: 'Resume', template: 'Template', fit_band: 'Fit', coverage_band: 'Coverage', age_band: 'Posting age at apply', weekday: 'Weekday' };
async function loadLearning() {
  const el = $('#ip-learning');
  let d; try { d = await api('/api/learning'); } catch (ex) { el.innerHTML = `<section class="sheet"><div class="empty">${ic('alert')}<b>Not available</b><p>${esc(ex.message)}</p></div></section>`; return; }
  const o = d.overall || {}, th = d.thresholds || {};
  const segTable = (k, seg) => `<section class="sheet" aria-labelledby="lw-${k}"><header class="sheet-h"><div><h2 id="lw-${k}">${esc(seg.label || DIM_L[k] || k)}</h2></div></header>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>${esc(seg.label || DIM_L[k] || k)}</th><th class="r">Applied</th><th class="r">Reply rate</th><th class="r">Interview rate</th></tr></thead><tbody>${seg.segments.map(s => {
      const lab = k === 'platform' ? (PLAT[s.value] || s.value) : k === 'family' ? (FAM[s.value] || s.value) : s.value;
      const fl = (f, v) => s.n < (th.min_segment || 5) ? '<span class="quiet" title="Too few applications to compare">–</span>' : `${v}%${f ? ` <span class="delta ${f === 'better' ? 'up' : 'down'}">${ic(f === 'better' ? 'up' : 'down')}${f}</span>` : ''}`;
      return `<tr><td>${esc(lab ?? 'Not set')}</td><td class="r">${s.n}</td><td class="r">${fl(s.reply_flag, Math.round(s.reply_rate))}</td><td class="r">${fl(s.interview_flag, Math.round(s.interview_rate))}</td></tr>`;
    }).join('')}</tbody></table></div></section>`;
  const segs = Object.entries(d.segments || {}).filter(([, v]) => v.segments?.length > 1);
  el.innerHTML = `<section class="sheet" aria-labelledby="lw-h"><header class="sheet-h"><div><h2 id="lw-h">What's working</h2><p class="sub">${d.applications} applications: ${Math.round(o.reply_rate || 0)}% got a reply, ${Math.round(o.interview_rate || 0)}% reached an interview or assessment.</p></div></header>
    <div class="sheet-b"><p class="note">${ic('info', 's')}<span>${esc(d.note || 'Suggestions only: nothing is changed automatically.')}</span></p>
    ${(d.suggestions || []).length ? `<ul class="sugg">${d.suggestions.map((s, i) => `<li>${ic('sparkles', 's')}<span>${esc(s.text)}</span>${s.setting && s.proposed != null ? `<button class="btn sm" type="button" data-sugg="${i}" aria-label="Change ${esc(s.setting)} to ${esc(s.proposed)}" title="${esc(s.setting)}: ${esc(s.current)} → ${esc(s.proposed)}">Change to ${esc(s.proposed)}…</button>` : ''}</li>`).join('')}</ul>`
      : `<p class="quiet">${d.applications < (th.min_applications || 15) ? `Suggestions start after ${th.min_applications || 15} applications (you have ${d.applications}). The tables below fill in as replies come.` : 'No clear pattern yet: no segment differs enough from the rest.'}</p>`}</div></section>
    <div class="duo">${segs.map(([k, v]) => segTable(k, v)).join('')}</div>`;
  S.learnSugg = d.suggestions || [];
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-sugg]'); if (!b) return;
  const s = S.learnSugg[+b.dataset.sugg]; if (!s) return;
  if (!await confirmBox({ title: `Change ${s.setting}?`, text: `From ${s.current} to ${s.proposed} in profile.yaml. The next daily run uses it. You can change it back in Settings.`, ok: 'Change it' })) return;
  try {
    const cur = await api('/api/settings');
    const r = await post('/api/settings', { changes: { [s.setting]: s.proposed }, profile_version: cur.profile_version });
    if (r.ok === false) throw new Error((r.errors || []).map(x => x.error).join('; ') || 'Not saved');
    toast(`Saved: ${s.setting} is now ${s.proposed}`); loadLearning();
  } catch (ex) { showError(ex); }
});

// ---------- Interview prep: company brief + 10 likely questions with answers from your own sources ----------
const IVP_TIP = 'Generates 10 likely questions for this role with suggested answers from the resume you sent, your facts and your saved answers. About 1–2 minutes. Nothing is invented: gaps are flagged.';
const IVP_CAT = { background: 'Your background', motivation: 'Why this role', role: 'About the role', behavioral: 'Behavioral', situational: 'Situational', technical: 'Technical',
  culture: 'Culture and fit', salary: 'Salary', logistics: 'Logistics', curveball: 'Curveballs' };
const IVP_FOCUS = [[null, 'Mixed, like a real interview'], ['behavioral', 'Behavioral'], ['technical', 'Technical'], ['role', 'About the role'], ['culture', 'Culture and fit'], ['salary', 'Salary and logistics'], ['curveball', 'Curveballs']];
const SRC_T = { resume: ['Resume', 'file'], facts: ['Facts', 'library'], answers: ['Saved answer', 'check'], notes: ['Notes', 'pen'], memory: ['Claude memory', 'sparkles'] };
const LINKS = [['website', 'Website', 'globe'], ['careers', 'Careers', 'briefcase'], ['linkedin', 'LinkedIn', 'linkedin'], ['x', 'X', 'xlogo'], ['instagram', 'Instagram', 'instagram'],
  ['facebook', 'Facebook', 'facebook'], ['youtube', 'YouTube', 'youtube'], ['glassdoor', 'Glassdoor', 'door'], ['crunchbase', 'Crunchbase', 'building']];
S.ivp = {}; S.ivpAns = new Set();
// the old endpoint returned only the full prep pack: read both shapes
function ivpNorm(p) {
  if (!p) return null;
  if (Array.isArray(p.questions)) return { ...p, company: p.company && typeof p.company === 'object' ? p.company : null, pack: p.pack || {} };
  return { legacy: true, status: 'not_started', questions: [], batches: [], company: null, based_on: null,
    pack: { status: p.status === 'none' ? 'not_started' : p.status, html_url: p.html_url, md_url: p.md_url, warnings: p.warnings, updated_at: p.updated_at } };
}
async function ivpLoad(id) { const d = ivpNorm(await api(`/api/job/${encodeURIComponent(id)}/interview`)); S.ivp[id] = d; S.prep[id] = d; return d; }
const ivpLive = d => d && ['queued', 'running'].includes(d.status);
const ivpCount = d => { const q = d?.questions || []; return { n: q.length, done: q.filter(x => x.practiced).length }; };
async function ivpStart(id, body = {}, btn) {
  btn?.classList.add('busy');
  try {
    const r = await post(`/api/job/${encodeURIComponent(id)}/interview/prepare`, { more: false, count: 10, focus: null, regenerate: false, refresh_brief: false, ...body });
    if (Array.isArray(r.questions)) { S.ivp[id] = S.prep[id] = ivpNorm(r); }   // already prepared: nothing was queued
    else {
      const d = S.ivp[id] = { ...(S.ivp[id] || { questions: [], batches: [], pack: {} }), status: 'queued', task_id: r.task_id };
      S.prep[id] = d;
      toast(r.queued === false ? 'Already being prepared: showing its progress.' : body.refresh_brief && !body.more ? 'Refreshing the company brief.' : body.more ? 'Writing 10 more questions.'
        : body.regenerate ? 'Starting over with 10 new questions.' : 'Preparing your interview: about 1–2 minutes. You can close this.');
    }
    if ($('#ivp-full').open) ivpRender(id);
    else if ($('#drawer').open && S.dr?.id === id) { if (S.dr.tab !== 'prep') { S.dr.tab = 'prep'; renderDrawer(S.dr.j); } else ivpRender(id); }
    else openJob(id, { tab: 'prep' });
    refreshPrepChips(id);
    if (ivpLive(S.ivp[id])) ivpWatch(id, r.task_id);
  } catch (ex) { showError(ex); } finally { btn?.classList.remove('busy'); }
}
// progress, in the Studio run-sheet style, while the task runs
const ivpTimers = {};
function ivpWatch(id, tid) {
  clearInterval(ivpTimers[id]);
  if (!tid) return;
  const tick = async () => {
    let t; try { t = await api(`/api/tasks/${tid}`); } catch (ex) { return; }
    const box = $$(`[data-ivprun="${CSS.escape(id)}"]`);
    box.forEach(el => { el.innerHTML = ivpRunHtml(t); });
    if (!['queued', 'running'].includes(t.status)) {
      clearInterval(ivpTimers[id]);
      await ivpLoad(id).catch(() => {});
      ivpRender(id); refreshPrepChips(id);
      if (t.status === 'done') toast(t.result?.notes || 'Interview prep is ready.', { action: S.dr?.id === id && $('#drawer').open ? null : 'Open', onAction: () => openJob(id, { tab: 'prep' }) });
      else toast('Interview prep did not finish.', { bad: true });
    }
  };
  ivpTimers[id] = setInterval(tick, 1300); tick();
}
function ivpRunHtml(t) {
  if (!t) return `<p class="quiet">${ic('loader', 's spin')} Starting…</p>`;
  const steps = (t.steps || []).filter(s => s.text !== 'Done'), live = ['queued', 'running'].includes(t.status);
  const t0 = parseTs(t.started_at || t.created_at);
  return `<div class="run-meta"><span class="task-state ${t.status}">${live ? ic('loader', 's spin') : ic('check', 's')}${live ? (t.status === 'queued' ? 'Waiting to start' : 'Working') : 'Done'}</span>
      <span class="elapsed">${ic('clock', 's')} ${t0 ? mmss(Date.now() - t0) : ''}</span></div>
    ${live ? '<div class="progress" aria-hidden="true"><i></i></div>' : ''}
    <ol class="steps" aria-live="polite" aria-label="Progress">${steps.map((s, i) => { const cur = live && i === steps.length - 1;
      return `<li class="${cur ? 'cur' : ''}"><span class="m">${cur ? ic('loader', 'spin') : ic('check')}</span><span class="t">${esc(s.text)}</span><span class="at"></span></li>`; }).join('')}</ol>
    <p class="wait-note">Claude reads the job, the resume you sent, your facts and saved answers. Nothing is invented: where your facts cannot answer, the question says so.</p>`;
}
function refreshPrepChips(id) { $$(`.pcard[data-id="${CSS.escape(id)}"] .pc-prep`).forEach(el => { el.outerHTML = prepChip(id); }); renderIvCard(); }
// pipeline card control
function prepChip(id) {
  const p = S.prep[id]; if (!p) return '<span class="pc-prep"></span>';
  if (ivpLive(p)) return `<button class="pc-prep chip" type="button" data-ivopen="${esc(id)}">${ic('loader', 's spin')}Preparing interview prep</button>`;
  const c = ivpCount(p);
  if (c.n) return `<button class="pc-prep chip ok" type="button" data-ivopen="${esc(id)}">${ic('mic', 's')}Interview prep: ${c.done}/${c.n} practiced</button>`;
  if (p.status === 'failed') return `<button class="pc-prep chip gap" type="button" data-ivgo="${esc(id)}">${ic('alert', 's')}Prep did not finish · try again</button>`;
  return `<button class="btn sm primary pc-prep" type="button" data-ivgo="${esc(id)}" data-tip="${esc(IVP_TIP)}">${ic('mic', 's')}Prepare for interview</button>`;
}
document.addEventListener('click', e => {
  const g = e.target.closest('[data-ivgo]'); if (g) { e.stopPropagation(); return ivpStart(g.dataset.ivgo, {}, g); }
  const o = e.target.closest('[data-ivopen]'); if (o) { if ($('#ivp-full').open) $('#ivp-full').close(); return openJob(o.dataset.ivopen, { tab: 'prep' }); }
});
// Today: coming interviews
async function loadIvCard() {
  try {
    const d = S.pipe = await api('/api/pipeline');
    const iv = d.columns.filter(c => ['interview', 'final'].includes(c.stage)).flatMap(c => c.jobs)
      .sort((a, b) => (a.next_step_at || '9') < (b.next_step_at || '9') ? -1 : 1).slice(0, 3);
    S.ivToday = iv;
    await Promise.all(iv.map(j => ivpLoad(j.id).catch(() => null)));
    renderIvCard();
  } catch (ex) { /* the card stays hidden */ }
}
function renderIvCard() {
  const el = $('#iv-due'); if (!el) return;
  const iv = S.ivToday || [];
  $('#iv-card').hidden = !iv.length;
  $('#iv-sub').textContent = iv.length ? `${plural(iv.length, 'job')} at the interview stage` : '';
  el.innerHTML = iv.map(j => {
    const p = S.prep[j.id], c = ivpCount(p);
    const btn = ivpLive(p) ? `<button class="btn sm" type="button" data-ivopen="${esc(j.id)}">${ic('loader', 's spin')}Preparing…</button>`
      : c.n ? `<button class="btn sm" type="button" data-ivopen="${esc(j.id)}">${ic('mic', 's')}Practice · ${c.done} of ${c.n}</button>`
      : `<button class="btn sm primary" type="button" data-ivgo="${esc(j.id)}" data-tip="${esc(IVP_TIP)}" aria-describedby="ivtip">${ic('mic', 's')}Prepare</button>`;
    return `<li class="ivc">${mono(j.company)}<div class="ivc-m"><b>Interview at ${esc(j.company)}</b><span class="job-m">${esc(j.title)}</span>
      ${j.next_step_at ? `<span class="ivc-when${isPast(j.next_step_at) ? ' late' : ''}">${ic('clock', 's')}${esc(j.next_step ? j.next_step + ', ' : '')}${esc(fmtWhen(j.next_step_at))}</span>` : ''}</div>${btn}</li>`;
  }).join('') + `<li class="sr" id="ivtip">${esc(IVP_TIP)}</li>`;
}

// the panel (drawer tab "Interview prep", and full screen)
const host = u => { try { const x = new URL(u); return x.hostname.replace(/^www\./, '') + (x.pathname.length > 1 ? x.pathname : ''); } catch (e) { return u || ''; } };
// a fact with its source: hover or focus shows where it came from (sources are URLs)
const srcTip = (txt, src, cls = '') => src ? `<span class="srcd ${cls}" tabindex="0" data-tip="${esc('Source: ' + host(src))}">${txt}</span>` : `<span class="${cls}">${txt}</span>`;
const OWN = { public: 'Public company', private: 'Private company', government: 'Government-owned', subsidiary: 'Subsidiary', nonprofit: 'Nonprofit' };
const BRIEF_L = { one_liner: 'what they do', industry: 'industry', size: 'size', founded: 'year founded', hq: 'headquarters', ownership: 'ownership',
  funding_or_revenue: 'funding or revenue', products: 'products', leadership: 'leadership', recent_news: 'recent news', culture: 'culture',
  'links.website': 'website', 'links.linkedin': 'LinkedIn page', 'links.x': 'X', revenue: 'revenue' };
function briefHtml(c, id, j) {
  if (!c) return `<p class="note">${ic('building', 's')}<span>The company brief will be built with your first Prepare, from the company's own site and recent news, with a source for every fact.</span></p>`;
  const sv = c.sources || {}, sz = c.size || {}, own = c.ownership || {};
  const emp = sz.employees != null && sz.employees !== '' ? `${Number(String(sz.employees).replace(/[^\d]/g, '')).toLocaleString()}${/\+$/.test(String(sz.employees)) ? '+' : ''} people` : sz.range ? `${sz.range} people` : '';
  const facts = [[emp, sz.source], [c.founded && 'Founded ' + c.founded, sv.founded], [c.hq && 'HQ ' + c.hq, sv.hq],
    [own.type && own.type !== 'unknown' && (OWN[own.type] || cap1(own.type)) + (own.ticker ? ` (${own.ticker})` : ''), own.source],
    [c.funding_or_revenue, sv.funding_or_revenue]].filter(x => x[0]);
  const links = LINKS.filter(([k]) => web(c.links?.[k])).map(([k, l, i]) => `<a class="btn sm brl" href="${esc(web(c.links[k]))}" target="_blank" rel="noopener noreferrer" title="${esc(host(c.links[k]))}">${ic(i, 's')}${l}</a>`)
    .concat((c.links?.other || []).filter(o => web(o.url)).map(o => `<a class="btn sm brl" href="${esc(web(o.url))}" target="_blank" rel="noopener noreferrer" title="${esc(host(o.url))}">${ic('link', 's')}${esc(o.label || host(o.url))}</a>`));
  const list = (h, icn, items) => items.length ? `<div class="br-b"><h5>${ic(icn, 's')}${h}</h5><ul>${items.join('')}</ul></div>` : '';
  const unk = (c.unknowns || []).map(u => BRIEF_L[u] || u.replace(/^links\./, '').replace(/_/g, ' '));
  const why = { partial: 'Only part of the brief could be checked against sources', unavailable: 'The company could not be researched from public sources' }[c.status];
  const name = c.name || j?.company || 'Company brief';
  return `<section class="brief" aria-labelledby="br-h-${esc(id)}">
    <header class="br-h">${mono(name)}<div><h3 id="br-h-${esc(id)}">${esc(name)}</h3>${c.one_liner ? `<p>${srcTip(esc(c.one_liner), sv.one_liner)}</p>` : ''}${c.industry ? `<p class="quiet">${srcTip(esc(c.industry), sv.industry)}</p>` : ''}</div>
      <button class="btn sm ghost" type="button" data-ivbrief="${esc(id)}">${ic('refresh', 's')}Refresh brief</button></header>
    ${facts.length ? `<p class="br-facts">${facts.map(([t, s]) => srcTip(esc(t), s)).join('<span aria-hidden="true">·</span>')}${(c.locations || []).length ? `<span aria-hidden="true">·</span>${srcTip(esc(c.locations.join(', ')), sv.locations)}` : ''}</p>` : ''}
    ${links.length ? `<div class="br-links" role="group" aria-label="Company links, open in a new tab">${links.join('')}</div>` : ''}
    ${why ? `<p class="note">${ic('info', 's')}<span><b>${why}.</b> ${c.status === 'unavailable' ? 'Nothing could be confirmed, so nothing is shown rather than guessed. Search the company yourself before the interview, or refresh the brief later.'
      : 'Some pages could not be read automatically (LinkedIn often blocks it), so other sources were used. What is shown has a source; the rest is listed as not found.'}</span></p>` : ''}
    <div class="br-grid">
      ${list('Latest news', 'news', (c.recent_news || []).map(n => `<li><span class="br-d">${esc(n.date ? fmtWhen(n.date) : '')}</span>${web(n.url) ? `<a href="${esc(web(n.url))}" target="_blank" rel="noopener noreferrer">${esc(n.title)}</a>` : esc(n.title)}${n.summary ? `<span class="muted">${esc(n.summary)}</span>` : ''}${n.source || n.url ? `<span class="quiet">${esc(n.source || host(n.url))}</span>` : ''}</li>`))}
      ${list('Products', 'library', (c.products || []).map(x => `<li>${srcTip(esc(typeof x === 'string' ? x : x.name), sv.products)}</li>`))}
      ${list('Leadership', 'usercheck', (c.leadership || []).map(l => `<li><span>${srcTip(`<b>${esc(l.name)}</b>`, l.source)} <span class="muted">${esc(l.role || '')}</span></span></li>`))}
      ${list('Culture', 'sparkles', (c.culture || []).map(x => `<li>${srcTip(esc(typeof x === 'string' ? x : x.text), x.source)}</li>`))}
    </div>
    ${(c.talking_points || []).length ? `<div class="br-use"><h5>${ic('target', 's')}Use this in your interview</h5><ul>${c.talking_points.map(t => `<li>${esc(t)}</li>`).join('')}</ul></div>` : ''}
    <p class="br-foot quiet">${ic('alert', 's')}<span>${c.as_of ? `As of ${esc(fmtWhen(String(c.as_of).slice(0, 10)))}. ` : ''}Verify before your interview; hover a fact to see its source.${unk.length ? ` Not found: ${esc(unk.join(', '))}.` : ''}</span></p>
  </section>`;
}
function ivqHtml(q, id) {
  const shown = S.ivpAns.has(id + '|' + q.id), draft = S.ivpDraft?.[id + '|' + q.id];
  return `<article class="ivq${q.practiced ? ' done' : ''}" id="ivq-${esc(q.id)}" data-q="${esc(q.id)}" data-job="${esc(id)}" tabindex="-1" aria-labelledby="ivqt-${esc(q.id)}">
    <header><span class="ivq-n num">${q.n}</span><h4 id="ivqt-${esc(q.id)}">${esc(q.question)}</h4>${q.practiced ? `<span class="chip ok">${ic('check', 's')}Practiced</span>` : ''}</header>
    ${q.why ? `<p class="ivq-why"><b>Why they ask:</b> ${esc(q.why)}</p>` : ''}
    ${q.gap ? `<p class="ivq-gap">${ic('info', 's')}<span><b>Your facts do not cover this.</b> ${esc(q.gap_note || 'Answer honestly from what you have done; do not stretch it.')}</span></p>` : ''}
    <button class="linkish ivq-tog" type="button" aria-expanded="${shown}" aria-controls="ivqa-${esc(q.id)}" data-ivans>${ic('chev', 's')}${shown ? 'Hide suggested answer' : 'Show suggested answer'}</button>
    <div class="ivq-a" id="ivqa-${esc(q.id)}"${shown ? '' : ' hidden'}>
      <p>${esc(q.answer || '')}</p>
      ${(q.points || []).length ? `<h5>Talking points</h5><ul>${q.points.map(p => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}
    </div>
    ${(q.follow_ups || []).length ? `<div class="ivq-fu"><h5>Likely follow-ups</h5><ul>${q.follow_ups.map(p => `<li>${esc(p)}</li>`).join('')}</ul></div>` : ''}
    ${(q.sources || []).length ? `<p class="ivq-src"><span class="quiet">From:</span>${q.sources.map(s => { const [l, i] = SRC_T[s.type] || [s.type, 'file'];
      return `<span class="chip src-${esc(s.type)}" tabindex="0" data-tip="${esc([s.ref, s.text].filter(Boolean).join(': '))}">${ic(i, 's')}${esc(l)}</span>`; }).join('')}</p>` : ''}
    <div class="field ivq-my"><label for="ua-${esc(q.id)}">My answer <span class="quiet">(saved as you type)</span></label>
      <textarea class="textarea" id="ua-${esc(q.id)}" rows="3" data-ua="${esc(q.id)}" placeholder="Try it in your own words first, then compare">${esc(draft ?? q.user_answer ?? '')}</textarea><span class="ua-st quiet" aria-live="polite"></span></div>
    <div class="row-act ivq-act"><button class="btn sm ghost" type="button" data-ivcopy>${ic('copy', 's')}Copy</button>
      <button class="btn sm${q.practiced ? '' : ' primary'}" type="button" data-ivprac aria-pressed="${!!q.practiced}">${ic('check', 's')}${q.practiced ? 'Practiced' : 'Mark practiced'}</button></div>
  </article>`;
}
function ivpPanelHtml(id, full) {
  const d = S.ivp[id], j = JOBS.get(id) || S.dr?.j || {};
  if (!d) return `<div data-ivp="${esc(id)}"><span class="skel"></span><span class="skel" style="width:70%"></span></div>`;
  const live = ivpLive(d), c = ivpCount(d), b = d.based_on || {};
  const cats = Object.keys(IVP_CAT).concat([...new Set(d.questions.map(q => q.category))].filter(k => !IVP_CAT[k]));
  const groups = cats.map(k => [k, d.questions.filter(q => q.category === k)]).filter(([, qs]) => qs.length).sort((x, y) => x[1][0].n - y[1][0].n);
  const pk = d.pack || {};
  const head = `<div class="ivp-top">
      ${b.resume_url ? `<p class="quiet">${ic('file', 's')} Based on the resume you sent: <a href="${esc(b.resume_url)}" target="_blank" rel="noopener">${esc(b.resume_label || 'Resume PDF')}</a>, your facts and saved answers.</p>` : '<p class="quiet">Based on your facts and saved answers.</p>'}
      ${full ? '' : `<button class="btn sm ghost" type="button" data-ivfull="${esc(id)}">${ic('expand', 's')}Open full screen</button>`}</div>`;
  const run = live ? `<section class="ivp-run" aria-label="Interview prep progress" data-ivprun="${esc(id)}">${ivpRunHtml(null)}</section>` : '';
  const brief = briefHtml(d.company, id, j);
  if (!c.n) {
    return `<div class="ivp" data-ivp="${esc(id)}">${head}${run}${brief}
      ${live ? '' : d.status === 'failed' ? `<div class="err" role="alert"><b>Interview prep did not finish</b><span>${esc(d.error || 'The task stopped before writing questions.')}</span><span><button class="btn sm" type="button" data-ivgo="${esc(id)}">${ic('refresh', 's')}Try again</button></span></div>`
      : `<div class="ivp-empty">${ic('mic')}<b>Prepare for your interview at ${esc(j.company || d.company?.name || 'this company')}</b>
        <p>${esc(IVP_TIP)}</p>
        <button class="btn primary" type="button" data-ivgo="${esc(id)}">${ic('mic', 's')}Prepare for interview</button></div>`}
      ${ivpPackHtml(id, pk)}</div>`;
  }
  return `<div class="ivp${full ? ' full' : ''}" data-ivp="${esc(id)}">${head}${run}${brief}
    <section class="ivp-qs" aria-labelledby="ivp-qh-${esc(id)}">
      <div class="ivp-qhead"><h3 id="ivp-qh-${esc(id)}">Likely questions</h3>
        <span class="ivp-count" aria-live="polite"><b>${c.done} of ${c.n}</b> practiced<span class="meter" aria-hidden="true"><i style="width:${Math.round(100 * c.done / c.n)}%"></i></span></span></div>
      <p class="quiet ivp-keys">Try each answer yourself first. Keys: <kbd>J</kbd> <kbd>K</kbd> next and previous, <kbd>Space</kbd> show the answer, <kbd>P</kbd> mark practiced.</p>
      ${groups.map(([k, qs]) => `<div class="ivp-g"><h4 class="ivp-gh">${esc(IVP_CAT[k] || cap1(k))} <span class="quiet num">${qs.filter(q => q.practiced).length}/${qs.length}</span></h4>${qs.map(q => ivqHtml(q, id)).join('')}</div>`).join('')}
    </section>
    <div class="ivp-foot">
      <span class="split"><button class="btn" type="button" data-ivmore="${esc(id)}"${live ? ' disabled' : ''}>${ic('plus', 's')}Generate 10 more</button><button class="btn icon" type="button" data-ivfocus="${esc(id)}" aria-haspopup="menu" aria-expanded="false" aria-label="Generate 10 more on a topic"${live ? ' disabled' : ''}>${ic('chev', 's')}</button></span>
      <span class="pop-wrap"><button class="btn" type="button" data-ivchat="${esc(id)}" aria-haspopup="dialog" aria-expanded="false">${ic('terminal', 's')}Practice in chat</button></span>
      <button class="btn ghost" type="button" data-ivexp="${esc(id)}" aria-haspopup="menu" aria-expanded="false">${ic('download', 's')}Export</button>
      <button class="btn ghost icon" type="button" data-ivmenu="${esc(id)}" aria-haspopup="menu" aria-expanded="false" aria-label="More interview prep actions" title="More">${ic('more', 's')}</button>
    </div>
    ${ivpPackHtml(id, pk)}</div>`;
}
function ivpPackHtml(id, pk) {
  return `<section class="ivp-pack"><h3>Full prep pack <span class="quiet">(optional)</span></h3><p class="quiet">A longer page: company brief, questions to ask them, and a 30-60-90 plan.</p>
    <div class="row-act">${['ready', 'draft'].includes(pk.status) && pk.html_url ? `<a class="btn sm" href="${esc(pk.html_url)}" target="_blank" rel="noopener">${ic('ext', 's')}Open full prep pack</a>` : ''}
      ${['queued', 'running'].includes(pk.status) ? `<span class="chip">${ic('loader', 's spin')}Being written</span>` : `<button class="btn sm ghost" type="button" data-ivpack="${esc(id)}" data-force="${pk.status === 'ready' || pk.status === 'draft' || pk.status === 'failed' ? 1 : 0}">${ic('sparkles', 's')}${pk.status === 'ready' ? 'Rebuild' : pk.status === 'failed' ? 'Try again: build' : 'Build'} the full pack</button>`}</div></section>`;
}
function ivpRender(id) {
  $$(`[data-ivp="${CSS.escape(id)}"]`).forEach(el => {
    const full = el.closest('#ivp-full'); el.outerHTML = ivpPanelHtml(id, !!full);
  });
  const d = S.ivp[id]; if (ivpLive(d) && d.task_id && !ivpTimers[id]) ivpWatch(id, d.task_id);
}
async function ivpTab(j) {
  const box = $('#dr-ivp'); if (!box) return;
  try { await ivpLoad(j.id); } catch (ex) { box.innerHTML = `<p class="err">${esc(ex.message)}</p>`; return; }
  box.innerHTML = ivpPanelHtml(j.id, false);
  const d = S.ivp[j.id]; if (ivpLive(d)) ivpWatch(j.id, d.task_id);
}
// card actions
function ivpQ(el) { const card = el.closest('.ivq'); if (!card) return null; const id = card.dataset.job, d = S.ivp[id]; return { card, id, q: d?.questions.find(x => String(x.id) === card.dataset.q) }; }
function ivpToggleAns(card) {
  const id = card.dataset.job, k = id + '|' + card.dataset.q, b = $('[data-ivans]', card), a = $('.ivq-a', card), on = a.hidden;
  a.hidden = !on; b.setAttribute('aria-expanded', on); b.lastChild.textContent = on ? 'Hide suggested answer' : 'Show suggested answer';
  on ? S.ivpAns.add(k) : S.ivpAns.delete(k);
}
async function ivpPractice(card) {
  const x = ivpQ(card); if (!x?.q) return;
  const val = !x.q.practiced; x.q.practiced = val;
  const keep = document.activeElement;
  const ta = $('textarea', card); const draftVal = ta?.value;
  card.outerHTML = ivqHtml(x.q, x.id);
  const nc = document.getElementById('ivq-' + x.q.id); if (ta) $('textarea', nc).value = draftVal;
  (keep?.matches('[data-ivprac]') ? $('[data-ivprac]', nc) : nc).focus();
  ivpCountUpdate(x.id);
  try { await post(`/api/job/${encodeURIComponent(x.id)}/interview/questions/${encodeURIComponent(x.q.id)}`, { practiced: val }); refreshPrepChips(x.id); }
  catch (ex) { x.q.practiced = !val; const c = document.getElementById('ivq-' + x.q.id); if (c) { const t = $('textarea', c)?.value; c.outerHTML = ivqHtml(x.q, x.id); const n = $('#ivq-' + CSS.escape(x.q.id) + ' textarea'); if (n && t != null) n.value = t; } ivpCountUpdate(x.id); showError(ex); }
}
function ivpCountUpdate(id) {
  const c = ivpCount(S.ivp[id]);
  $$(`[data-ivp="${CSS.escape(id)}"] .ivp-count`).forEach(el => { el.innerHTML = `<b>${c.done} of ${c.n}</b> practiced<span class="meter" aria-hidden="true"><i style="width:${Math.round(100 * c.done / c.n)}%"></i></span>`; });
  $$(`[data-ivp="${CSS.escape(id)}"] .ivp-g`).forEach(g => { const qs = $$('.ivq', g).map(cd => S.ivp[id].questions.find(q => String(q.id) === cd.dataset.q)); const s = $('.ivp-gh .num', g); if (s) s.textContent = `${qs.filter(q => q?.practiced).length}/${qs.length}`; });
}
document.addEventListener('click', e => {
  const t = e.target;
  const an = t.closest('[data-ivans]'); if (an) return ivpToggleAns(an.closest('.ivq'));
  const pr = t.closest('[data-ivprac]'); if (pr) return ivpPractice(pr.closest('.ivq'));
  const cp = t.closest('[data-ivcopy]');
  if (cp) { const x = ivpQ(cp); if (x?.q) copy(`${x.q.question}\n\n${x.q.answer || ''}${(x.q.points || []).length ? '\n\n' + x.q.points.map(p => '- ' + p).join('\n') : ''}`, true); toast('Question and answer copied'); return; }
  const fu = t.closest('[data-ivfull]'); if (fu) return ivpFull(fu.dataset.ivfull);
  const mo = t.closest('[data-ivmore]'); if (mo) return ivpStart(mo.dataset.ivmore, { more: true, count: 10, focus: null }, mo);
  const fo = t.closest('[data-ivfocus]');
  if (fo) { const id = fo.dataset.ivfocus; return menu(fo, IVP_FOCUS.map(([k, l]) => ({ icon: k ? 'target' : 'sparkles', label: `10 more: ${l}`, run: () => ivpStart(id, { more: true, count: 10, focus: k }) }))); }
  const br = t.closest('[data-ivbrief]'); if (br) return ivpStart(br.dataset.ivbrief, { refresh_brief: true }, br);
  const pk = t.closest('[data-ivpack]');
  if (pk) { (async () => { pk.classList.add('busy'); try { const id = pk.dataset.ivpack, r = await post(`/api/job/${encodeURIComponent(id)}/interview/pack`, { force: pk.dataset.force === '1' });
    toast(r.queued === false ? `The full pack is ${r.status || 'already there'}.` : 'Writing the full prep pack. It takes a few minutes.');
    if (r.queued !== false) (S.ivp[id].pack ||= {}).status = 'queued'; ivpRender(id); } catch (ex) { showError(ex); } finally { pk.classList.remove('busy'); } })(); return; }
  const mn = t.closest('[data-ivmenu]');
  if (mn) { const id = mn.dataset.ivmenu; return menu(mn, [{ icon: 'refresh', label: 'Refresh the company brief', run: () => ivpStart(id, { refresh_brief: true }) },
    { icon: 'undo', label: 'Start over with 10 new questions…', danger: true, run: async () => {
      if (await confirmBox({ title: 'Start over?', text: 'This replaces all questions, your answers and practiced marks for this job with a new set of 10.', ok: 'Start over' })) ivpStart(id, { regenerate: true });
    } }]); }
  const ex = t.closest('[data-ivexp]');
  if (ex) { const u = f => `/api/job/${encodeURIComponent(ex.dataset.ivexp)}/interview/export?format=${f}`;
    return menu(ex, [{ icon: 'file', label: 'Markdown (.md)', run: () => saveFile(u('md')) }, { icon: 'terminal', label: 'JSON (.json)', run: () => saveFile(u('json')) }]); }
  const ch = t.closest('[data-ivchat]'); if (ch) return ivpChatPop(ch);
});
// "Practice in chat": copy the command, explain what happens (same pattern as Start apply session)
async function ivpChatPop(btn) {
  const old = $('.pop'); if (old) { const mine = old.previousElementSibling === btn; old.remove(); btn.setAttribute('aria-expanded', 'false'); if (mine) return; }
  const id = btn.dataset.ivchat, j = JOBS.get(id) || S.dr?.j || {}, co = (j.company || S.ivp[id]?.company?.name || '').replace(/"/g, '');
  const cmd = `/job-hunt:interview ${/\s/.test(co) ? `"${co}"` : co} --practice`;
  await copy(cmd, true);
  btn.setAttribute('aria-expanded', 'true');
  btn.insertAdjacentHTML('afterend', `<div class="pop up" role="dialog" aria-label="Practice in chat" tabindex="-1">
    <p class="pop-t">${ic('checkc', 's')}Copied <code>${esc(cmd)}</code></p>
    <ol><li>Paste it in Claude Code.</li><li>Claude runs a mock interview one question at a time and gives feedback on each answer.</li></ol>
    <p class="quiet">It uses these questions and your sources. In chat it can also use your Claude memory, if you have it turned on.</p>
    <button class="btn sm ghost" type="button" data-copy="${esc(cmd)}">${ic('copy', 's')}Copy again</button></div>`);
  btn.nextElementSibling.focus();
}
document.addEventListener('pointerdown', e => { const p = $('.pop'); if (p && p.previousElementSibling?.matches('[data-ivchat]') && !e.target.closest('.pop, [data-ivchat]')) { p.previousElementSibling.setAttribute('aria-expanded', 'false'); p.remove(); } });
// my answer: saved after a pause and on leaving the field; never overwritten by live refresh (drafts kept in S.ivpDraft)
S.ivpDraft = {}; const uaTimers = {};
document.addEventListener('input', e => {
  const t = e.target.closest?.('[data-ua]'); if (!t) return;
  const x = ivpQ(t); if (!x) return;
  const k = x.id + '|' + x.q.id; S.ivpDraft[k] = t.value;
  $('.ua-st', x.card).textContent = '';
  clearTimeout(uaTimers[k]); uaTimers[k] = setTimeout(() => uaSave(t), 1200);
});
document.addEventListener('focusout', e => { const t = e.target.closest?.('[data-ua]'); if (t) uaSave(t); });
async function uaSave(t) {
  const x = ivpQ(t); if (!x?.q) return;
  const k = x.id + '|' + x.q.id; clearTimeout(uaTimers[k]);
  if ((x.q.user_answer || '') === t.value) return;
  try {
    await post(`/api/job/${encodeURIComponent(x.id)}/interview/questions/${encodeURIComponent(x.q.id)}`, { user_answer: t.value });
    x.q.user_answer = t.value; delete S.ivpDraft[k];
    const st = $('.ua-st', x.card); if (st) st.textContent = 'Saved';
  } catch (ex) { const st = $('.ua-st', x.card); if (st) st.textContent = 'Not saved yet: ' + ex.message; }
}
// keyboard: J/K between questions, Space toggles the answer, P marks practiced
document.addEventListener('keydown', e => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const scope = e.target.closest?.('.ivp'); if (!scope || e.target.matches('input, textarea, select, [contenteditable]')) return;
  const cards = $$('.ivq', scope); if (!cards.length) return;
  const cur = e.target.closest('.ivq'), i = cards.indexOf(cur), k = e.key.toLowerCase();
  if (k === 'j' || k === 'k') { e.preventDefault(); const n = cards[i < 0 ? 0 : Math.max(0, Math.min(cards.length - 1, i + (k === 'j' ? 1 : -1)))]; n.focus(); n.scrollIntoView({ block: 'nearest', behavior: REDUCED.matches ? 'auto' : 'smooth' }); }
  else if (k === ' ' && cur && e.target === cur) { e.preventDefault(); ivpToggleAns(cur); }
  else if (k === 'p' && cur) { e.preventDefault(); ivpPractice(cur); }
});
// full screen, for practising
function ivpFull(id) {
  const dl = $('#ivp-full'), j = JOBS.get(id) || S.dr?.j || {};
  if ($('#drawer').open) $('#drawer').close();
  dl.innerHTML = `<div class="ivpf-h"><div>${mono(j.company || '')}<div><h2 id="ivpf-t">Interview prep</h2><p class="job-m">${esc(j.title || '')} · ${esc(j.company || '')}</p></div></div>
    <button class="icon-btn" type="button" data-ivclose aria-label="Close full screen">${ic('x', 'l')}</button></div>
    <div class="ivpf-b">${ivpPanelHtml(id, true)}</div>`;
  dl.showModal();
  ($('.ivq', dl) || $('[data-ivclose]', dl)).focus();
}
$('#ivp-full')?.addEventListener('click', e => { if (e.target.closest('[data-ivclose]')) $('#ivp-full').close(); });
