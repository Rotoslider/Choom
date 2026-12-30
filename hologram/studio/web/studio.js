// Glass Studio page: review rendered clips, arrange what's on the glass (drag and drop), plan clips
// from the library and render them, edit looks. Talks to studio/server.py.
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const el = (tag, { tip, ...props } = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  if (tip) e.dataset.tip = tip;
  for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : document.createTextNode(k));
  return e;
};
// POSTs started and finished: a background refresh that began before one of them changes is stale (its
// answer could bring a kept clip back under To review), so it's dropped.
let writes = 0;
const api = async (path, body) => {
  const post = body !== undefined;
  if (post) writes++;
  try {
    const r = await fetch(path, post ? {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    } : { cache: 'no-store' });
    const data = await r.json().catch(() => null);
    if (!r.ok) throw new Error(data?.error || `${r.status} ${r.statusText}`);
    if (!data) throw new Error(`The Studio's answer to ${path} couldn't be read`);
    return data;
  } finally {
    if (post) writes++;
  }
};
const clipUrl = (n) => `/media/clip/${encodeURIComponent(n)}.mp4`;
const isPiece = (n) => !!state.choom.clips[n]?.longPiece;  // a piece of a long move (only its joined move goes on the glass)
const sheetUrl = (n, v) => `/media/sheet/${encodeURIComponent(n)}.jpg?v=${v || 0}`;
const pictureUrl = (f) => `/media/picture/${encodeURIComponent(f)}`;
const short = (cid, n) => n.replace(`${cid}_`, '');
const secondsOf = (c) => c.seconds || ({ 124: 5, 141: 6, 175: 7, 243: 10, 294: 12, 362: 15 }[c.frames] || 5);

const state = {
  chooms: [], cid: null, choom: null, tab: 'review',
  reviewFilter: 'rendered', reviewLook: '', reviewShown: 40,
  planLook: null, options: [], picked: new Set(), edits: {}, jobs: [], minutesPerClip: 2.2,
  models: [], defaultModel: 'h3', plannedByModel: {},
};
try { Object.assign(state, JSON.parse(localStorage.getItem('glass-studio') || '{}'), { choom: null, options: [], picked: new Set(), edits: {}, jobs: [] }); } catch { /* fine without */ }
state.planLooks ||= {};  // the look last planned for, per Choom
// The address keeps the view (#optic/glass, #genesis/review/kept), so a view can be linked or reloaded.
const fromHash = () => {
  const [cid, tab, filter] = decodeURIComponent(location.hash.slice(1)).split('/');
  if (cid) state.cid = cid;
  if (['review', 'glass', 'plan', 'looks', 'places'].includes(tab)) state.tab = tab;
  if (['rendered', 'flagged', 'kept', 'dropped', 'all'].includes(filter)) state.reviewFilter = filter;
};
fromHash();
const remember = () => {
  const hash = `#${state.cid || ''}/${state.tab}${state.tab === 'review' ? `/${state.reviewFilter}` : ''}`;
  if (state.cid && location.hash !== hash) history.replaceState(null, '', hash);
  try { localStorage.setItem('glass-studio', JSON.stringify({ cid: state.cid, tab: state.tab, reviewFilter: state.reviewFilter, planLooks: state.planLooks })); } catch { /* fine without */ }
};

function toast(message, bad = false) {
  const t = $('#toast');
  t.textContent = message;
  t.className = `toast${bad ? ' bad' : ''}`;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, bad ? 7000 : 3500);
}
const attempt = (fn) => async (...args) => { try { return await fn(...args); } catch (e) { toast(e.message, true); } };

// Video models (studio/models.py): every clip records the one it renders with; new clips and re-rolls
// take the default from the Model menu. A clip from before the choice has none: H3 made it.
const modelInfo = (id) => state.models.find((m) => m.id === id) || { id, name: id, short: id, minutesPerClip: state.minutesPerClip };
const modelOf = (c) => c.model || (['planned', 'queued'].includes(c.status) ? state.defaultModel : 'h3');
const clipMinutes = (c) => (modelInfo(modelOf(c)).minutesPerClip || state.minutesPerClip) * (c.frames || 124) / 124;
function modelChoice(value, onchange, tip) {
  const s = el('select', { className: 'model-choice', tip, onchange: (e) => onchange(e.target.value) },
    ...state.models.map((m) => el('option', { value: m.id, selected: m.id === value }, m.short)));
  return s;
}
function renderModelPick() {
  const s = $('#modelSelect');
  s.replaceChildren(...state.models.map((m) => el('option', { value: m.id, selected: m.id === state.defaultModel },
    m.download ? `${m.name} (not downloaded)` : m.name)));
  const m = modelInfo(state.defaultModel);
  $('#modelPick').dataset.tip = `New clips and re-rolls render with ${m.name}. ${m.about || ''} Each planned clip can be switched in Plan & render before it renders; the Review cards and earlier takes say which model made them.`;
}
$('#modelSelect').addEventListener('change', attempt(async (e) => {
  const mid = e.target.value;
  const m = modelInfo(mid);
  const others = Object.entries(state.plannedByModel || {}).filter(([k, n]) => k !== mid && n);
  const count = others.reduce((a, [, n]) => a + n, 0);
  let planned = false;
  if (count) {
    planned = !!(await ask({
      title: `New clips render with ${m.name}`,
      text: `${count} clip${count === 1 ? ' is' : 's are'} planned now (all Chooms) on ${others.map(([k]) => modelInfo(k).name).join(' and ')}. Switch ${count === 1 ? 'it' : 'them'} to ${m.name} too? Queued clips keep theirs.`,
      ok: 'Switch them too', cancel: 'Leave them',
    }));
  }
  const r = await api('/api/models/default', { model: mid, planned });
  Object.assign(state, { models: r.models, defaultModel: r.default, plannedByModel: r.plannedByModel || {} });
  renderModelPick();
  toast(`New clips and re-rolls render with ${m.name}${r.switched ? `; ${r.switched} planned clip${r.switched === 1 ? '' : 's'} switched` : ''}${m.download ? `. It isn’t downloaded yet (${m.download} GB): python3 studio/studio.py models --download ${m.id}` : ''}`, !!m.download);
  if (state.cid) await refresh();
}));

// --- Chooms ---------------------------------------------------------------------------------------
async function loadChooms() {
  const data = await api('/api/chooms');
  state.chooms = data.chooms;
  state.minutesPerClip = data.minutesPerClip;
  state.cleanPrompt = data.cleanPrompt;
  Object.assign(state, { models: data.models || [], defaultModel: data.default || 'h3', plannedByModel: data.plannedByModel || {} });
  renderModelPick();
  const nav = $('#chooms');
  nav.replaceChildren(...state.chooms.map((c) => {
    const b = el('button', { type: 'button', onclick: attempt(() => openChoom(c.id)), tip: `${c.name}: ${c.onGlass} clips on the glass${c.counts.rendered ? `, ${c.counts.rendered} to review` : ''}${c.counts.planned ? `, ${c.counts.planned} planned` : ''}` },
      el('span', { className: 'swatch' }), c.name, el('small', {}, `${c.onGlass}`));
    b.style.setProperty('--c', c.color || '#9fb4ff');
    b.dataset.id = c.id;
    return b;
  }));
  if (!state.chooms.length) {
    $('#intro').replaceChildren(
      el('h2', {}, 'No Chooms here yet'),
      el('p', {}, 'Click ', el('b', {}, '+ New Choom'), ' to bring your first one to the glass: a picture of her is all it takes to start. ',
        'The guide is in studio/docs/tutorial-new-choom.md.'),
      el('p', { className: 'muted' }, 'Clips made before the Studio can be adopted with python3 studio/studio.py import.'));
    return;
  }
  openChoom(state.chooms.some((c) => c.id === state.cid) ? state.cid : state.chooms[0].id).catch((e) => toast(e.message, true));
}

async function openChoom(cid, keepScroll = false, background = false) {
  state.cid = cid;
  remember();
  const y = window.scrollY;
  const w = writes;
  const data = await api(`/api/choom/${cid}`);
  if (background && (w !== writes || cid !== state.cid)) return;  // an action answered meanwhile, with newer data
  state.choom = data;
  document.documentElement.style.setProperty('--tint', state.choom.color || '#9fb4ff');
  $$('#chooms button').forEach((b) => b.classList.toggle('on', b.dataset.id === cid));
  // Her tab counts what her glass plays now (it changes when a build lands, not when clips are placed).
  const { sequence, glass } = state.choom;
  const tab = $(`#chooms button[data-id="${cid}"] small`);
  if (tab) tab.textContent = `${sequence.length - glass.added.length + glass.removed.length}`;
  $('#intro').hidden = true;
  $('#choom').hidden = false;
  if (background && paneBusy()) {  // he's typing: the pane waits (renderLater), the header shows it's behind
    state.renderLater = true;
    renderHead();
    return;
  }
  state.renderLater = false;
  render();
  if (keepScroll) window.scrollTo(0, y);
}
// A background refresh (work started or ended, a clip landed): it never rebuilds a pane he's typing in.
const refresh = attempt(async () => { await openChoom(state.cid, true, true); });

// Fields the page rebuilds (look cards, Review notes, planned-clip edits): while one has focus or holds
// unsaved text, a background refresh leaves the pane alone and catches up when he leaves the field or
// saves, instead of wiping what he's writing.
const REBUILT = '#reviewGrid, #planned, #looksGrid, #drafts, #wishes, #library, #renderBox, #glassLooks, #placesGrid';
const TEXTY = 'textarea, select, input:not([type]), input[type="text"], input[type="search"], input[type="number"], input[type="time"]';
function paneBusy() {
  const pane = $(`.pane[data-pane="${state.tab}"]`);
  const live = (e) => !!(e && e.closest?.(REBUILT) && pane?.contains(e));
  const a = document.activeElement;
  return (a?.matches?.(TEXTY) && live(a)) || $$('[data-dirty]', pane || document).some(live);
}
document.addEventListener('input', (e) => { if (e.target.matches?.(TEXTY) && e.target.closest(REBUILT)) e.target.dataset.dirty = '1'; }, true);
document.addEventListener('focusout', () => setTimeout(renderLater, 0));
function renderLater() {
  if (!state.renderLater || paneBusy()) return;
  const y = window.scrollY;
  state.renderLater = false;
  render();
  window.scrollTo(0, y);
}
// Saved: its fields hold what the server has now, so they no longer hold back a refresh.
function markClean(root) {
  $$('[data-dirty]', root).forEach((e) => { delete e.dataset.dirty; });
  setTimeout(renderLater, 0);
}

function renderHead() {
  const c = state.choom;
  const counts = Object.values(c.clips).reduce((a, k) => ({ ...a, [k.status]: (a[k.status] || 0) + 1 }), {});
  $('#choomName').textContent = c.name;
  const retaken = c.glass.retaken || [];
  $('#choomLine').textContent = [
    c.glass.added.length || c.glass.removed.length
      ? `${c.sequence.length - c.glass.added.length + c.glass.removed.length} clips on the glass (${c.sequence.length} once built)`
      : `${c.sequence.length} clips on the glass`,
    retaken.length ? `${retaken.length} new take${retaken.length > 1 ? 's' : ''} not built yet` : null,
    `${Object.keys(c.looks).length} looks`,
    counts.rendered ? `${counts.rendered} to review` : null, counts.planned ? `${counts.planned} planned` : null,
    counts.queued ? queuedSummary(c) : null,
    state.renderLater ? 'newer changes show when you leave the field you’re editing or save it' : null,
  ].filter(Boolean).join(' · ');
}

function render() {
  renderHead();
  $$('#tabs button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tab === state.tab)));
  $$('.pane').forEach((p) => { p.hidden = p.dataset.pane !== state.tab; });
  const done = ({ review: renderReview, glass: renderGlass, plan: renderPlan, looks: renderLooks, places: renderPlaces })[state.tab]();
  done?.catch?.((e) => toast(e.message, true));
}

$$('#tabs button').forEach((b) => b.addEventListener('click', () => { state.tab = b.dataset.tab; remember(); render(); }));

// --- Review ---------------------------------------------------------------------------------------
function lookOptions(select, value, withAll) {
  const looks = lookOrder(state.choom.looks);
  select.replaceChildren(...(withAll ? [el('option', { value: '' }, 'All looks')] : []),
    ...looks.map((l) => el('option', { value: l, selected: l === value }, l)));
}

function renderReview() {
  // A refresh while he goes through cards with the keyboard keeps the card he's on.
  const focused = document.activeElement?.closest?.('#reviewGrid .card')?.dataset.name;
  fillReview();
  if (focused) focusCard(focused);
}

function fillReview() {
  lookOptions($('#reviewLook'), state.reviewLook, true);
  $$('#reviewFilter button').forEach((b) => b.classList.toggle('on', b.dataset.f === state.reviewFilter));
  const c = state.choom;
  const f = state.reviewFilter;
  const names = Object.keys(c.clips).filter((n) => {
    const k = c.clips[n];
    if (state.reviewLook && k.from !== state.reviewLook) return false;
    if (f === 'all') return k.status !== 'planned' && k.status !== 'queued';
    if (f === 'flagged') return (k.flags || []).length && ['rendered', 'kept'].includes(k.status);
    return k.status === f;
  }).sort((a, b) => (c.clips[b].rendered || '').localeCompare(c.clips[a].rendered || '') || a.localeCompare(b));
  const grid = $('#reviewGrid');
  if (!names.length) {
    grid.replaceChildren(el('div', { className: 'empty' },
      f === 'rendered' ? 'Nothing waiting for review. Plan some clips and render them, or look at the kept ones.' : 'No clips here.'));
    $('#reviewMore').replaceChildren();
    return;
  }
  grid.replaceChildren(...names.slice(0, state.reviewShown).map(reviewCard));
  $('#reviewMore').replaceChildren(names.length > state.reviewShown
    ? el('button', { className: 'ghost', type: 'button', onclick: () => { state.reviewShown += 40; renderReview(); } },
      `Show more (${names.length - state.reviewShown} left)`)
    : el('span', {}, `${names.length} clip${names.length === 1 ? '' : 's'}`));
}

const FLAG_TIPS = {
  background: 'The black around her lifts: fog, a glow or a flash rolling in',
  'push-in': 'She grows in the frame: the camera pushed in or zoomed',
  color: 'Her light or colour drifts from her picture (sometimes on purpose: a fade, a glow)',
  seam: "The last frame doesn't come back to the first: a jump each time it loops",
  cut: 'A sudden jump mid-clip: a new shot',
};

function reviewCard(name) {
  const c = state.choom.clips[name];
  const cid = state.cid;
  const hasSheet = !!c.checks;
  const sheet = el('div', { className: `sheet${hasSheet ? '' : ' missing'}`, tip: 'Eight frames, first to last. Click to play the clip' },
    hasSheet ? null : 'no sheet yet');
  if (hasSheet) sheet.style.backgroundImage = `url("${sheetUrl(name, c.rendered || c.changed)}")`;
  sheet.addEventListener('click', () => play(name));
  const note = el('input', { className: 'note', placeholder: 'note (why dropped, what to fix)', value: c.note || '' });
  // After a decision the grid is rebuilt; the keyboard stays on the next card (or this one, if it's
  // still shown), found by clip name, so K, D and R can follow one after another.
  const after = (keep) => {
    const next = card.nextElementSibling?.dataset.name || card.previousElementSibling?.dataset.name;
    render();
    focusCard(keep && $(`#reviewGrid .card[data-name="${CSS.escape(name)}"]`) ? name : next);
  };
  const decide = attempt(async (status) => {
    state.choom = (await api(`/api/choom/${cid}/status`, { names: [name], status, note: note.value })).choom;
    toast(`${short(cid, name)}: ${status}`);
    after(!(['rendered', 'flagged'].includes(state.reviewFilter) && status !== 'rendered'));
  });
  const reroll = attempt(async () => {
    state.choom = (await api(`/api/choom/${cid}/reroll`, { names: [name] })).choom;
    toast(`${short(cid, name)} planned again with a new seed on ${modelInfo(modelOf(state.choom.clips[name])).name}; render it from Plan & render`);
    after(false);
  });
  const card = el('article', { className: `card ${c.status}`, tabIndex: 0 },
    sheet,
    el('div', { className: 'card-body' },
      el('div', { className: 'card-title' },
        el('code', {}, short(cid, name)),
        el('span', { className: 'tag' }, c.from === c.to ? c.from : `${c.from} → ${c.to}`),
        el('span', { className: `tag status-${c.status}` }, c.status),
        `${secondsOf(c)} s`,
        modelOf(c) !== 'h3' ? el('span', { className: 'tag model', tip: `Made with ${modelInfo(modelOf(c)).name}` }, modelInfo(modelOf(c)).short) : null,
        ...(c.flags || []).map((f) => el('span', { className: 'tag flag', tip: FLAG_TIPS[f] || f }, f)),
        state.choom.sequence.includes(name) ? el('span', { className: 'tag' }, 'on the glass') : null),
      el('p', { className: 'action' }, c.action || '(prompt not recorded)'),
      takesRow(name),
      el('div', { className: 'card-buttons' },
        el('button', { className: 'keep', type: 'button', onclick: () => decide('kept'), tip: 'Keep it (K): it can go on the glass' }, 'Keep'),
        el('button', { className: 'drop', type: 'button', onclick: () => decide('dropped'), tip: 'Drop it (D): it stays in her project, off the glass' }, 'Drop'),
        el('button', { type: 'button', onclick: reroll, tip: 'Re-roll (R): plan it again with a new seed (edit the wording first if you like); the old take is kept' }, 'Re-roll'),
        note)));
  card.dataset.name = name;
  card.addEventListener('keydown', (e) => {
    if (e.target === note) return;
    const k = e.key.toLowerCase();
    if (k === 'k') decide('kept');
    else if (k === 'd') decide('dropped');
    else if (k === 'r') reroll();
    else if (k === ' ') { e.preventDefault(); play(name); }
    else if (k === 'arrowright' || k === 'arrowdown' || k === 'j') { e.preventDefault(); card.nextElementSibling?.focus(); }
    else if (k === 'arrowleft' || k === 'arrowup') { e.preventDefault(); card.previousElementSibling?.focus(); }
  });
  return card;
}

// Earlier takes of a re-rolled clip whose files are still in clips/takes/: watch one, or bring it back
// (project.use_take: it becomes the clip again, with its seed, status and note; the one it replaces
// becomes a take; its sheet is made again).
function takesRow(name) {
  const c = state.choom.clips[name];
  const takes = state.choom.takes?.[name] || [];
  if (!takes.length || !['rendered', 'kept', 'dropped'].includes(c.status)) return null;
  const cid = state.cid;
  return el('div', { className: 'takes' }, el('span', { className: 'muted' }, 'Earlier takes:'),
    ...takes.map(([i, file]) => {
      const h = c.history[i] || {};
      const label = `take ${i + 1}${h.status ? ` (${h.status}, ${modelInfo(h.model || 'h3').short})` : ` (${modelInfo(h.model || 'h3').short})`}`;
      return el('span', { className: 'take' },
        el('button', { className: 'ghost small', type: 'button', onclick: () => play(name, `/media/take/${encodeURIComponent(file)}`, `${short(cid, name)}, ${label}`), tip: `Watch ${label}${h.note ? `: ${h.note}` : ''}` }, `▶ ${label}`),
        el('button', {
          className: 'ghost small', type: 'button', tip: `Make ${label} the clip again (seed ${h.seed ?? '?'}); the take you have now goes to the earlier takes`,
          onclick: attempt(async () => {
            const r = await api(`/api/choom/${cid}/take`, { name, index: i });
            state.choom = r.choom;
            toast(`${short(cid, name)}: ${label} is back (${r.status}); its sheet is being made again`);
            render();
            focusCard(name);
          }),
        }, 'Use it'));
    }));
}

function focusCard(name) {
  const card = name && $(`#reviewGrid .card[data-name="${CSS.escape(name)}"]`);
  if (card) card.focus();
}

$$('#reviewFilter button').forEach((b) => b.addEventListener('click', () => {
  state.reviewFilter = b.dataset.f; state.reviewShown = 40; remember(); renderReview();
}));
$('#reviewLook').addEventListener('change', (e) => { state.reviewLook = e.target.value; state.reviewShown = 40; renderReview(); });
$('#makeSheets').addEventListener('click', attempt(async () => {
  const c = state.choom;
  const names = Object.keys(c.clips).filter((n) => !c.clips[n].checks && ['rendered', 'kept', 'dropped'].includes(c.clips[n].status));
  if (!names.length) return toast('Every clip has its sheet');
  await api('/api/review', { choom: state.cid, clips: names });
  toast(`Making ${names.length} sheets (about ${Math.max(1, Math.round(names.length / 6))} s each batch); they appear as they finish`);
  pollJobs();
}));

function play(name, url = clipUrl(name), label = name) {
  const v = $('#playerVideo');
  v.src = url;
  $('#playerName').textContent = label;
  $('#player').showModal();
  v.play().catch(() => {});
}
$('#playerClose').addEventListener('click', () => $('#player').close());
$('#player').addEventListener('close', () => { const v = $('#playerVideo'); v.pause(); v.removeAttribute('src'); v.load(); });

// --- On the glass (drag and drop) -----------------------------------------------------------------
// Her looks in a sensible order: main, relaxed, outfits, full body (hers, then her outfits'), asleep.
const rank = (l) => (l === 'main' ? 0 : l === 'relaxed' ? 1 : l === 'full' ? 3 : l.startsWith('full@') ? 3.5 : l === 'asleep' ? 4 : 2);
const lookOrder = (looks) => Object.keys(looks).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));

function renderGlass() {
  const c = state.choom;
  const bar = $('#buildBar');
  const { added, removed, retaken = [] } = c.glass;
  const pending = added.length + removed.length + retaken.length;
  const building = state.jobs.some((j) => j.kind === 'build' && j.status === 'running' && j.args.choom === state.cid);
  // A re-roll kept (or an earlier take brought back) keeps its name and its place on the glass, but the
  // glass plays the take it was built from until she's built again.
  const changes = (pending
    ? `Not built yet: ${[`${added.length} to add`, `${removed.length} to take off`,
      retaken.length ? `${retaken.length} with a new take (${retaken.map((n) => short(state.cid, n)).join(', ')}): the glass plays the old take until she’s built` : null].filter(Boolean).join(', ')}.`
    : 'The glass shows this sequence.')
    + (building ? ' A build is running now; changes made since it started go in with the next one.' : '');
  const build = el('button', { className: 'primary', type: 'button', disabled: !!c.problems.length || !pending, tip: 'Cut-outs, depth and reliefs for new clips (only new ones are encoded), then the glass reloads once nobody is talking' },
    'Build and put on the glass');
  const startBuild = (body) => attempt(async () => {
    const r = await api('/api/build', { choom: state.cid, ...body });
    const j = r.job;
    const when = j.after ? 'after the render' : j.not_before > Date.now() / 1000 ? `at ${clock(j.not_before)}` : '';
    toast(r.already ? `A build for her is already waiting${when ? ` (now ${when})` : ''}; it reads her sequence when it starts, so it includes this`
      : when ? `Build scheduled ${when}; it reads her sequence when it starts`
        : startWords(r, 'Building: cut-outs, depth and reliefs for the new clips, then the glass reloads when she is quiet'));
    pollJobs();
  })();
  build.addEventListener('click', () => startBuild({}));
  const buildAt = el('input', { type: 'time', value: '23:00', tip: 'Build at this time' });
  const renderAhead = state.jobs.some((j) => j.kind === 'render' && ['waiting', 'running', 'paused'].includes(j.status));
  const buildBox = el('div', { className: 'build-actions' }, build,
    el('div', { className: 'row' },
      el('span', { className: 'muted' }, 'or at'), buildAt,
      el('button', { className: 'ghost', type: 'button', disabled: !!c.problems.length, tip: 'Build at this time (tonight, say); the GPU takes turns, so it waits for any render running then', onclick: () => {
        const [h, m] = buildAt.value.split(':').map(Number);
        const t = new Date(); t.setHours(h, m, 0, 0);
        if (t < new Date()) t.setDate(t.getDate() + 1);
        startBuild({ at: Math.round(t / 1000) });
      } }, 'Schedule'),
      renderAhead ? el('button', { className: 'ghost', type: 'button', disabled: !!c.problems.length, tip: 'Build as soon as the render waiting or running now has finished', onclick: () => startBuild({ after: 'render' }) }, 'After the render') : null));
  const scheduled = state.jobs.find((j) => j.kind === 'build' && j.status === 'waiting' && j.args.choom === state.cid);
  const home = c.looks.relaxed ? el('label', { className: 'muted home-pose', tip: 'The pose she falls asleep from, wakes into and changes clothes in (Aloy keeps her hand down: relaxed). Clips planned from now on take it; built clips at the next build' },
    'Home pose ', el('select', { onchange: attempt(async (e) => {
      state.choom = (await api(`/api/choom/${state.cid}/home`, { pose: e.target.value })).choom;
      toast(`Her home pose is ${e.target.value}; build to put it on the glass`);
    }) }, ...['main', 'relaxed'].map((v) => el('option', { value: v, selected: (c.home || 'main') === v }, v)))) : null;
  if (!c.inManifest) {
    const hasMain = !!c.looks.main?.picture;
    const kept = c.sequence.length;
    const still = el('button', { className: 'primary', type: 'button', disabled: !hasMain, tip: 'Make her still relief (cut-out, depth, mouth) and add her to the glass; her clips replace it once built' }, 'Put her on the glass');
    still.addEventListener('click', attempt(async () => {
      await api('/api/still', { choom: state.cid });
      toast('Making her still relief (cut-out, depth, mouth); the glass reloads with her when it is quiet');
      pollJobs();
    }));
    bar.replaceChildren(el('div', { className: 'changes' }, el('div', {}, `${c.name} isn't on the glass yet.`),
      el('ol', { className: 'steps' },
        el('li', { className: hasMain ? 'done' : '' }, 'Pick her main picture (Looks).'),
        el('li', {}, 'Put her on the glass: her still relief, so the glass knows her.'),
        el('li', { className: kept ? 'done' : '' }, 'Plan Essentials and quiet moments for her main look, render, keep the good ones.'),
        el('li', {}, 'Build: her clips replace the still picture.'))), still);
    $('#glassLooks').replaceChildren();
    if (!Object.keys(c.clips).length) return;
  } else bar.replaceChildren(
    el('div', { className: 'changes' }, el('div', {}, changes),
      ...c.problems.map((p) => el('div', { className: 'problem' }, p)),
      ...readinessWarnings(),
      scheduled ? el('div', { className: 'muted' }, `A build is waiting${scheduled.after ? ' for the render to finish' : scheduled.not_before > Date.now() / 1000 ? ` for ${clock(scheduled.not_before)}` : ' for the GPU'}.`) : null,
      c.built ? el('div', { className: 'muted' }, `Last built ${c.built.time.replace('T', ' ')} (${c.built.clips} clips, ${c.built.minutes} min)`) : null,
      home),
    buildBox);

  const looks = lookOrder(c.looks);
  $('#glassLooks').replaceChildren(songsBlock() || '', ...looks.map((look) => {
    const on = c.sequence.filter((n) => c.clips[n]?.from === look);
    // A long move's pieces are kept in Review only to be joined; the joined move goes on the glass, not them.
    const off = Object.keys(c.clips).filter((n) => c.clips[n].from === look && c.clips[n].status === 'kept' && !c.sequence.includes(n) && !isPiece(n)).sort();
    const s = c.stats[look] || { onGlass: 0, quiet: 0, minutes: 0 };
    const pic = c.looks[look].picture;
    const allOn = off.length ? el('button', {
      className: 'ghost small', type: 'button', tip: `Put all ${off.length} kept clips of this look on the glass`,
      onclick: attempt(async () => {
        state.choom = (await api(`/api/choom/${state.cid}/place`, { names: off, on: true })).choom;
        toast(`${off.length} clips added to ${look}; build to put them on the glass`);
        renderGlass();
      }),
    }, `Put all ${off.length} on the glass`) : null;
    return el('div', { className: 'look-block', 'data-look': look },
      el('div', { className: 'look-head' },
        pic ? el('img', { src: pictureUrl(pic), alt: '', loading: 'lazy' }) : null,
        el('h3', {}, look),
        el('span', { className: 'stat' }, `${s.onGlass} on the glass · ${s.quiet} quiet moments · ${s.minutes} min before one repeats`),
        readinessLine(look),
        allOn,
        fullShareControl(look, s)),
      el('div', { className: 'lane-label' }, 'On the glass'),
      lane(look, on, true),
      el('div', { className: 'lane-label' }, `Kept, not on the glass (${off.length})`),
      lane(look, off, false));
  }));
}

// Her songs, the lounge shows (tools/songs/): each a whole song in one clip from gone to gone, made by the
// song job, not here. They belong to no look, so the looks above never listed them (Donny, Dec 9: he looked
// for Just The Echo and couldn't find it). Double-click plays one with its sound.
// Dec 10: songs on their way come here too: made overnight and waiting for his review (double-click to watch,
// On the glass to approve), and what the night's song will be (studio/songs.py, from her song wishes).
function songsBlock() {
  const c = state.choom, sg = c.songs;
  const names = Object.keys(c.clips).filter((n) => (c.clips[n].moods || []).includes('song')).sort();
  if (!names.length && !sg) return null;
  const titleOf = (n) => { const w = n.replace(`${state.cid}_song_`, ''); return c.moveNames?.[w]?.name || w; };
  const onGlass = names.filter((n) => c.sequence.includes(n)).length;
  const outfitName = (k) => sg?.outfits?.[k]?.name || k;
  const waiting = sg?.waiting || [];
  const approving = (sid) => (sg?.jobs || []).some((j) => j.args.sid === sid && j.args.approve);
  const n = sg?.nightly;
  const tonight = !n ? '' : !n.auto ? 'the night\'s song is off (studio.json songs.auto)'
    : n.next ? `tonight at ${n.at}: “${n.next.title}” in her ${outfitName(n.next.outfit)} (her latest song wish), if the GPU is free then`
      : `tonight at ${n.at}: no song (${n.why})`;
  const last = n?.last?.said ? ` · last night (${n.last.day}): ${n.last.said}` : '';
  return el('div', { className: 'look-block' },
    el('div', { className: 'look-head' },
      el('h3', {}, 'songs'),
      el('span', { className: 'stat' }, `the lounge shows · ${onGlass} of ${names.length} on the glass · she asks for one with glass_move ("sing ${names.length ? titleOf(names[0]) : 'a song'}") · ${tonight}${last}`)),
    waiting.length ? el('div', { className: 'lane-label' }, `Made, waiting for your review (${waiting.length}): double-click to watch, then press “Put on the glass” under it (the Build button above is for her clips, not her songs)`) : null,
    waiting.length ? el('div', { className: 'lane songs' }, ...waiting.map((w) => songReview(w, outfitName(w.outfit), approving(w.sid)))) : null,
    names.length ? el('div', { className: 'lane on songs' }, ...names.map((n) => songTile(n, titleOf(n)))) : null);
}

function songReview(w, outfit, approving) {
  const t = el('div', {
    className: 'tile song',
    tip: `${w.title} · in her ${outfit} · finished ${w.finished}\nDouble-click to watch it with its sound (also in Videos > Glass shows)`,
  });
  t.style.backgroundImage = `url("${sheetUrl(`${state.cid}_song_${w.sid}`, w.finished)}")`;
  t.addEventListener('dblclick', () => play(w.sid, `/media/song/${encodeURIComponent(w.sid)}.mp4`, w.title));
  const approve = el('button', { type: 'button', className: 'primary', disabled: approving,
    tip: 'Put it on the glass: its glass clip, cut-out and relief (a few minutes on the GPU), then the glass reloads when she is quiet' },
    approving ? 'Going on…' : 'Put on the glass');
  approve.addEventListener('click', attempt(async () => {
    const r = await api('/api/song', { sid: w.sid, approve: true });
    toast(startWords(r, `“${w.title}” is going on the glass; it reloads when she is quiet`));
    pollJobs();
    openChoom(state.cid, true);
  }));
  return el('div', { className: 'song-item' }, t, el('span', { className: 'song-title' }, w.title),
    w.notReady ? el('span', { className: 'song-warn' }, `not ready: ${w.notReady}`) : null, approve);
}

function songTile(name, title) {
  const k = state.choom.clips[name];
  const secs = Math.round(secondsOf(k));
  const on = state.choom.sequence.includes(name);
  const t = el('div', {
    className: 'tile song',
    tip: `${title} · ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')} · ${on ? 'on the glass' : 'not on the glass yet'}\nDouble-click to watch it with its sound`,
  });
  t.style.backgroundImage = `url("${sheetUrl(name, k.changed || k.rendered)}")`;
  t.addEventListener('dblclick', () => play(name, clipUrl(name), title));  // no hover preview: a song is ~200 MB
  return el('div', { className: 'song-item' }, t, el('span', { className: 'song-title' }, title));
}

// --- Places (Dec 10): Donny wanted the lounge's clips seen and approved in the Studio, and her other places
// in one view too. The lounge is a show, made outside the looks: her lounge closet (stage outfits, five views
// each, songs/pictures/<outfit>/set.json) and her songs (made at night by the song job, studio/songs.py).
function renderPlaces() {
  const c = state.choom, sg = c.songs;
  const cards = [];
  if (sg) cards.push(loungeCard(sg));
  cards.push(...placeCards());
  $('#placesGrid').replaceChildren(...(cards.length ? cards : [el('p', { className: 'muted' }, `${c.name} has no places here yet.`)]));
}

// Her other places: the looks with an activity (`does`): somewhere she goes and stays a while (the patio, by her
// campfire, at the fence), with the clothes she wears only there (patio@coolstargazecardigan) on the same card.
// The card gathers what the other tabs show look by look; its buttons open them on this place.
const SEAT_WORDS = { circle: 'campfire circle seat, facing the fire', circleside: 'campfire circle seat, turned to the side' };
function placeCards() {
  const c = state.choom;
  const bases = [...new Set(Object.keys(c.looks).filter((l) => c.looks[l].does).map((l) => l.split('@')[0]))].sort();
  return bases.map((base) => {
    const looks = Object.keys(c.looks).filter((l) => l.split('@')[0] === base).sort((a, b) => a.length - b.length || a.localeCompare(b));
    const mine = (n) => looks.includes(c.clips[n].from) || looks.includes(c.clips[n].to);
    const clips = Object.keys(c.clips).filter(mine);
    const count = (st) => clips.filter((n) => c.clips[n].status === st).length;
    const onGlass = clips.filter((n) => c.sequence.includes(n)).length;
    const ways = clips.filter((n) => looks.includes(c.clips[n].to) !== looks.includes(c.clips[n].from));
    const there = ways.filter((n) => looks.includes(c.clips[n].to)).length, back = ways.length - there;
    const warns = (c.readiness?.warnings || []).filter((w) => looks.includes(w.split(':')[0]));
    const go = (tab, look) => () => {
      if (tab === 'review') { state.reviewLook = look; state.reviewFilter = count('rendered') ? 'rendered' : 'all'; state.reviewShown = 40; }
      if (tab === 'plan') state.planLooks[state.cid] = look;
      state.tab = tab; remember(); render();
      if (tab === 'glass') setTimeout(() => $(`#glassLooks [data-look="${CSS.escape(look)}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
    };
    const clothes = looks.map((l) => {
      const o = l.split('@')[1];
      const n = clips.filter((k) => c.clips[k].from === l).length;
      const pic = c.looks[l].picture;
      return el('figure', { className: 'stage-view', tip: `${o ? `${o}: ${c.looks[l].wearing || 'clothes worn only here'}` : 'her clothes when she comes here'} · ${n} clips\nClick to see it full size` },
        pic ? el('img', { src: pictureUrl(pic), alt: l, loading: 'lazy', onclick: () => window.open(pictureUrl(pic)) }) : el('div', { className: 'empty' }, 'no picture'),
        el('figcaption', {}, `${o || 'as she arrives'} · ${n} clips`));
    });
    const btn = (label, tab, tip) => el('button', { type: 'button', className: 'ghost', onclick: go(tab, base), tip }, label);
    return el('div', { className: 'place-card' },
      el('div', { className: 'look-head' }, el('h3', {}, SEAT_WORDS[base] || base),
        el('span', { className: 'stat' }, [`${onGlass} clips on the glass`, `${count('kept')} kept`, count('rendered') ? `${count('rendered')} to review` : null,
          count('planned') ? `${count('planned')} planned` : null, count('queued') ? `${count('queued')} rendering` : null,
          `ways there ${there}, back ${back}`].filter(Boolean).join(' · '))),
      el('p', { className: 'muted place-does' }, c.looks[base].does),
      el('div', { className: 'lane-label' }, looks.length > 1 ? `Clothes there (${looks.length})` : 'Her picture there'),
      el('div', { className: 'stage-views' }, ...clothes),
      ...warns.map((w) => el('div', { className: 'problem' }, w)),
      el('div', { className: 'row place-actions' },
        btn('Review', 'review', 'Review this place\'s clips (to review first, else all of them)'),
        btn('On the glass', 'glass', 'Which of its clips she plays on the glass'),
        btn('Plan & render', 'plan', 'Plan new clips for this place')));
  });
}

function loungeCard(sg) {
  const c = state.choom;
  const day = (t) => new Date(t).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  const title = (sid) => c.moveNames?.[sid]?.name || sg.wished.find((w) => w.sid === sid)?.title || sid;
  const settle = (w, made) => attempt(async () => {
    state.choom = (await api(`/api/choom/${state.cid}/wish`, { kind: w.kind, what: w.what, made })).choom;
    toast(made ? `“${w.what}” is on her list of wishes that came true` : `“${w.what}” is off her list`);
    render();
  });
  const outfits = Object.entries(sg.outfits).map(([key, o]) => el('div', { className: 'stage-outfit' },
    el('div', { className: 'stage-name' }, el('b', {}, o.name), ` · ${o.wearing}`,
      el('span', { className: 'muted' }, o.songs.length ? ` · sung in it: ${o.songs.map(title).join(', ')}` : ' · no songs in it yet')),
    el('div', { className: 'stage-views' }, ...o.views.map((v) => {
      const url = `/media/lounge/${encodeURIComponent(key)}/${encodeURIComponent(v.file)}?v=${v.stamp}`;
      return el('figure', { className: 'stage-view', tip: `${v.words}${v.songs.length ? ` · used in ${v.songs.map(title).join(', ')}` : ''}\nClick to see it full size` },
        el('img', { src: url, alt: `${o.name}, ${v.view}`, loading: 'lazy', onclick: () => window.open(url) }),
        el('figcaption', {}, v.words));
    })),
    stageTakes(key, sg, o),
    o.about ? el('details', { className: 'stage-about' }, el('summary', {}, 'how it was made'), el('p', { className: 'muted' }, o.about)) : null));
  const stageWishes = (c.wishes || []).filter((w) => w.kind === 'stage');
  const songWishes = (c.wishes || []).filter((w) => w.kind === 'song');
  const outfitName = (k) => sg.outfits[k]?.name || k;
  const onGlass = Object.keys(c.clips).filter((n) => (c.clips[n].moods || []).includes('song')).sort();
  const approving = (sid) => (sg.jobs || []).some((j) => j.args.sid === sid && j.args.approve);
  const making = (sg.jobs || []).filter((j) => !j.args.approve);
  const n = sg.nightly;
  const tonight = !n.auto ? 'The night\'s song is off (studio.json songs.auto).'
    : n.next ? `Tonight at ${n.at}: “${n.next.title}” in her ${outfitName(n.next.outfit)} (her latest song wish), if the GPU is free then.`
      : `Tonight at ${n.at}: no song (${n.why}).`;
  // A song wish is made when its song is on the glass: until then the night's song renders it from her list, so
  // "Made it" there would take it off (Dec 20: pressed after making the song's dress, the song lost its night).
  const songNotYet = (w) => w.kind === 'song' && w.song && !onGlass.includes(`${state.cid}_song_${w.song}`);
  // Her clothes for a song from any of her wishes for it (two wishes for one song, worded differently).
  const songOutfit = (w) => w.outfit || songWishes.find((x) => x.song && x.song === w.song && x.outfit)?.outfit;
  const wishRow = (w, extra, first) => el('div', { className: 'wish' },
    el('span', {}, el('b', {}, `“${w.what}”`), ` · asked ${w.times > 1 ? `${w.times} times, last ` : ''}${day(w.last)}${extra || ''}`),
    first || null,
    songNotYet(w) ? null : el('button', { type: 'button', className: 'ghost', onclick: settle(w, true), tip: 'It\'s made: off her list, onto the list of wishes that came true' }, 'Made it'),
    el('button', { type: 'button', className: 'ghost', onclick: settle(w, false), tip: songNotYet(w) ? 'It won\'t be sung: take it off her list (the night\'s song renders what is on it). It comes off as made once it is on the glass and you mark it' : 'It won\'t be made: take it off her list' }, 'Let go'));
  return el('div', { className: 'place-card' },
    el('div', { className: 'look-head' }, el('h3', {}, 'The lounge'),
      el('span', { className: 'stat' }, `a show · ${Object.keys(sg.outfits).length} stage outfits · ${onGlass.length} songs on the glass`)),
    el('div', { className: 'lane-label' }, 'Her lounge closet'),
    ...outfits,
    stageWishes.length ? el('div', { className: 'lane-label' }, `Her wishes for stage clothes (${stageWishes.length})`) : null,
    stageWishes.length ? el('div', { className: 'wishes' }, ...stageWishes.map((w) => wishRow(w, '', el('button', {
      type: 'button', className: 'ghost', onclick: () => stageFromWish(w), tip: 'Start this stage outfit below, with her words as what she wears (edit them for Klein first)' }, 'Make it')))) : null,
    ...Object.entries(sg.making || {}).filter(([, m]) => !m.inCloset).map(([key, m]) => stageMaking(key, m, sg)),
    stageForm(),
    el('div', { className: 'lane-label' }, 'Songs'),
    el('p', { className: 'muted' }, tonight, n.last?.said ? ` Last night (${n.last.day}): ${n.last.said}.` : ''),
    making.length ? el('p', {}, ...making.map((j) => `Making now: “${j.args.title}” in her ${outfitName(j.args.outfit)} (${j.status}, see the work list).`)) : null,
    sg.waiting.length ? el('div', { className: 'lane-label' }, `Made, waiting for your review (${sg.waiting.length}): double-click to watch, then press “Put on the glass” under it`) : null,
    sg.waiting.length ? el('div', { className: 'lane songs' }, ...sg.waiting.map((w) => songReview(w, outfitName(w.outfit), approving(w.sid)))) : null,
    onGlass.length ? el('div', { className: 'lane-label' }, `On the glass (${onGlass.length})`) : null,
    onGlass.length ? el('div', { className: 'lane on songs' }, ...onGlass.map((name) => songTile(name, title(name.replace(`${state.cid}_song_`, ''))))) : null,
    songWishes.length ? el('div', { className: 'lane-label' }, `Her song wishes (${songWishes.length})`) : null,
    songWishes.length ? el('div', { className: 'wishes' }, ...songWishes.map((w) => wishRow(w,
      songOutfit(w) ? ` · in her ${outfitName(songOutfit(w))}${songNotYet(w) ? ' · the night\'s song makes it' : ''}` : w.needs_outfit ? ' · in new clothes she describes: the song waits until they are in her lounge closet' : '',
      w.needs_outfit && !songOutfit(w) ? el('button', { type: 'button', className: 'ghost', onclick: () => stageFromWish(w),
        tip: 'Start these clothes as a new stage outfit, with her words as what she wears (edit them for Klein: only the clothes). When you add them to her lounge closet, this song is set to be sung in them' }, 'Make its clothes') : null))) : null);
}

// --- Her stage clothes, made here (Dec 12; studio/stage.py). Until now they were made by hand with Claude, and
// Donny had no way to make the gown Genesis wished for. Three steps: Klein drafts of her in the new clothes
// (pick one), takes of each view he ticks (pick one each, with a sheet of her hands enlarged), then into her
// lounge closet. An outfit she has gets more views, or a new take of one, by the last two steps.
const stageUrl = (key, file, v) => `/media/lounge/${encodeURIComponent(key)}/${file.split('/').map(encodeURIComponent).join('/')}${v ? `?v=${v}` : ''}`;
const stageDo = (body, done) => attempt(async () => {
  // A body given as a function is read at the click: what he typed or ticked since the card was drawn.
  const r = await api('/api/stage', { choom: state.cid, ...(typeof body === 'function' ? body() : body) });
  state.choom = r.choom;
  if (done) done(r);
  $$('#placesGrid [data-dirty]').forEach((e) => { delete e.dataset.dirty; });
  render();
  if (r.job) pollJobs();
});
const stageBusy = (key) => state.jobs.some((j) => j.kind === 'stage' && j.args.key === key && LIVE.includes(j.status));
state.stageTicks = {};   // views ticked per outfit, kept through a redraw
state.stageNew = { name: '', wearing: '', wish: '' };
function stageFromWish(w) {
  const titled = w.what.match(/^([^:—]{3,60})[:—]\s*([\s\S]+)$/);
  const first = w.what.split(/[.—:]/)[0].replace(/\bfor the lounge\b/i, '').trim();
  state.stageNew = { name: (titled ? titled[1] : first).replace(/^(a|an|the)\s+/i, '').slice(0, 40).trim(), wearing: w.what, wish: w.what };
  render();
  setTimeout(() => { const f = $('#stageNew'); if (f) { f.open = true; f.scrollIntoView({ behavior: 'smooth', block: 'center' }); } }, 50);
}
function stageForm() {
  const n = state.stageNew;
  const name = el('input', { value: n.name, placeholder: 'forest green gown', oninput: () => { n.name = name.value; } });
  const wearing = el('textarea', { rows: 4, value: n.wearing, placeholder: 'a deep forest-green velvet gown, floor length, with long fitted sleeves and a high neck', oninput: () => { n.wearing = wearing.value; } });
  return el('details', { id: 'stageNew', className: 'stage-new', open: !!(n.name || n.wearing) },
    el('summary', {}, '+ New stage outfit'),
    el('p', { className: 'hint' }, 'Step 1 of 3. Klein changes only her clothes on the velvet gown\'s lounge picture, so every stage outfit has the same lounge, light and framing. ',
      'Say the clothes plainly, as things to see (colour, cloth, length, sleeves, neckline); leave out what can\'t be seen ("the green of old library leather"). You get three drafts to pick from.'),
    el('label', { tip: 'What she\'ll call it; she names it in a song wish ("sing … in my forest green gown"). Its letters become its folder name' }, 'Name', name),
    el('label', { tip: 'Klein reads this after "she now wears". Starts with a or an' }, 'She wears', wearing),
    el('div', { className: 'row' },
      el('button', { type: 'button', onclick: stageDo(() => ({ action: 'new', name: n.name, wearing: n.wearing, wish: n.wish }), () => { state.stageNew = { name: '', wearing: '', wish: '' }; toast('Klein is making three drafts of her in the new clothes; they show up here (after any render ahead of it)'); }),
        tip: 'Three drafts of her in these clothes, about a minute once the GPU is free' }, 'Make pictures')));
}
// The views to tick for an outfit, and the takes waiting for his pick.
function stageViewsPicker(key, m, sg, have) {
  const ticks = state.stageTicks[key] || (state.stageTicks[key] = new Set());
  const all = Object.entries(sg.views || {}).filter(([v]) => v !== 'standing');
  const boxes = all.map(([v, info]) => {
    const box = el('input', { type: 'checkbox', checked: ticks.has(v), onchange: () => { if (box.checked) ticks.add(v); else ticks.delete(v); } });
    return el('label', { className: 'stage-tick', tip: `${info.about}${info.new ? '\nNew on Dec 12: not sung in yet. Try it in a short test song before a whole night uses it' : ''}${have.includes(v) ? '\nShe has this view: ticking it makes new takes of it' : ''}` },
      box, ` ${v}${have.includes(v) ? ' ✓' : ''}${info.new ? ' (new)' : ''}`);
  });
  const busy = stageBusy(key);
  return el('div', { className: 'stage-ticks' }, ...boxes,
    el('button', { type: 'button', className: 'ghost', disabled: busy, onclick: stageDo(() => ({ action: 'views', key, views: [...ticks] }), () => { ticks.clear(); toast('Klein is making two takes of each view ticked; they show up here'); }),
      tip: 'Two takes of each view ticked, about a minute a view. ✓ = she has it (new takes of it); (new) = a view added Dec 12' }, busy ? 'Klein is on it…' : 'Make takes'));
}
function stageTakeRows(key, m, sg) {
  const takes = Object.entries(m.takes || {}).filter(([, files]) => files.length);
  if (!takes.length) return [];
  return [
    ...takes.map(([view, files]) => el('div', { className: 'stage-takes' },
      el('div', { className: 'stage-name' }, el('b', {}, view), ` · ${sg.views?.[view]?.about || ''}`,
        (m.picks || {})[view] && files.includes(m.picks[view]) ? null : el('span', { className: 'muted' }, m.picks?.[view] ? ' · keeps the one she has unless you pick' : ' · none picked: left out'),
        ' ', el('button', { type: 'button', className: 'ghost small', disabled: stageBusy(key), onclick: stageDo({ action: 'views', key, views: [view], count: 3 }, () => toast(`Klein is making three more takes of ${view}`)),
          tip: `Three more takes of this view only (${view}); the ones here stay` }, 'More takes of this view')),
      stageFixRow(key, view, files),
      el('div', { className: 'stage-views' }, ...files.map((f) => {
        const on = m.picks?.[view] === f;
        return el('figure', { className: `stage-view${on ? ' picked' : ''}` },
          el('img', { src: stageUrl(key, f), alt: `${view} take`, loading: 'lazy', onclick: () => window.open(stageUrl(key, f)), title: 'Click to see it full size: look at her arms and hands' }),
          el('button', { type: 'button', className: 'ghost small', onclick: stageDo({ action: 'pick', key, view, file: on ? '' : f }), tip: on ? 'Picked. Click to un-pick' : 'Use this take for the view' }, on ? '✓ picked' : 'Use this one'),
          el('button', { type: 'button', className: 'ghost small', onclick: () => { state.stageFix = { key, view, file: f, which: state.stageFix?.which || 'the hand that holds the microphone' }; render(); },
            tip: 'You like this take but one hand is wrong (an extra finger, a thumb on the wrong side): Klein redraws that hand only and leaves the rest' }, 'Fix this take'));
      })))),
    m.hands ? el('p', {}, el('a', { href: stageUrl(key, 'hands_takes.png', m.hands), target: '_blank', rel: 'noopener' }, 'Every hand in these pictures, enlarged'),
      el('span', { className: 'muted' }, ' · count the fingers before you pick (a six-finger hand sang a minute of Soft As The Night). A hand the finder missed isn\'t on the sheet: look at the picture itself.')) : null,
  ];
}
// A take he likes but for one hand: say which hand, and Klein redraws it only (three takes, added to the view's row).
function stageFixRow(key, view, files) {
  const fx = state.stageFix;
  if (!fx || fx.key !== key || fx.view !== view || !files.includes(fx.file)) return null;
  const which = el('input', { value: fx.which, oninput: () => { fx.which = which.value; } });
  return el('div', { className: 'stage-fix' },
    el('span', {}, `Fix take ${files.indexOf(fx.file) + 1} of ${view}. Which hand, or what to change? `),
    which,
    el('button', { type: 'button', disabled: stageBusy(key), onclick: stageDo(() => ({ action: 'fixhand', key, view, file: fx.file, which: fx.which }), () => { state.stageFix = null; toast('Klein is redrawing that hand: three takes, added to this row'); }),
      tip: 'A hand: say it so only one hand fits ("the hand that holds the microphone", "the hand resting on the bar"); Klein redraws it with a thumb and four fingers.\nAnything else: write the change as a sentence that does not start with "the hand" ("Remove the hand and arm resting in her lap: her lap is empty. She has two arms only: one holds the microphone, one rests on the bar"). The rest of the picture is kept. Three takes, about a minute' }, 'Make 3 fixed takes'),
    el('button', { type: 'button', className: 'ghost', onclick: () => { state.stageFix = null; render(); } }, 'Cancel'));
}
// An outfit in her closet: more views for it, or a new take of one.
function stageTakes(key, sg, o) {
  const m = (sg.making || {})[key];
  const have = o.views.map((v) => v.view);
  const picked = m ? Object.entries(m.picks || {}).filter(([, f]) => f.includes('/')).length : 0;
  return el('details', { className: 'stage-more', open: !!m },
    el('summary', {}, m ? 'More views: takes waiting for your pick' : 'More views, or a new take of one'),
    stageViewsPicker(key, m || {}, sg, have),
    ...(m ? stageTakeRows(key, m, sg) : []),
    m && m.status === 'failed' ? el('div', { className: 'problem' }, m.error || 'Klein failed; see the work list') : null,
    m ? el('div', { className: 'row' },
      el('button', { type: 'button', disabled: !picked || stageBusy(key), onclick: stageDo({ action: 'finish', key }, () => toast(`${o.name}: ${picked} view${picked === 1 ? '' : 's'} added to her lounge closet`)),
        tip: 'Your picks become this outfit\'s views (one she had is kept in its old/ folder). The night\'s song can use them from then on' }, picked ? `Add ${picked} to her closet` : 'Pick a take first'),
      el('button', { type: 'button', className: 'ghost', onclick: stageDo({ action: 'discard', key }), tip: 'Drop these takes; the outfit stays as it is' }, 'Drop these takes')) : null);
}
// A new outfit on its way: drafts of her in the clothes, then its views.
function stageMaking(key, m, sg) {
  const busy = stageBusy(key) || m.status === 'making';
  const standing = (m.picks || {}).standing;
  const again = el('textarea', { rows: 3, value: m.wearing });
  const others = Object.entries(m.picks || {}).filter(([v]) => v !== 'standing').length;
  return el('div', { className: 'stage-outfit stage-making' },
    el('div', { className: 'stage-name' }, el('b', {}, `New: ${m.name}`), ` · ${m.wearing}`),
    busy ? el('p', {}, 'Klein is making the pictures… (the work list shows where it is; a paused work list holds it)') : null,
    m.status === 'failed' ? el('div', { className: 'problem' }, m.error || 'Klein failed; see the work list') : null,
    (m.swap || []).length ? el('div', { className: 'lane-label' }, standing ? 'Step 1: her in the clothes (picked)' : 'Step 1: pick the one that is most her, with two arms and her left hand on the stand') : null,
    (m.swap || []).length ? el('div', { className: 'stage-views' }, ...m.swap.map((f) => {
      const on = m.picked_swap === f;
      return el('figure', { className: `stage-view${on ? ' picked' : ''}` },
        el('img', { src: stageUrl(key, f), alt: 'draft', loading: 'lazy', onclick: () => window.open(stageUrl(key, f)), title: 'Click to see it full size' }),
        el('button', { type: 'button', className: 'ghost small', disabled: busy, onclick: stageDo({ action: 'pickswap', key, file: f }, () => toast('That\'s her standing view. Now tick the other views to make')),
          tip: on ? 'Picked: her standing view, and the picture her other views are made from' : 'Use this one (views already made from another draft are dropped)' }, on ? '✓ picked' : 'Use this one'));
    })) : null,
    !busy ? el('details', { className: 'stage-again' }, el('summary', {}, 'None is right: change the wording and make three more'),
      el('label', {}, 'She wears', again),
      el('button', { type: 'button', className: 'ghost', onclick: () => stageDo({ action: 'again', key, wearing: again.value })() }, 'Make three more')) : null,
    standing ? el('div', { className: 'lane-label' }, 'Step 2: her views. Tick some, make takes, pick one of each (a song uses a different view for each minute or so)') : null,
    standing ? stageViewsPicker(key, m, sg, []) : null,
    ...(standing ? stageTakeRows(key, m, sg) : []),
    el('div', { className: 'row' },
      el('button', { type: 'button', disabled: !standing || busy, onclick: stageDo({ action: 'finish', key }, () => toast(`${m.name} is in her lounge closet with ${others + 1} view${others ? 's' : ''}. She can name it in a song wish, and the night's song can use it`)),
        tip: 'Step 3: into her lounge closet with the views picked. More views can be added later' }, standing ? `Step 3: add to her lounge closet (${others + 1} view${others ? 's' : ''})` : 'Add to her lounge closet'),
      el('button', { type: 'button', className: 'ghost', onclick: stageDo({ action: 'discard', key }), tip: 'Give this outfit up (its pictures are set aside in songs/pictures/discarded)' }, 'Discard')));
}

// How much of her quiet time the glass shows her in this full body, and how long she stays (Donny, Nov 9:
// "it only plays one clip then returns to closeup"). Saved in her project and her prefs.json, which the
// glass reads again every minute, so it needs no build. living.js fullOdds turns it into the odds.
const FULL_SHARE_DEFAULT = 0.07;
function fullStay(share) {
  const stay = Math.min(Math.max((share - 0.07) * 2.2, 0), 0.75);
  return 1 / (1 - stay);
}
function fullShareControl(look, s) {
  if (!look.startsWith('full') || !s.quiet) return null;
  const c = state.choom;
  const outfit = look.split('@')[1];
  const waist = Object.keys(c.looks).filter((l) => ['main', 'relaxed'].includes(l.split('@')[0]) && l.split('@')[1] === outfit);
  const set = c.fullShare?.[look];
  const range = el('input', { type: 'range', min: 0, max: 80, step: 1, value: Math.round((set ?? FULL_SHARE_DEFAULT) * 100),
                              'aria-label': 'Full body while she is quiet' });
  const words = el('span', { className: 'muted' });
  const describe = () => {
    const share = Number(range.value) / 100;
    if (!share) { words.textContent = 'never while she\'s quiet: only the full-body moves she asks for'; return; }
    const run = fullStay(share);
    const round = Math.max(1, Math.round(s.minutes / share));
    words.textContent = `about ${Math.round(share * 100)}% of her quiet time, ${run < 1.2 ? 'one clip and straight back' : `about ${run.toFixed(run < 2.5 ? 1 : 0)} clips at a time`} · her ${s.quiet} quiet clips here come round again after about ${round} min of quiet`
      + (s.quiet < 10 && share >= 0.25 ? ' (few clips: the Full body pack has more)' : '');
  };
  describe();
  range.addEventListener('input', describe);
  const save = (share) => attempt(async () => {
    state.choom = (await api(`/api/choom/${state.cid}/fullshare`, { look, share })).choom;
    toast(share === null ? `${look}: back to the glass's own (one clip in fourteen, straight back)` : `${look}: about ${Math.round(share * 100)}% of her quiet time; the glass picks it up within a minute`);
    renderGlass();
  })();
  range.addEventListener('change', () => save(Number(range.value) / 100));
  return el('div', { className: 'full-share', tip: `How much of her quiet time the glass shows her whole figure in this full body, while she's in ${waist.join(' or ') || 'these clothes'}, and how long she stays before it cuts back. Takes effect within a minute, no build. Talking or listening always cuts back to waist-up.` },
    el('span', {}, 'Full body while she\'s quiet'), range, words,
    set !== undefined && set !== null ? el('button', { className: 'ghost small', type: 'button', onclick: () => save(null), tip: 'Back to the glass\'s own: about one quiet clip in fourteen, and straight back' }, 'As before') : null);
}

// How far a look and its outfit are from the glass (project.readiness): kept clips never put on the
// glass, an outfit's full body that can't play because she can't wear the outfit yet, and what a build
// still has to make.
function readinessWarnings() {
  const r = state.choom.readiness;
  if (!r) return [];
  return r.warnings.map((w) => {
    const look = w.split(':')[0];
    const n = r.looks[look];
    const fix = n && n.kept && !n.placed ? el('button', {
      className: 'ghost small', type: 'button', tip: `Put all ${n.kept} kept clips of ${look} on the glass (then build)`,
      onclick: attempt(async () => { await placeAll(look); }),
    }, 'Put them on the glass') : null;
    return el('div', { className: 'problem' }, w, fix ? ' ' : null, fix);
  });
}
async function placeAll(look) {
  const c = state.choom;
  // Its own clips and the change back out start in the look; the change into it starts in another one
  // (main → main@sunset) and went unplaced until 2026-11-19, so a new look came on with a cut, not its clip.
  const off = Object.keys(c.clips).filter((n) => (c.clips[n].from === look || c.clips[n].to === look)
    && c.clips[n].status === 'kept' && !c.sequence.includes(n) && !isPiece(n));
  state.choom = (await api(`/api/choom/${state.cid}/place`, { names: off, on: true })).choom;
  toast(`${off.length} clips of ${look} added; build to put them on the glass`);
  render();
}
function readinessLine(look) {
  const r = state.choom.readiness;
  if (!r) return null;
  const n = r.looks[look] || { kept: 0, placed: 0, unbuilt: 0 };
  const o = look.split('@')[1];
  const outfit = o && r.outfits[o];
  const bits = [`${n.kept} kept`, `${n.placed} placed`];
  if (n.unbuilt) bits.push(`${n.unbuilt} not built yet`);
  if (outfit && waistUp(look)) bits.push(outfit.talk ? 'has a talk loop' : 'no talk loop placed: she can’t wear it yet');
  if (outfit && waistUp(look) && outfit.unbuilt) bits.push(`about ${outfit.buildMinutes} min to build its ${outfit.unbuilt} new clips`);
  return el('span', { className: `stat ready${outfit && waistUp(look) && !outfit.talk ? ' warn' : ''}`, tip: o && isPlaceLook(look)
    ? `Clothes she wears only at her ${look.split('@')[0]}: the glass changes her into them there (a change clip, or a cut) once a loop she can talk over in ${look} is built, and back before she gets up`
    : o
    ? `The outfit ${o}: the glass puts her in it only once a loop she can talk over (Essentials) of ${look} is built, and plays its full body and asleep look only while she wears it`
    : 'Kept clips of this look, how many are placed on the glass, and how many a build still has to make' }, bits.join(' · '));
}

let dragged = null;
function lane(look, names, on) {
  const box = el('div', { className: `lane${on ? ' on' : ''}` }, ...names.map((n) => tile(n, on)));
  box.dataset.look = look;
  box.dataset.empty = on ? 'Drag kept clips here to put them on the glass' : 'Drag clips here to take them off the glass';
  box.addEventListener('dragover', (e) => {
    if (!dragged || state.choom.clips[dragged].from !== look) return;
    e.preventDefault();
    box.classList.add('over');
  });
  box.addEventListener('dragleave', () => box.classList.remove('over'));
  box.addEventListener('drop', attempt(async (e) => {
    e.preventDefault();
    box.classList.remove('over');
    const name = dragged;
    if (!name) return;
    const target = e.target.closest('.tile');
    const seq = state.choom.sequence;
    if (on && target && target.dataset.name !== name && seq.includes(target.dataset.name) && target.dataset.name !== seq[0]) {
      // Dropped onto a clip on the glass: swap them (the dragged one takes its place).
      const next = seq.filter((n) => n !== name).map((n) => (n === target.dataset.name ? name : n));
      state.choom = (await api(`/api/choom/${state.cid}/sequence`, { sequence: next })).choom;
      toast(`${short(state.cid, name)} replaces ${short(state.cid, target.dataset.name)}`);
    } else if (on !== seq.includes(name)) {
      state.choom = (await api(`/api/choom/${state.cid}/place`, { names: [name], on })).choom;
    }
    renderGlass();
  }));
  return box;
}

function tile(name, on) {
  const c = state.choom.clips[name];
  const main = name === state.choom.sequence[0];
  const retaken = on && (state.choom.glass.retaken || []).includes(name);
  const t = el('div', {
    className: `tile${main ? ' main' : ''}${(c.flags || []).length ? ' flagged' : ''}`, draggable: !main,
    tip: `${short(state.cid, name)} · ${secondsOf(c)} s${modelOf(c) !== 'h3' ? ` · ${modelInfo(modelOf(c)).name}` : ''}${c.flags?.length ? ` · flagged: ${c.flags.join(', ')}` : ''}${main ? ' · her main idle (stays first)' : ''}${retaken ? ' · a new take, not built yet: the glass plays the old one until she’s built' : ''}\n${c.action || ''}`,
  });
  t.dataset.name = name;
  if (retaken) t.append(el('span', { className: 'take-badge' }, 'new take'));
  if (c.checks) t.style.backgroundImage = `url("${sheetUrl(name, c.rendered || c.changed)}")`;
  t.addEventListener('dragstart', (e) => { dragged = name; t.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; });
  t.addEventListener('dragend', () => { dragged = null; t.classList.remove('dragging'); });
  t.addEventListener('dragenter', () => { if (dragged && dragged !== name && on) t.classList.add('target'); });
  t.addEventListener('dragleave', () => t.classList.remove('target'));
  t.addEventListener('drop', () => t.classList.remove('target'));
  let hover;
  t.addEventListener('mouseenter', () => {
    hover = setTimeout(() => {
      const v = el('video', { src: clipUrl(name), muted: true, loop: true, autoplay: true, playsInline: true });
      t.append(v);
    }, 250);
  });
  t.addEventListener('mouseleave', () => { clearTimeout(hover); $('video', t)?.remove(); });
  t.addEventListener('dblclick', () => play(name));
  // A tap instead of a drag (a phone or tablet has no drag and drop here): + puts it on, − takes it off.
  if (!main) {
    t.append(el('button', {
      className: 'flip', type: 'button', 'aria-label': on ? 'Take it off the glass' : 'Put it on the glass',
      tip: on ? 'Take it off the glass' : 'Put it on the glass', textContent: on ? '−' : '+',
      onclick: attempt(async (e) => {
        e.stopPropagation();
        state.choom = (await api(`/api/choom/${state.cid}/place`, { names: [name], on: !on })).choom;
        toast(`${short(state.cid, name)} ${on ? 'off' : 'on'} the glass; build to make it so`);
        renderGlass();
      }),
    }));
    // Re-roll straight from the glass (Donny, Nov 9: finding it again in Review took a while): the same as
    // R in Review, then Plan & render with its wording open to change.
    t.append(el('button', {
      className: 'flip reroll', type: 'button', 'aria-label': 'Re-roll it',
      tip: `Re-roll: plan it again with a new seed, and open it in Plan & render to change its wording or length first.${on ? ' It comes off the glass at the next build, and goes back on when you keep the new take.' : ''} The old take is kept (Keep the old take undoes it).`,
      textContent: '↻',
      onclick: attempt(async (e) => {
        e.stopPropagation();
        state.choom = (await api(`/api/choom/${state.cid}/reroll`, { names: [name] })).choom;
        toast(`${short(state.cid, name)} re-rolled on ${modelInfo(modelOf(state.choom.clips[name])).name}: change its wording or model here if you like, then render it`);
        state.planLooks[state.cid] = c.from;
        state.openPlanned = name;
        state.tab = 'plan';
        remember();
        render();
      }),
    }));
  }
  return t;
}

// --- Plan & render --------------------------------------------------------------------------------
renderPlan.seq = 0;
async function renderPlan() {
  const seq = ++renderPlan.seq;  // switching looks quickly: only the latest answer fills the library
  const c = state.choom;
  state.planLook = state.planLooks[state.cid];
  if (!state.planLook || !c.looks[state.planLook]) state.planLook = c.sequence.length ? c.clips[c.sequence[0]].from : Object.keys(c.looks)[0];
  lookOptions($('#planLook'), state.planLook, false);
  renderChangeForm();
  renderChanges();
  renderLongMoves();
  const look = c.looks[state.planLook];
  $('#planLookInfo').textContent = look.picture ? `starts and ends on ${look.picture}` : 'this look has no picture yet';
  renderWishes();
  const [{ options }, { packs }] = await Promise.all([api(`/api/options/${state.cid}/${encodeURIComponent(state.planLook)}`), api('/api/packs')]);
  if (seq !== renderPlan.seq) return;
  state.options = options;
  renderLibrary(packs);
  renderPlanned();
}

// Her wishes: what she asked the glass for (glass_move, glass_wear, glass_wish) and hasn't got yet, and
// folded away below, the ones that came true.
// Ask her for ideas for the look chosen above (Donny, Nov 9: "You and the girls are a lot more creative"):
// the Choom app queues a request for her; within a minute or two she sends them with glass_wish (they show
// up in this list, each with Write it) and tells him on Signal. Not for the empty glass, her seats at the
// campfire circle, or the clothes that are Donny's alone.
function askIdeasButton() {
  const c = state.choom, look = state.planLook;
  if (!look || look === 'gone' || /^circle/.test(look) || /@chosenbare/.test(look)) return null;
  return el('button', {
    type: 'button', className: 'ghost', tip: `Ask ${c.name} what she'd love to do on the glass in ${look}: she sends her ideas to this list (each with Write it) and tells you on Signal, usually within a couple of minutes`,
    onclick: attempt(async () => {
      const r = await api(`/api/choom/${state.cid}/ideas`, { look });
      toast(r.already ? `${c.name} has your request for ${look} already; her ideas come here when she's answered`
        : `Asked ${c.name} for ideas for ${look}; they show up here in a minute or two, and she'll tell you on Signal`);
      setTimeout(refresh, 120000);
    }),
  }, `Ask ${c.name} for ideas for ${look}`);
}

function renderWishes() {
  const c = state.choom;
  renderMoveNames();
  renderMoves();
  const done = c.wishesDone || [];
  if (!c.wishes?.length && !done.length) {
    const ask = askIdeasButton();
    return $('#wishes').replaceChildren(...(ask ? [el('div', { className: 'wishes' },
      el('div', { className: 'row' }, el('span', { className: 'muted' }, `No wishes from ${c.name} right now.`), ask))] : []));
  }
  const day = (t) => new Date(t).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  const settle = (w, made) => attempt(async () => {
    state.choom = (await api(`/api/choom/${state.cid}/wish`, { kind: w.kind, what: w.what, made })).choom;
    toast(made ? `“${w.what}” is on her list of wishes that came true` : `“${w.what}” is off her list`);
    renderWishes();
  });
  // Her render list: a move she asked for in clothes it hasn't been rendered in (the glass told her so).
  const planGap = (w) => attempt(async () => {
    const r = await api(`/api/choom/${state.cid}/plangap`, w.render);
    state.choom = r.choom;
    const [name, message] = r.results[0] || [];
    toast(name ? `${short(state.cid, name)} planned in ${r.look}${message !== 'ok' ? ` (check: ${message})` : ''}` : message || 'not planned', !name);
    render();
  });
  $('#wishes').replaceChildren(el('div', { className: 'wishes' },
    el('div', { className: 'row wishes-head' }, el('h3', {}, `${c.name}'s wishes`), askIdeasButton()),
    el('p', { className: 'hint' }, 'What she asked the glass for and hasn\'t got yet. Once it\'s made she can ask for it by name. Mark a wish made when it\'s on the glass, or let it go if it won\'t be.'),
    ...(c.wishes || []).map((w) => el('div', { className: 'wish' },
      el('span', {}, el('b', {}, `“${w.what}”`), ` ${w.render ? 'her render list: she has this move, not in these clothes yet' : WISH_KINDS[w.kind] || 'a move'} · asked ${w.times > 1 ? `${w.times} times, last ` : ''}${day(w.last)}`),
      w.kind === 'song' || w.kind === 'stage'
        ? el('span', { className: 'muted', tip: w.kind === 'song' ? `The night's song renders her song wishes by themselves, one a night, her latest wish first${w.outfit ? `, in her ${w.outfit}` : ''} (about seven hours, studio/songs.py). You watch it in the morning under Songs before it goes on the glass` : 'Stage clothes are made on the Places tab, on the lounge card: “Make it” beside this wish there, or + New stage outfit. To wear them on the glass too, start a New outfit as well' },
          w.kind === 'song' ? `the night's song${w.outfit ? `, in ${w.outfit}` : ''}` : 'Places tab: the lounge')
        : w.render
        ? el('button', { type: 'button', className: 'ghost', onclick: planGap(w), tip: 'Plan this move in these clothes, with the wording of the clip she has. It comes off this list by itself once it is built and on the glass' }, 'Plan it')
        : w.kind === 'wear'
        ? el('button', { type: 'button', className: 'ghost', onclick: () => wishOutfit(w), tip: wishPlace(w) ? `Start clothes for her ${wishPlace(w)} (worn only there) with this as what she wears` : 'Start a new outfit with this as what she wears' },
          wishPlace(w) ? `Clothes for ${wishPlace(w)}` : 'New outfit')
        : [el('button', { type: 'button', className: LONG_WISH.test(w.what) ? 'ghost' : 'ghost', onclick: () => wishMove(w), tip: 'Write it as your own clip (Write your own clip): an ordinary move of up to 15 seconds that ends where it began' }, 'Write it'),
           el('button', { type: 'button', className: LONG_WISH.test(w.what) ? 'ghost long-wish' : 'ghost', onclick: () => wishLong(w), tip: 'Make it a long move (Long moves): a few minutes, in pieces' }, LONG_WISH.test(w.what) ? 'Make it a long move' : 'Long move')],
      // A song wish is made once the song is on the glass; before that "Made it" would cost it the night's song.
      w.kind === 'song' && w.song && !(c.clips[`${state.cid}_song_${w.song}`]?.moods || []).includes('song') ? null
        : el('button', { type: 'button', className: 'ghost', onclick: settle(w, true), tip: 'It\'s made: off her list, onto the list of wishes that came true' }, 'Made it'),
      el('button', { type: 'button', className: 'ghost', onclick: settle(w, false), tip: 'It won\'t be made: take it off her list' }, 'Let go'))),
    done.length ? el('details', { className: 'wishes-done' },
      el('summary', {}, `Wishes that came true (${done.length})`),
      ...[...done].reverse().map((w) => el('div', { className: 'wish' },
        el('span', {}, el('b', {}, `“${w.what}”`), ` ${WISH_KINDS[w.kind] || 'a move'} · asked ${day(w.first || w.last)}, made ${day(w.made)}`)))) : null));
}
// Her wishes by kind: a song from her list and clothes for her lounge closet are made by the song job, not here.
const WISH_KINDS = { wear: 'to wear', move: 'a move', song: 'a song for the lounge', stage: 'stage clothes for her lounge closet' };
// Her moves by outfit: the same squares as Her changes of clothes, a row per move she can ask for and a
// column per set of clothes. An empty square plans that pair (plangap, as her render list does).
function renderMoves() {
  const c = state.choom, raw = c.moveGrid || {}, box = $('#movesGrid');
  if (!box) return;
  // Two clip words with one name (stretch and stretches, kiss and blowkiss) are one move to her: one row,
  // under the word with the most clips (the one an empty square is planned from).
  const grid = {};
  const count = (w) => Object.values(raw[w]).flat().length;
  for (const w of Object.keys(raw).sort((a, b) => count(b) - count(a))) {
    const name = c.moveNames?.[w]?.name || c.moveDefaults?.[w] || w;
    const first = Object.keys(grid).find((k) => (c.moveNames?.[k]?.name || c.moveDefaults?.[k] || k) === name) || w;
    grid[first] ||= {};
    for (const [o, names] of Object.entries(raw[w])) grid[first][o] = [...(grid[first][o] || []), ...names];
  }
  const outfits = ['', ...new Set(lookOrder(c.looks).filter((l) => l.includes('@') && ['main', 'relaxed'].includes(l.split('@')[0]) && c.looks[l].picture).map((l) => l.split('@')[1]))];
  const nameOfMove = (w) => c.moveNames?.[w]?.name || c.moveDefaults?.[w] || w;
  const live = (names) => (names || []).filter((n) => changeState(n) !== 'dropped');
  const words = Object.keys(grid).sort((a, b) => outfits.filter((o) => live(grid[b][o]).length).length - outfits.filter((o) => live(grid[a][o]).length).length || nameOfMove(a).localeCompare(nameOfMove(b)));
  const pairs = words.length * outfits.length, made = words.reduce((n, w) => n + outfits.filter((o) => live(grid[w][o]).length).length, 0);
  $('#movesCount').textContent = words.length ? `· ${words.length} moves, ${made} of ${pairs} pairs have a clip` : '· none yet';
  if (!$('#movesMade').open) return box.replaceChildren();  // 80 moves by 19 outfits: drawn when opened
  const plan = (word, outfit) => attempt(async () => {
    const r = await api(`/api/choom/${state.cid}/plangap`, { move: word, outfit });
    state.choom = r.choom;
    const [name, message] = r.results[0] || [];
    toast(name ? `${short(state.cid, name)} planned in ${r.look}${message !== 'ok' ? ` (check: ${message})` : ''}` : message || 'not planned', !name);
    render();
  });
  const head = el('tr', {}, el('th', { className: 'corner' }, 'move ↓   clothes →'),
    ...outfits.map((o) => el('th', { className: 'to', tip: o || 'her usual clothes' }, el('span', {}, o || 'usual'))), el('th', {}), el('th', {}));
  const rows = words.map((w) => el('tr', {}, el('th', { className: 'from', tip: `${w}${c.moveNames?.[w]?.about ? `: ${c.moveNames[w].about}` : ''}` }, nameOfMove(w)),
    ...outfits.map((o) => {
      const names = grid[w][o] || [], s = names.length ? bestChange(names) : 'none';
      const tip = `${nameOfMove(w)} in ${o || 'her usual clothes'}\n${names.length
        ? names.map((n) => `${short(c.id, n)}: ${CHANGE_STATES[changeState(n)]}`).join('\n')
        : 'Not rendered in these clothes. Click to plan it from the clip she has'}`;
      return el('td', {}, el('button', { type: 'button', className: `chg-cell s-${s}`, tip, ariaLabel: tip.replace(/\n/g, '. '),
        onclick: names.length && s !== 'dropped' ? null : plan(w, o) }, live(names).length > 1 ? String(live(names).length) : ''));
    }),
    el('td', { className: 'count', tip: 'sets of clothes she can do it in' }, `${outfits.filter((o) => live(grid[w][o]).length).length}/${outfits.length}`),
    el('td', { className: 'act' }, moveOnOff(w, Object.values(grid[w]).flat(), nameOfMove(w)))));
  const legend = el('div', { className: 'chg-legend' }, ...['on', 'placed', 'kept', 'review', 'planned', 'dropped', 'none'].map((s) => el('span', {},
    el('span', { className: `chg-cell s-${s}` }), s === 'none' ? 'not rendered in these clothes' : s === 'planned' ? 'planned or queued' : CHANGE_STATES[s])));
  box.replaceChildren(legend, el('div', { className: 'chg-scroll' }, el('table', { className: 'changes-table' }, el('thead', {}, head), el('tbody', {}, ...rows))));
}
$('#movesMade').addEventListener('toggle', () => renderMoves());
// One move off her glass in every set of clothes at once, or back on (Donny, Dec 30 2026: "for Aloy only I
// wanted to remove do some tai chi", and its clips sat in a different look for each outfit). Only this
// Choom's clips; they stay kept, so On the glass can put any back; a build makes it so.
function moveOnOff(word, names, title) {
  const c = state.choom;
  const main = c.sequence[0];
  const on = names.filter((n) => c.sequence.includes(n) && n !== main);
  const back = names.filter((n) => c.clips[n]?.status === 'kept' && !c.sequence.includes(n) && !isPiece(n));
  if (on.length) {
    return el('button', { type: 'button', className: 'ghost row-act', tip: `Take “${title}” off ${c.name}'s glass: ${on.length} clip${on.length > 1 ? 's' : ''} in every set of clothes (${on.map((n) => short(c.id, n)).join(', ')}). They stay kept, so you can put them back; build to make it so`,
      onclick: attempt(async () => {
        if (!confirm(`Take “${title}” off ${c.name}'s glass? ${on.length} clip${on.length > 1 ? 's' : ''}, in every set of clothes. Her sisters keep theirs. The clips stay kept (put them back here or in On the glass); build to make it so.`)) return;
        state.choom = (await api(`/api/choom/${state.cid}/place`, { names: on, on: false })).choom;
        toast(`“${title}” off ${c.name}'s glass (${on.length} clip${on.length > 1 ? 's' : ''}); build to make it so`);
        render();
      }) }, 'Take off');
  }
  if (back.length) {
    const list = `${back.length} kept clip${back.length > 1 ? 's' : ''} (${back.map((n) => short(c.id, n)).join(', ')})`;
    return el('span', {},
      el('button', { type: 'button', className: 'ghost row-act', tip: `Put “${title}” back on ${c.name}'s glass: ${list}; build to make it so`,
        onclick: attempt(async () => {
          state.choom = (await api(`/api/choom/${state.cid}/place`, { names: back, on: true })).choom;
          toast(`“${title}” back on ${c.name}'s glass (${back.length} clip${back.length > 1 ? 's' : ''}); build to make it so`);
          render();
        }) }, 'Put back'),
      // Off her glass for good (Donny, Dec 30: so he doesn't put Aloy's tai chi back by accident): dropped clips
      // leave On the glass and Put back; Review > Dropped can still Keep one again.
      el('button', { type: 'button', className: 'ghost row-act', tip: `Drop “${title}” for ${c.name}: ${list} become dropped, so they leave On the glass and can't go back on by accident. Her sisters keep theirs. Review > Dropped can keep one again`,
        onclick: attempt(async () => {
          if (!confirm(`Drop “${title}” for ${c.name}? ${list} become dropped: off On the glass, and Put back is gone. Her sisters keep theirs. You can still keep one again in Review (Dropped).`)) return;
          state.choom = (await api(`/api/choom/${state.cid}/status`, { names: back, status: 'dropped' })).choom;
          toast(`“${title}” dropped for ${c.name} (${back.length} clip${back.length > 1 ? 's' : ''}); Review > Dropped can keep one again`);
          render();
        }) }, 'Drop'));
  }
  return null;
}

// What her moves are called (the Chooms' closet): each clip word with its name and a line about it.
function renderMoveNames() {
  const c = state.choom, box = $('#moveNames');
  if (!box || box.contains(document.activeElement)) return;  // he's typing in it
  const names = c.moveNames || {};
  const row = (word) => {
    const name = el('input', { value: names[word]?.name || '', placeholder: c.moveDefaults?.[word] || word, tip: 'Reads after “On the glass you …”: put your hand on his chest' });
    const about = el('input', { value: names[word]?.about || '', placeholder: 'what it is, in a line (optional)', className: 'wide' });
    const save = el('button', { type: 'button', className: 'ghost', onclick: attempt(async () => {
      state.choom = (await api(`/api/choom/${state.cid}/movename`, { word, name: name.value, about: about.value })).choom;
      toast(`${word}: ${name.value.trim() ? `she sees “${name.value.trim()}”` : 'back to its own word'}`);
    }) }, 'Save');
    return el('div', { className: 'movename' }, el('code', {}, word), name, about, save);
  };
  const words = c.moveWords || [];
  const bare = words.filter((w) => !names[w]?.name && !c.moveDefaults?.[w]);
  box.replaceChildren(
    bare.length ? el('p', { className: 'hint' }, `No name yet, so she sees the clip word as it is: ${bare.join(', ')}`) : null,
    ...[...bare, ...words.filter((w) => !bare.includes(w))].map(row));
}

// Her wish in the words a clip's wording needs: she writes "I stand on the patio ... I close my eyes,
// bring both hands together", a clip says "She stands ... she closes her eyes, brings both hands
// together". Only the verbs a move is made of are turned (a noun like "a smile" stays), so read it over.
const MOVE_VERBS = 'look turn bring hold close open lift raise lower point smile laugh give tilt rest wrap sway stand step sit glance follow reach put let drop nod wave blow touch rub cross uncross spin twirl walk kneel lean press pull push gasp whisper wink move shift settle return end finish stretch tuck run brush cup curl catch bite hug sigh blink shake keep hum sing dance play kick pedal read flip toss trace slide clasp fold lace cover peek tip duck bounce squeeze kiss rise drift gaze watch find pause hug'.split(' ');
const third = (v) => (v === 'have' ? 'has' : v === 'do' ? 'does' : v === 'go' ? 'goes' : /(s|sh|ch|x|z|o)$/.test(v) ? `${v}es` : /[^aeiou]y$/.test(v) ? `${v.slice(0, -1)}ies` : `${v}s`);
function asHer(text) {
  // What she says inside quotes stays hers ("as if to say 'I can't tell you'").
  const QUOTE = /((?:^|\s)['"“‘])(.*?)(['"”’])(?=[\s.,!?;:]|$)/g;
  const kept = [];
  let t = ` ${text.trim().replace(QUOTE, (m, open, inner, close) => { kept.push(m); return ` \u0000${kept.length - 1}\u0000`; })} `;
  t = t.replace(/\bI'm\b/g, "she's").replace(/\bI've\b/g, "she's").replace(/\bI'll\b/g, "she'll").replace(/\bmyself\b/gi, 'herself')
    .replace(/\bmy\b/g, 'her').replace(/\bMy\b/g, 'Her').replace(/\bmine\b/g, 'hers').replace(/\bme\b/g, 'her');
  const verbs = MOVE_VERBS.join('|');
  // "I close" -> "she closes"; then the bare verbs that carry on her sentence (", bring", "and give", "then turn").
  t = t.replace(new RegExp(`\\bI (${verbs})\\b`, 'g'), (m, v) => `she ${third(v)}`);
  t = t.replace(new RegExp(`(,\\s+|\\band\\s+|\\bthen\\s+)(${verbs})\\b(?!s)`, 'g'), (m, pre, v) => `${pre}${third(v)}`);
  t = t.replace(/\bI\b/g, 'she');
  t = t.replace(/ ?\u0000(\d+)\u0000/g, (m, i) => kept[Number(i)]);
  return t.trim().replace(/(^|[.!?]['"”’]?\s+)she\b/g, (m, pre) => `${pre}She`);
}
// "PATIO SCENE, FULL BODY — Making a wish: I stand on the patio ..." -> its title, her words, and the look
// she names, if she has it.
function wishWords(what) {
  let text = what.trim(), title = '';
  const head = text.match(/^[A-Z0-9][A-Z0-9 ,'&/-]{2,}\s*[—–-]\s*/);
  const named = head ? head[0] : '';
  if (head) text = text.slice(head[0].length);
  const t = text.match(/^([^:.!?]{3,60}):\s+/);
  if (t) { title = t[1]; text = text.slice(t[0].length); }
  const words = (title || text).toLowerCase().replace(/[^a-z ]/g, ' ').split(/\s+/)
    .filter((x) => x && !['a', 'an', 'the', 'my', 'some', 'out', 'up', 'of', 'to', 'for', 'at', 'on', 'in', 'against', 'with'].includes(x));
  const key = (title ? words.slice(-2) : words.slice(0, 2)).join('').slice(0, 16);
  const looks = Object.keys(state.choom.looks);
  const look = looks.find((l) => !l.includes('@') && !['main', 'relaxed', 'full', 'asleep', 'gone'].includes(l) && new RegExp(`\\b${l}\\b`, 'i').test(named + title));
  return { title, text: asHer(text), key, look };
}
// A wish for a long move ("sit on the porch steps a while — a long one, a few minutes: ..."): its name
// and what happens go into the New long move form (Write it fills Write your own clip, for ordinary moves).
const LONG_WISH = /\blong (one|move)\b|\bfew minutes\b|\bminutes?\b|\ba while\b/i;
function wishLong(w) {
  const text = w.what.trim().replace(/^["\u201c]+|["\u201d]+$/g, '');
  const cut = text.search(/\s[\u2014\u2013]\s|\s-\s|:\s/);
  const name = (cut > 0 ? text.slice(0, cut) : text).replace(/[,;].*$/, '').trim().slice(0, 70);
  const rest = (cut > 0 ? text.slice(cut).replace(/^\s*[\u2014\u2013:-]\s*/, '') : '')
    .replace(/^(a )?long (one|move)\b[^:]*:\s*/i, '').replace(/^(about )?a few minutes[^:]*:\s*/i, '').trim();
  const words = name.toLowerCase().replace(/[^a-z ]/g, ' ').split(/\s+/).filter((x) => x && !['a', 'an', 'the', 'my', 'on', 'in', 'at', 'to', 'of', 'while', 'for', 'some'].includes(x));
  const spot = Object.keys(state.choom.longSpots || {}).find((l) => new RegExp(`\\b${l}\\b`, 'i').test(name));
  $('#longMoves').open = true;
  $('#longKey').value = (words[0] || 'long') + (spot && words[0] !== spot ? spot : words[1] || '').slice(0, 12);
  $('#longName').value = name;
  $('#longAbout').value = '';
  $('#longWhat').value = asHer(rest || name);
  if (spot) $('#longLook').value = spot;
  $('#longKey').scrollIntoView({ block: 'center' });
  $('#longKey').focus();
  toast('Her wish is in A new long move: check the fields, then Make the long move');
}
function wishMove(w) {
  const { text, key, look } = wishWords(w.what);
  if (look && look !== state.planLook) {
    state.planLooks[state.cid] = look;
    remember();
    renderPlan();
    toast(`Her wish is for ${look}: Plan & render switched to it`);
  }
  $('#customClip').open = true;
  $('#customKey').value = key;
  $('#customText').value = text;
  $('#customText').dispatchEvent(new Event('input'));
  $('#customClip').scrollIntoView({ block: 'center' });
  $('#customText').focus();
}
// Too much for its length looks rushed (a full turn in five seconds came out hurried): a hint, never a
// change. Guessing the length from the wording matched only 6 of 14 hand-written moves, both ways, so
// it only says when the wording seems like a lot for the length chosen.
function lengthHint(text, seconds) {
  const t = (text || '').toLowerCase();
  let want = 5;
  if (/\bdanc|\bkneel|\bsits? (?:down|on)|\blies? down|\bwalks?\b|\bspins?\b|\bcurtsy/.test(t)) want = 12;
  else if (/\bturns? (?:slowly )?(?:away|around)|back to the viewer/.test(t)) want = 10;
  else {
    const beats = t.split(/\.\s+|;\s*|,\s*(?:and\s+)?then\s+|\s+then\s+|,\s+and\s+/).filter((c) => c.trim()).length
      + (t.match(/\bholds?\b|for a (?:moment|beat|few seconds)|\bpause[sd]?\b|\btwice\b|a few times/g) || []).length
      + 0.5 * (t.match(/\bslow(?:ly)?\b/g) || []).length;
    want = beats <= 3 ? 5 : 7;
  }
  return want > seconds ? `That's a lot for ${seconds} s and may look rushed: ${want} s would give it room.` : '';
}
function updateCustomLengthHint() {
  const hint = lengthHint($('#customText').value, Number($('#customSeconds').value));
  $('#customLengthHint').textContent = hint;
  $('#customLengthHint').hidden = !hint;
}
$('#customText').addEventListener('input', updateCustomLengthHint);
$('#customSeconds').addEventListener('input', updateCustomLengthHint);
// A wish to wear something that names one of her places ("Stargazing patio outfit for cold desert nights: a
// long ... cardigan", Genesis, 2026-11-09) is clothes for that place; its title before a colon isn't clothes.
function wishPlace(w) {
  const looks = state.choom.looks;
  return Object.keys(looks).find((l) => isPlaceLook(l) && !l.includes('@') && looks[l].does && looks[l].picture &&
                                         new RegExp(`\\b${l}s?\\b`, 'i').test(w.what)) || null;
}
function wishOutfit(w) {
  state.tab = 'looks'; remember(); render();
  $('#newOutfit').open = true;
  const place = wishPlace(w);
  $('#outfitKind').value = place ? 'placeoutfit' : 'outfit';
  $('#outfitKind').dispatchEvent(new Event('input'));
  if (place) { $('#outfitBase').value = place; $('#outfitDoes').value = ''; fillDoes(); }
  const titled = w.what.match(/^([^:]{3,90}):\s*([\s\S]+)$/);
  const what = titled && /\b(outfit|look|clothes|set)\b/i.test(titled[1]) ? titled[2] : w.what;
  // In her words, said of her: "around my neck, pockets I can tuck my hands into" (Klein reads it as is).
  $('#outfitWearing').value = what.replace(/^my\s+/i, '').replace(/\bmy\b/gi, 'her').replace(/\bmyself\b/gi, 'herself')
    .replace(/\bme\b/gi, 'her').replace(/\bI\b/g, 'she').replace(/\bI'm\b/g, 'she\'s').trim();
  updateOutfitForm();
  $('#newOutfit').scrollIntoView({ block: 'start' });
}

// An action's id in the page: a library action by its pack and key; a move written by hand also by whose
// it is (two sisters can each have a kiss).
const optId = (o) => `${o.key}|${o.pack}|${o.from || ''}`;
const nameOf = (cid) => state.chooms.find((c) => c.id === cid)?.name || cid[0].toUpperCase() + cid.slice(1);
const dayWords = (d) => (d ? new Date(`${d}T12:00:00`).toLocaleDateString([], { month: 'short', day: 'numeric' }) : '');
// Folded or open, the moves written by hand stay as he left them while he works (a re-render after each tick).
const libraryFolds = {};

function renderLibrary(packs) {
  const byPack = {};
  for (const o of state.options) (byPack[o.pack] ||= []).push(o);
  const lib = $('#library');
  const act = (o) => {
    const id = optId(o);
    const box = el('input', { type: 'checkbox', checked: state.picked.has(id), disabled: !!o.have.length && !o.numbered });
    box.addEventListener('change', () => { box.checked ? state.picked.add(id) : state.picked.delete(id); updatePlanButton(); });
    const made = o.from ? [o.when && dayWords(o.when), o.looks?.length && `made in ${o.looks.join(', ')}`].filter(Boolean).join(', ') : '';
    return el('label', { className: `act${o.have.length ? ' have' : ''}` }, box,
      el('span', { className: 'k' }, short(state.cid, o.name),
        el('small', {}, `${o.seconds} s${o.have.length ? ` · has ${o.have.map((n) => short(state.cid, n)).join(', ')}` : made ? ` · ${made}` : ''}`),
        o.hands ? el('span', { className: 'hands', tip: 'Uses a hand: if her pose holds something (a heart, crossed arms), edit the planned wording to say how she frees it and puts it back' }, 'uses a hand') : null,
        o.refs?.length ? el('span', { className: 'hands', tip: 'It brings its own pictures (what she holds); they come along' }, `${o.refs.length} picture${o.refs.length > 1 ? 's' : ''}`) : null,
        o.check?.length ? el('span', {
          className: 'hands', tip: `These words are about ${o.pack === 'sisters' ? `${nameOf(o.from)} or the clothes she made it in` : `the clothes it was made in (${o.looks.join(', ')})`}, not this look. Once it's planned, Edit it in the planned list to say what fits here.`,
        }, `check: ${o.check.join(', ')}`) : null),
      el('span', { className: 't' }, o.text));
  };
  const pickButton = (acts) => {
    const fresh = acts.filter((o) => !o.have.length);
    if (!fresh.length) return el('span', { className: 'muted' }, 'she has them all');
    const b = el('button', { className: 'ghost', type: 'button', tip: 'Tick every action here she has no clip for yet' }, `Pick the ${fresh.length} she doesn't have`);
    b.addEventListener('click', () => { fresh.forEach((o) => state.picked.add(optId(o))); renderLibrary(packs); });
    return b;
  };
  // Her own moves and her sisters' fold away (Genesis has 53 for a waist-up look), open the first time
  // only for her own.
  const fold = (key, summary, open, ...kids) => {
    const d = el('details', { className: 'pack-fold', open: libraryFolds[key] ?? open }, el('summary', {}, ...summary), ...kids);
    d.addEventListener('toggle', () => { libraryFolds[key] = d.open; });
    return d;
  };
  const own = (p) => {
    const acts = byPack[p.id];
    if (p.id === 'own') {
      return el('section', { className: 'pack' }, fold(`own|${state.cid}`, [el('h3', {}, `${p.title} `, el('small', { className: 'muted' }, `${acts.length}, newest first`))], true,
        el('header', {}, el('p', {}, p.about), pickButton(acts)), el('div', { className: 'acts' }, ...acts.map(act))));
    }
    const bySister = {};
    for (const o of acts) (bySister[o.from] ||= []).push(o);
    return el('section', { className: 'pack' }, fold(`sisters|${state.cid}`, [el('h3', {}, `${p.title} `, el('small', { className: 'muted' }, `${acts.length}`))], false,
      el('header', {}, el('p', {}, p.about)),
      ...Object.entries(bySister).map(([cid, list]) => fold(`sister|${state.cid}|${cid}`, [el('b', {}, nameOf(cid)), el('small', { className: 'muted' }, ` ${list.length}, newest first`)], false,
        el('div', { className: 'acts' }, ...list.map(act))))));
  };
  // Same clips as her other looks: one fold for each of them, open for a look with next to nothing yet.
  const same = (p) => {
    const acts = byPack[p.id], bySib = {};
    for (const o of acts) (bySib[o.from] ||= []).push(o);
    const fresh = Object.values(state.choom.clips).filter((c) => c.from === state.planLook && c.status !== 'dropped').length < 3;
    return el('section', { className: 'pack' }, fold(`same|${state.cid}|${state.planLook}`, [el('h3', {}, `${p.title} `, el('small', { className: 'muted' }, `${acts.length}`))], fresh,
      el('header', {}, el('p', {}, p.about)),
      ...Object.entries(bySib).map(([look, list], i) => fold(`same|${state.cid}|${state.planLook}|${look}`,
        [el('b', {}, `As in ${look}`), el('small', { className: 'muted' }, ` ${list.length}`)], fresh && i === 0,
        el('header', {}, pickButton(list)), el('div', { className: 'acts' }, ...list.map(act))))));
  };
  const blocks = packs.filter((p) => byPack[p.id]).map((p) => {
    if (p.id === 'own' || p.id === 'sisters') return own(p);
    if (p.id === 'same') return same(p);
    const acts = byPack[p.id];
    return el('section', { className: 'pack' },
      el('header', {}, el('h3', {}, p.title), el('p', {}, p.about), pickButton(acts)),
      el('div', { className: 'acts' }, ...acts.map(act)));
  });
  const add = el('button', { className: 'primary', type: 'button', id: 'planAdd', tip: 'Add the ticked actions to her plan: each gets its name, prompt and seed' });
  add.addEventListener('click', attempt(async () => {
    const items = state.options.filter((o) => state.picked.has(optId(o))).map((o) => ({ pack: o.pack, key: o.key, ...(o.from ? { from: o.from } : {}) }));
    const { results, choom } = await api(`/api/choom/${state.cid}/plan`, { look: state.planLook, items });
    state.choom = choom;
    state.picked.clear();
    const made = results.filter(([n]) => n);
    const skipped = results.filter(([n]) => !n).map(([, m]) => m);
    toast(`${made.length} clips planned${skipped.length ? `; skipped: ${skipped.join('; ')}` : ''}`, !!skipped.length && !made.length);
    render();
  }));
  lib.replaceChildren(...blocks, el('div', { className: 'plan-actions' }, add));
  updatePlanButton();
}

function updatePlanButton() {
  const b = $('#planAdd');
  if (!b) return;
  const n = state.options.filter((o) => state.picked.has(optId(o))).length;
  b.disabled = !n;
  b.textContent = n ? `Plan ${n} clip${n > 1 ? 's' : ''} in ${state.planLook}` : 'Pick actions to plan';
}

$('#planLook').addEventListener('change', (e) => { state.planLook = state.planLooks[state.cid] = e.target.value; remember(); state.picked.clear(); renderPlan(); });
$('#customRefs').addEventListener('change', () => { $('#customRefsHint').hidden = !$('#customRefs').files.length; });
$('#customAdd').addEventListener('click', attempt(async () => {
  const key = $('#customKey').value.trim().toLowerCase().replace(/[^a-z0-9]/g, '');
  const text = $('#customText').value.trim();
  if (!key || !text) return toast('Give it a short name and say what she does', true);
  // Its own pictures (a mug she sips from): picture 2, 3 ... in the wording, rendered with the reference model.
  const refs = [...$('#customRefs').files];
  if (refs.length > 4) return toast('Up to four pictures for a clip', true);
  const { results, choom } = await api(`/api/choom/${state.cid}/plan`, {
    look: state.planLook, items: [{ key, text, seconds: Number($('#customSeconds').value), kind: $('#customKind').value,
      refs: refs.length ? await Promise.all(refs.map(readFile)) : undefined }],
  });
  state.choom = choom;
  const [name, message] = results[0];
  toast(name ? `${short(state.cid, name)} planned${message !== 'ok' ? ` (check: ${message})` : ''}` : message, !name);
  if (name) { $('#customKey').value = ''; $('#customText').value = ''; $('#customRefs').value = ''; $('#customRefsHint').hidden = true; }
  render();
}));

// A change of clothes on screen: from one of her waist-up looks to another, or one full body to another.
// At one of her places too: between the place and clothes she wears only there (patio to patio@coolstargaze).
// To lists the looks in the same frame as From, the only ones a change can go to.
const changeFramed = (l) => waistUp(l) || l.split('@')[0] === 'full' || (isPlaceLook(l) && !!state.choom.looks[l]?.does);
function renderChangeForm() {
  const looks = lookOrder(state.choom.looks).filter((l) => changeFramed(l) && state.choom.looks[l].picture);
  const was = $('#changeFrom').value, pick = changeFramed(state.planLook) && looks.includes(state.planLook) ? state.planLook : looks[0];
  $('#changeFrom').replaceChildren(...looks.map((l) => el('option', { value: l, selected: l === (looks.includes(was) ? was : pick) }, l)));
  renderChangeTo();
}
function renderChangeTo() {
  const from = $('#changeFrom').value, base = from.split('@')[0];
  const looks = lookOrder(state.choom.looks).filter((l) => l !== from && l.split('@')[0] === base && state.choom.looks[l].picture);
  const was = $('#changeTo').value;
  $('#changeTo').replaceChildren(...looks.map((l) => el('option', { value: l, selected: l === was }, l)));
  suggestChange();
}
// A first wording for the change, from the two looks (plan.change_wording: her own way of changing, the
// garments before and after, at a place that the place stays still): put in the box to edit, unless he
// has written his own there. Donny, Nov 9: the example was "only a suggestion".
let changeSuggested = '';
async function suggestChange() {
  const from = $('#changeFrom').value, to = $('#changeTo').value, box = $('#changeText');
  if (!from || !to) return;
  const mine = box.value.trim() && box.value !== changeSuggested;
  try {
    const { text } = await api(`/api/changewords/${state.cid}/${encodeURIComponent(from)}/${encodeURIComponent(to)}`);
    if ($('#changeFrom').value !== from || $('#changeTo').value !== to) return;  // changed meanwhile
    if (!mine && (box.value === '' || box.value === changeSuggested)) box.value = text;
    changeSuggested = text;
    box.placeholder = text;
  } catch { /* the placeholder stays */ }
}
$('#changeFrom').addEventListener('input', renderChangeTo);
$('#changeTo').addEventListener('input', suggestChange);
$('#changeAdd').addEventListener('click', attempt(async () => {
  const text = $('#changeText').value.trim();
  if (!text) return toast('Say what happens as she changes', true);
  const { results, choom } = await api(`/api/choom/${state.cid}/change`, {
    from: $('#changeFrom').value, to: $('#changeTo').value, text, seconds: Number($('#changeSeconds').value),
    key: $('#changeKey').value.trim().toLowerCase().replace(/[^a-z0-9]/g, ''),
  });
  state.choom = choom;
  const [name, message] = results[0];
  toast(`${short(state.cid, name)} planned${message !== 'ok' ? ` (check: ${message})` : ''}`);
  $('#changeKey').value = ''; $('#changeText').value = ''; changeSuggested = '';
  render();
}));

// Her changes of clothes, all of them at once. Donny, Nov 19: with 1,900 clips, finding them meant
// hovering one icon after another, and he wants to see "whats done and what could be done next for a
// given outfit to outfit". A table for each framing a change keeps (waist-up, full body, each place),
// with the same looks Change of clothes offers: a row for the look she changes from, a column for the
// look she changes to. A filled square is a change the glass plays; an empty one is a camera cut, and
// clicking it fills in Change of clothes with those two looks. Clicking a made one opens its clips.
const CHANGE_STATES = {  // furthest along first: a square shows the best of its clips
  on: 'on the glass', placed: 'on the glass after the next build', kept: 'kept, not on the glass',
  review: 'rendered, to review', queued: 'in a render queue', planned: 'planned', dropped: 'dropped',
};
function changeState(name) {
  const c = state.choom.clips[name];
  if (c.status === 'kept') return !state.choom.sequence.includes(name) ? 'kept' : state.choom.glass.added.includes(name) ? 'placed' : 'on';
  return { rendered: 'review', queued: 'queued', dropped: 'dropped' }[c.status] || 'planned';
}
const bestChange = (names) => names.map(changeState).sort((a, b) => Object.keys(CHANGE_STATES).indexOf(a) - Object.keys(CHANGE_STATES).indexOf(b))[0];
// "usual" for her usual clothes, the outfit's own name for an outfit, and at a place the clothes she arrives in.
const changeLabel = (l) => (l.includes('@') ? l.split('@')[1] : isPlaceLook(l) ? 'as she arrives' : 'usual');
const changeTitle = (base) => (base === 'main' ? 'Waist-up' : base === 'relaxed' ? 'Waist-up, relaxed pose' : base === 'full' ? 'Full body' : `At her ${base}`);
const dat = (e, d) => { Object.assign(e.dataset, d); return e; };
let changePick = null;  // the square opened below its table ("from|to"); kept across refreshes
function changeGroups() {
  const looks = state.choom.looks, groups = new Map();
  for (const l of lookOrder(looks)) {
    if (!changeFramed(l) || !looks[l].picture) continue;
    const base = l.split('@')[0];
    groups.set(base, [...(groups.get(base) || []), l]);
  }
  return [...groups].filter(([, ls]) => ls.length > 1);
}
function changePairs() {
  const pairs = {};
  for (const [name, c] of Object.entries(state.choom.clips)) {
    if ((c.moods || []).includes('change') && c.from && c.to && c.from !== c.to) (pairs[`${c.from}|${c.to}`] ||= []).push(name);
  }
  return pairs;
}
// Change of clothes, filled in with these two looks and open to write in.
function writeChange(from, to) {
  const d = $('#changeClip');
  d.open = true;
  $('#changeFrom').value = from;
  renderChangeTo();
  $('#changeTo').value = to;
  suggestChange();
  d.scrollIntoView({ behavior: 'smooth', block: 'start' });
  $('#changeText').focus({ preventScroll: true });
}
function renderChanges() {
  const c = state.choom, groups = changeGroups(), pairs = changePairs();
  const ways = groups.flatMap(([, ls]) => ls.flatMap((f) => ls.filter((t) => t !== f).map((t) => `${f}|${t}`)));
  const tally = ways.reduce((a, k) => { const s = pairs[k] ? bestChange(pairs[k]) : 'none'; a[s] = (a[s] || 0) + 1; return a; }, {});
  const glass = (tally.on || 0) + (tally.placed || 0), coming = (tally.kept || 0) + (tally.review || 0) + (tally.queued || 0) + (tally.planned || 0);
  $('#changesCount').textContent = ways.length
    ? `· ${glass} of ${ways.length} ways on the glass${coming ? ` · ${coming} more on the way` : ''}` : '· she needs two looks in the same framing';
  if (changePick && !ways.includes(changePick)) changePick = null;
  const legend = el('div', { className: 'chg-legend' }, ...['on', 'placed', 'kept', 'review', 'planned', 'dropped', 'none'].map((s) => el('span', {},
    el('span', { className: `chg-cell s-${s}` }), s === 'none' ? 'none yet: the glass cuts' : s === 'planned' ? 'planned or queued' : CHANGE_STATES[s])));
  const tables = groups.map(([base, ls]) => {
    const made = (k) => pairs[k] && bestChange(pairs[k]) !== 'dropped';
    const head = el('tr', {}, el('th', { className: 'corner' }, 'from ↓   to →'),
      ...ls.map((t, j) => dat(el('th', { className: 'to', tip: t }, el('span', {}, changeLabel(t))), { c: j })), el('th', {}));
    const rows = ls.map((f, i) => el('tr', {}, dat(el('th', { className: 'from', tip: f }, changeLabel(f)), { r: i }),
      ...ls.map((t, j) => {
        if (f === t) return el('td', { className: 'self' });
        const k = `${f}|${t}`, names = pairs[k] || [], s = names.length ? bestChange(names) : 'none';
        const live = names.filter((n) => changeState(n) !== 'dropped').length;
        const tip = `${changeLabel(f)} → ${changeLabel(t)}\n${names.length
          ? `${names.map((n) => `${short(c.id, n)}: ${CHANGE_STATES[changeState(n)]}`).join('\n')}\n${s === 'dropped' ? 'Only dropped ones, so the glass cuts. ' : ''}Click to see ${names.length > 1 ? 'them' : 'it'}`
          : 'No change yet: the glass cuts. Click to write one'}`;
        return dat(el('td', {}, el('button', {
          type: 'button', className: `chg-cell s-${s}${changePick === k ? ' picked' : ''}`, tip, ariaLabel: tip.replace(/\n/g, '. '),
          onclick: () => { if (!names.length) return writeChange(f, t); changePick = changePick === k ? null : k; renderChanges(); },
        }, live > 1 ? String(live) : '')), { r: i, c: j });
      }),
      el('td', { className: 'count', tip: `ways out of ${f} made` }, `${ls.filter((t) => t !== f && made(`${f}|${t}`)).length}/${ls.length - 1}`)));
    const foot = el('tr', {}, el('th', { className: 'from muted' }, 'ways in'),
      ...ls.map((t) => el('td', { className: 'count in', tip: `ways into ${t} made` }, String(ls.filter((f) => f !== t && made(`${f}|${t}`)).length))), el('td', {}));
    const table = el('table', { className: 'changes-table' }, el('thead', {}, head), el('tbody', {}, ...rows), el('tfoot', {}, foot));
    // The row and column under the pointer light up, so one look's ways out and in are easy to follow.
    table.addEventListener('mouseover', (e) => {
      const cell = e.target.closest('td, th'), { r, c: col } = cell?.dataset || {};
      $$('.hl', table).forEach((x) => x.classList.remove('hl'));
      if (r !== undefined) $(`th.from[data-r="${r}"]`, table)?.classList.add('hl');
      if (col !== undefined) $(`th.to[data-c="${col}"]`, table)?.classList.add('hl');
    });
    table.addEventListener('mouseleave', () => $$('.hl', table).forEach((x) => x.classList.remove('hl')));
    const [pf, pt] = changePick?.split('|') || [];
    return el('div', { className: 'chg-group' }, el('h4', {}, changeTitle(base)), el('div', { className: 'chg-scroll' }, table),
      ls.includes(pf) ? changePairPanel(pf, pt, pairs) : null);
  });
  $('#changesGrid').replaceChildren(legend, ...tables);
}
function changePairPanel(from, to, pairs) {
  const names = pairs[`${from}|${to}`] || [], back = pairs[`${to}|${from}`] || [];
  const backState = back.length ? bestChange(back) : 'none';
  return el('div', { className: 'chg-pair' },
    el('div', { className: 'row' }, el('b', {}, `${from} → ${to}`),
      el('button', { type: 'button', className: 'ghost', tip: 'Change of clothes, filled in with these two looks', onclick: () => writeChange(from, to) }, 'Write another'),
      el('button', { type: 'button', className: 'ghost', onclick: () => { changePick = null; renderChanges(); } }, 'Close')),
    el('div', { className: 'chg-clips' }, ...names.map(changeClip)),
    el('p', { className: 'hint' }, `The other way, ${to} → ${from}: `,
      backState === 'none' || backState === 'dropped'
        ? el('button', { type: 'button', className: 'ghost', onclick: () => writeChange(to, from) }, backState === 'none' ? 'none yet, write it' : 'only dropped, write another')
        : CHANGE_STATES[backState]));
}
function changeClip(name) {
  const c = state.choom.clips[name], s = changeState(name), made = ['rendered', 'kept', 'dropped'].includes(c.status);
  const t = el('div', { className: `chg-thumb s-${s}`, tip: `${c.action || ''}${made ? '\nHover to play, click to watch it large' : ''}` });
  if (c.checks) t.style.backgroundImage = `url("${sheetUrl(name, c.rendered || c.changed)}")`;
  if (made) {
    let hover;
    t.addEventListener('mouseenter', () => {
      hover = setTimeout(() => t.append(el('video', { src: clipUrl(name), muted: true, loop: true, autoplay: true, playsInline: true })), 250);
    });
    t.addEventListener('mouseleave', () => { clearTimeout(hover); $('video', t)?.remove(); });
    t.addEventListener('click', () => play(name));
  }
  return el('figure', { className: 'chg-clip' }, t,
    el('figcaption', {}, el('span', {}, short(state.cid, name)), el('small', { className: 'muted' }, `${CHANGE_STATES[s]} · ${secondsOf(c)} s`)));
}

// --- Plan for many looks at once ------------------------------------------------------------------
// Library actions for many looks in one step (Expressions and Oops for every outfit): tick actions and
// looks, preview what each look gets and how long it renders, then plan. plan.many on the server skips
// what a look already has, so planning twice never makes numbered copies.
const many = { packs: null, actions: [], looks: {}, picked: new Set(), targets: new Set(), preview: null };
const manyKey = (cid, look) => `${cid}|${look}`;
const outfitLook = (l) => l.includes('@') && waistUp(l);
$('#manyPlan').addEventListener('toggle', attempt(async () => { if ($('#manyPlan').open) await renderMany(true); }));
async function renderMany(reload = false) {
  if (!many.packs || reload) {
    const [lib, own] = await Promise.all([api('/api/packs'), api('/api/own-moves')]);
    // The library's packs, then each Choom's moves written by hand ("whisper in all her outfits"); one of
    // them ticked for a sister's look plans it there with its wording.
    many.packs = lib.packs.filter((p) => p.id !== 'own' && p.id !== 'sisters');
    many.actions = (lib.actions || []).map((a) => ({ ...a, pid: `${a.pack}|${a.key}`, label: a.key }));
    for (const cid of [...new Set(own.moves.map((m) => m.choom))].sort((x, y) => (x === state.cid ? -1 : y === state.cid ? 1 : x.localeCompare(y)))) {
      many.packs.push({ id: `own:${cid}`, title: `${nameOf(cid)}'s own moves` });
      const moves = own.moves.filter((m) => m.choom === cid).sort((x, y) => (y.when || '').localeCompare(x.when || ''));
      many.actions.push(...moves.map((m) => ({ pack: `own:${cid}`, key: m.key, text: `${m.text}\n(made in ${m.looks.join(', ')})`, seconds: m.seconds,
                                               pid: `own|${cid}:${m.key}`, label: m.family === 'full' ? `${m.key} (full body)` : m.key })));
    }
    const chooms = await Promise.all(state.chooms.map((c) => api(`/api/choom/${c.id}`)));
    many.looks = Object.fromEntries(chooms.map((d) => [d.id, lookOrder(d.looks)]));
    many.names = Object.fromEntries(chooms.map((d) => [d.id, d.name]));
  }
  const changed = () => { many.preview = null; renderMany(); };
  // Actions, pack by pack: the pack's box ticks all of it.
  $('#manyPacks').replaceChildren(...many.packs.map((p) => {
    const acts = many.actions.filter((a) => a.pack === p.id);
    const ids = acts.map((a) => a.pid);
    const all = el('input', { type: 'checkbox', checked: ids.length && ids.every((i) => many.picked.has(i)) });
    all.indeterminate = !all.checked && ids.some((i) => many.picked.has(i));
    all.addEventListener('change', () => { ids.forEach((i) => (all.checked ? many.picked.add(i) : many.picked.delete(i))); changed(); });
    return el('details', { className: 'many-pack', open: ids.some((i) => many.picked.has(i)) },
      el('summary', {}, el('label', { onclick: (e) => e.stopPropagation() }, all, ` ${p.title}`), el('small', { className: 'muted' }, ` ${acts.length}`)),
      ...acts.map((a) => {
        const id = a.pid;
        const box = el('input', { type: 'checkbox', checked: many.picked.has(id) });
        box.addEventListener('change', () => { box.checked ? many.picked.add(id) : many.picked.delete(id); changed(); });
        return el('label', { className: 'many-act', tip: a.text }, box, ` ${a.label}`, el('small', { className: 'muted' }, ` ${a.seconds} s`));
      }));
  }));
  // Looks, Choom by Choom, with quick picks for outfits.
  const pickLooks = (fn) => () => { many.targets.clear(); for (const [cid, looks] of Object.entries(many.looks)) looks.filter((l) => fn(cid, l)).forEach((l) => many.targets.add(manyKey(cid, l))); changed(); };
  $('#manyQuick').replaceChildren(
    el('button', { className: 'ghost small', type: 'button', onclick: pickLooks((cid, l) => cid === state.cid && outfitLook(l)), tip: `Every outfit of ${state.choom.name}'s, waist up` }, `${state.choom.name}'s outfits`),
    el('button', { className: 'ghost small', type: 'button', onclick: pickLooks((cid, l) => outfitLook(l)), tip: 'Every waist-up outfit of every Choom' }, "Every Choom's outfits"),
    el('button', { className: 'ghost small', type: 'button', onclick: pickLooks(() => false) }, 'None'));
  $('#manyLooks').replaceChildren(...Object.entries(many.looks).map(([cid, looks]) => el('div', { className: 'many-choom' },
    el('b', {}, many.names[cid] || cid),
    el('div', { className: 'many-chips' }, ...looks.map((l) => {
      const box = el('input', { type: 'checkbox', checked: many.targets.has(manyKey(cid, l)) });
      box.addEventListener('change', () => { box.checked ? many.targets.add(manyKey(cid, l)) : many.targets.delete(manyKey(cid, l)); changed(); });
      return el('label', { className: 'chip-check' }, box, ` ${l}`);
    })))));
  // What it would plan.
  const body = () => ({ targets: [...many.targets].map((k) => k.split('|')), items: [...many.picked].map((k) => k.split('|')) });
  const preview = el('button', {
    type: 'button', disabled: !many.targets.size || !many.picked.size, tip: 'Show what each look gets, before anything is planned',
    onclick: attempt(async () => { many.preview = await api('/api/plan-many', { ...body(), preview: true }); renderMany(); }),
  }, 'Preview');
  const p = many.preview;
  const hours = (m) => (m < 90 ? `${m} min` : `${(m / 60).toFixed(1)} h`);
  const go = p && p.clips ? el('button', {
    className: 'primary', type: 'button', tip: 'Plan them all; render from the Planned list of each Choom (or Render now / Schedule there)',
    onclick: attempt(async () => {
      const r = await api('/api/plan-many', { ...body(), preview: false });
      const skipped = r.results.filter(([, n]) => !n);
      toast(`${r.results.length - skipped.length} clips planned in ${r.looks.filter((e) => e.plan.length).length} looks${skipped.length ? `; ${skipped.length} skipped` : ''}`, !!skipped.length);
      await refresh();
      many.preview = await api('/api/plan-many', { ...body(), preview: true });
      renderMany();
    }),
  }, `Plan ${p.clips} clips`) : null;
  $('#manyPreview').replaceChildren(...[el('div', { className: 'row' }, preview, go,
    p ? el('span', { className: 'muted' }, p.clips ? `${p.clips} clips · about ${hours(p.minutes)} of rendering` : 'Nothing new to plan: they have these already') : el('span', { className: 'muted' }, `${many.picked.size} actions × ${many.targets.size} looks ticked`)),
    p ? el('div', { className: 'many-table' }, ...p.looks.map((e) => el('div', { className: 'many-row' },
      el('span', {}, el('b', {}, many.names[e.choom] || e.choom), ` ${e.look}`),
      el('span', { tip: e.plan.map((n) => short(e.choom, n)).join(', ') }, e.plan.length ? `${e.plan.length} to plan` : 'nothing new'),
      el('span', { className: 'muted', tip: e.have.map((n) => short(e.choom, n)).join(', ') }, e.have.length ? `has ${e.have.length}` : ''),
      e.blocked.length ? el('span', { className: 'problem', tip: e.blocked.join('\n') }, `${e.blocked.length} need a picture first`) : el('span', {})))) : null].filter(Boolean));
}

function renderPlanned() {
  const c = state.choom;
  const planned = Object.keys(c.clips).filter((n) => c.clips[n].status === 'planned');
  const queued = Object.keys(c.clips).filter((n) => c.clips[n].status === 'queued');
  const list = $('#planned');
  list.replaceChildren(
    ...(planned.length ? planned.map(plannedItem) : [el('p', { className: 'muted' }, 'Nothing planned. Pick actions on the left.')]),
    ...(queued.length ? [el('p', { className: 'muted' }, queuedSummary(c))] : []));
  const minutes = Math.round(planned.reduce((a, n) => a + clipMinutes(c.clips[n]), 0));
  const box = $('#renderBox');
  if (!planned.length) { box.replaceChildren(); return; }
  const byModel = {};
  for (const n of planned) byModel[modelOf(c.clips[n])] = (byModel[modelOf(c.clips[n])] || 0) + 1;
  const used = Object.keys(byModel);
  const downloads = used.map(modelInfo).filter((m) => m.download);
  const allOn = modelChoice(used.length === 1 ? used[0] : '', attempt(async (mid) => {
    state.choom = (await api(`/api/choom/${state.cid}/model`, { names: planned, model: mid })).choom;
    toast(`Her ${planned.length} planned clip${planned.length === 1 ? '' : 's'} render with ${modelInfo(mid).name}`);
    renderPlanned();
  }), 'Switch every clip planned for her to one model');
  if (used.length > 1) allOn.prepend(el('option', { value: '', selected: true, disabled: true }, 'mixed'));
  const when = el('input', { type: 'time', value: '23:00' });
  const go = (at) => attempt(async () => {
    const r = await api('/api/render', { chooms: [state.cid], at });
    toast(at ? `Queued for ${clock(at)}` : startWords(r, 'Rendering started'));
    await refresh();
    pollJobs();
  })();
  box.replaceChildren(
    el('div', {}, `${planned.length} clips · about ${minutes < 90 ? `${minutes} min` : `${(minutes / 60).toFixed(1)} h`} of rendering. `,
      el('span', { className: 'muted' }, 'The glass runs slower while the GPU renders; about one clip in six comes out wrong, so review them all.')),
    el('div', { className: 'row' }, el('span', { className: 'muted' }, used.length > 1
      ? `On ${used.map((k) => `${modelInfo(k).short} ${byModel[k]}`).join(', ')} (each model loads once). All on:` : 'Model:'), allOn),
    downloads.length ? el('div', { className: 'lint' }, `${downloads.map((m) => `${m.name} isn’t downloaded yet (${m.download} GB): run python3 studio/studio.py models --download ${m.id} in the hologram folder`).join('; ')}, or switch these clips to another model; the render refuses them until then.`) : '',  // replaceChildren writes a null out as the word
    el('div', { className: 'row' },
      el('button', { className: 'primary', type: 'button', onclick: () => go(0), tip: 'Queue every planned clip and start Wan2GP now (the glass runs slower meanwhile)' }, 'Render now'),
      el('span', { className: 'muted' }, 'or at'), when,
      el('button', {
        className: 'ghost', type: 'button', onclick: () => {
          const [h, m] = when.value.split(':').map(Number);
          const t = new Date(); t.setHours(h, m, 0, 0);
          if (t < new Date()) t.setDate(t.getDate() + 1);
          go(Math.round(t / 1000));
        },
        tip: 'Start the render at this time (tonight, while the glass is quiet)',
      }, 'Schedule')));
}

function plannedItem(name) {
  const c = state.choom.clips[name];
  const lint = [...lintOf(c.prompt, c.from === c.to), ...refsLint(c)];
  const text = el('textarea', { rows: 3, value: c.action || '' });
  // A re-roll can be longer too (a full turn that came out rushed in five seconds).
  const length = el('select', { tip: 'How long the clip is; longer clips take longer to render' },
    ...[5, 6, 7, 10, 12, 15].map((s) => el('option', { value: s, selected: s === secondsOf(c) }, `${s} s`)));
  const hint = el('p', { className: 'hint', hidden: true });
  const updateHint = () => { hint.textContent = lengthHint(text.value, Number(length.value)); hint.hidden = !hint.textContent; };
  text.addEventListener('input', updateHint);
  length.addEventListener('input', updateHint);
  updateHint();
  const editing = el('div', { hidden: true }, text, hint,
    el('div', { className: 'row' }, length,
      el('button', {
        className: 'ghost', type: 'button', onclick: attempt(async () => {
          state.choom = (await api(`/api/choom/${state.cid}/rewrite`, { name, text: text.value, seconds: Number(length.value) })).choom;
          renderPlanned();
        }),
      }, 'Save')));
  // Just re-rolled from On the glass: open, in view.
  const opened = state.openPlanned === name;
  if (opened) {
    state.openPlanned = null;
    editing.hidden = false;
  }
  const item = el('div', { className: `planned-item${opened ? ' opened' : ''}` },
    el('div', { className: 'row' }, el('code', {}, short(state.cid, name)), el('span', { className: 'tag' }, c.from), `${secondsOf(c)} s`,
      c.history?.length ? el('span', { className: 'tag' }, `take ${c.history.length + 1}`) : null,
      modelChoice(modelOf(c), attempt(async (mid) => {
        state.choom = (await api(`/api/choom/${state.cid}/model`, { names: [name], model: mid })).choom;
        renderPlanned();
      }), `The model it renders with${c.refs?.length ? ' (its reference version, for the pictures)' : ''}. ${c.history?.length ? `Its last take was made with ${modelInfo(c.history[c.history.length - 1].model || 'h3').name}.` : ''}`)),
    el('div', { className: 'muted' }, c.action || ''),
    refThumbs(c),
    ...lint.map((w) => el('div', { className: 'lint' }, w)),
    editing,
    el('div', { className: 'row' },
      el('button', { className: 'ghost', type: 'button', onclick: () => { editing.hidden = !editing.hidden; }, tip: 'Change what she does or how long it is; the prompt is rebuilt from her look' }, 'Edit'),
      el('button', {
        className: 'ghost', type: 'button', onclick: attempt(async () => {
          state.choom = (await api(`/api/choom/${state.cid}/unplan`, { names: [name] })).choom;
          renderPlanned();
        }),
        tip: c.history?.length ? 'Forget this re-roll and go back to the take she had' : 'Take it out of the plan',
      }, c.history?.length ? 'Keep the old take' : 'Remove')));
  if (opened) requestAnimationFrame(() => { item.scrollIntoView({ block: 'center' }); text.focus(); });
  return item;
}

// A clip's own pictures (Write your own clip), numbered as its wording says them: picture 1 is her.
function refThumbs(c) {
  if (!c.refs?.length) return null;
  return el('div', { className: 'row ref-thumbs', tip: 'Its own pictures: it renders with the reference model, which copies them' },
    ...c.refs.map((f, i) => el('figure', {},
      el('img', { src: pictureUrl(f), alt: `picture ${i + 2}`, loading: 'lazy', onclick: () => window.open(pictureUrl(f)) }),
      el('figcaption', {}, `picture ${i + 2}`))));
}
function refsLint(c) {
  if (!c.refs?.length) return [];
  const named = [...(c.action || '').matchAll(/\bpicture (\d+)\b/gi)].map((m) => Number(m[1]));
  if (!named.length) return ['say which picture holds what (“the mug from picture 2”; picture 1 is her)'];
  const over = named.find((n) => n > c.refs.length + 1);
  return over ? [`there’s no picture ${over}: the added ones are picture 2${c.refs.length > 1 ? ` to ${c.refs.length + 1}` : ''}`] : [];
}

// The same checks as prompts.py, so the page can warn before anything is queued.
const LESSONS = [
  [/\b(no|without|free of) (smoke|mist|fog|haze|glow|light effects?|particles)\b/i, 'names an effect you don’t want (naming it brings it)'],
  [/\b(breath|breathe|breathes|breathing|sigh|sighs|sighing|exhale|exhales|inhale|inhales)\b/i, 'breathing words can bring fog'],
  [/\b(leans? (in|forward|closer)|studies (the viewer )?closely|peers? at|close-?up|moves? closer|steps? (toward|towards|closer))\b/i, 'draws the eye to her face: the camera pushes in'],
  [/\b(zoom|zooms|zooming|dolly|pans|panning|tracking shot|camera moves?)\b/i, 'camera words outside the camera line'],
];
const CAMERA = 'The camera stays locked off, framed exactly as at the start, and never zooms or pushes in.';
function lintOf(prompt, loop) {
  if (!prompt) return [];
  const body = prompt.split('\noverall_soundscape')[0].replace(CAMERA, '');
  const out = LESSONS.filter(([re]) => re.test(body)).map(([re, why]) => `“${body.match(re)[0]}”: ${why}`);
  if (!body.includes('plain pure black background') && !body.includes('fades into pure black all around')) out.push('say “a plain pure black background” in the look’s subject line');
  if (loop && !body.includes('ends exactly as she began')) out.push('a loop should end “exactly as she began”');
  return out;
}

// --- Looks ----------------------------------------------------------------------------------------
function renderLooks() {
  const c = state.choom;
  renderOutfitForm();
  renderDrafts();
  // What he typed in a card and hasn't saved stays through a redraw (another tab and back, a picture
  // picked, a look made): the cards used to be rebuilt from the saved looks, and Save then saved the old
  // text again (Dec 12: his Subject without Optic's heart "came back").
  const unsaved = {};
  $$('#looksGrid [data-dirty][data-field]').forEach((e) => { unsaved[`${e.dataset.look}/${e.dataset.field}`] = e.value; });
  const field = (look, name, node) => {
    if (!node) return node;
    Object.assign(node.dataset, { look, field: name });
    if (`${look}/${name}` in unsaved) { node.value = unsaved[`${look}/${name}`]; node.dataset.dirty = '1'; }
    return node;
  };
  $('#looksGrid').replaceChildren(...lookOrder(c.looks).map((look) => {
    const l = c.looks[look];
    const subject = field(look, 'subject', el('textarea', { rows: 5, value: l.subject || '' }));
    const keep = field(look, 'keep', el('textarea', { rows: 2, value: l.keep || '' }));
    const ending = field(look, 'ending', el('textarea', { rows: 2, value: l.ending || '' }));
    // An outfit's closet words: what she can ask for it by (glass_wear). Sent only when changed, so
    // words read from her clothes keep following them.
    const words = look.includes('@') ? (c.closet?.[look] || []).join(', ') : null;
    const closet = field(look, 'closet', words === null ? null : el('input', { value: words }));
    // What she wears in an outfit: the Subject's clothes follow it when it changes (server side), and an
    // outfit's full body made later starts from it. Sent only when changed.
    const wears = field(look, 'wears', look.includes('@') ? el('input', { value: l.wearing || '', placeholder: 'read from the Subject until set' }) : null);
    // What Klein keeps of her when a new look starts from this one (only waist-up looks are starting
    // points). Sent only when changed.
    const kleinKeep = field(look, 'kleinKeep', waistUp(look) ? el('textarea', { rows: 2, value: l.kleinKeep || '', placeholder: 'her face, expression, hair and pose' }) : null);
    const save = el('button', {
      className: 'ghost', type: 'button', onclick: attempt(async () => {
        const wearsChanged = wears && wears.value.trim() !== (l.wearing || '');
        state.choom = (await api(`/api/choom/${state.cid}/look`, {
          look, subject: subject.value, keep: keep.value, ending: ending.value,
          ...(closet && closet.value !== words ? { tags: closet.value } : {}),
          ...(wearsChanged ? { wearing: wears.value } : {}),
          ...(kleinKeep && kleinKeep.value.trim() !== (l.kleinKeep || '') ? { kleinKeep: kleinKeep.value.trim().replace(/[,. ]+$/, '') } : {}),
        })).choom;
        const inQueue = Object.values(state.choom.clips).filter((k) => k.status === 'queued' && (k.from === look || k.to === look)).length;
        toast(`${look} saved; clips planned from now on use it` + (inQueue
          ? `. ${inQueue} of its clips are already queued to render and keep their old prompt (cancel that render and render again to use the new one)` : ''));
        markClean(save.closest('.look-card'));
        if (wearsChanged) renderLooks(); // the Subject now names the new clothes
      }),
      tip: 'Save the look; clips planned from now on use it (rendered clips keep their prompts)',
    }, 'Save');
    const s = c.stats[look] || { onGlass: 0 };
    return el('article', { className: 'look-card' },
      l.picture ? el('img', { src: pictureUrl(l.picture), alt: `${c.name}, ${look}`, loading: 'lazy' }) : el('div', { className: 'empty' }, 'no picture'),
      el('div', {},
        el('h3', {}, look),
        el('p', { className: 'muted' }, `${l.picture || 'no picture'} · ${s.onGlass} clips on the glass`),
        el('p', {}, readinessLine(look), (c.readiness?.looks[look]?.kept && !c.readiness.looks[look].placed)
          ? el('button', { className: 'ghost small', type: 'button', onclick: attempt(() => placeAll(look)), tip: 'Put all its kept clips on the glass (then build)' }, 'Put them on the glass') : null),
        !l.picture && !(c.drafts || {})[look] ? firstPicture(look, l) : null,
        el('label', {}, 'Subject', subject),
        wears && el('label', { tip: 'What she wears in this look. Changing it puts the new clothes in the Subject (unless you edit the Subject too, then yours stands), and a full body of this outfit made later starts from it' }, 'She wears', wears),
        el('label', {}, 'Keep line', keep), el('label', {}, 'Loop ending', ending),
        kleinKeep ? el('label', { tip: 'What Klein keeps of her when a new look starts from this one (an outfit, its full body, her asleep): her face and what makes her herself, like Genesis\'s glasses and motes or Optic\'s headphones and heart. Outfits made from this look inherit it. A full body adds her clothes and leaves out her arms, hands and pose, since it stands relaxed' }, 'What Klein keeps', kleinKeep) : null,
        closet && el('label', { tip: 'Words she can ask for this outfit by (“my red dress”): the garment, its colour. Read from what she wears unless you change them; empty goes back to those' }, 'Closet words', closet),
        el('div', { className: 'row' }, save, ...lookTools(look))));
  }));
}

// Renaming an outfit (all its looks, clips and their files move; project.rename_outfit) and deleting a
// look (project.delete_look), each confirmed in the page first.
function lookTools(look) {
  const o = look.split('@')[1];
  return [
    o ? el('button', { className: 'ghost', type: 'button', onclick: attempt(() => renameOutfit(o)), tip: `Give the outfit ${o} a new name: its looks, clips and their files all move. The name starts with when she wears it (day, hot, evening, cold, night). Not while its clips are on the glass` }, 'Rename outfit') : null,
    look !== 'main' ? el('button', { className: 'ghost', type: 'button', onclick: attempt(() => deleteLook(look)), tip: 'Take this look out of her project (its picture file stays). Not while clips that aren\'t dropped use it' }, 'Delete look') : null,
  ].filter(Boolean);
}
async function renameOutfit(o) {
  const looks = Object.keys(state.choom.looks).filter((l) => l.split('@')[1] === o);
  const to = await ask({ title: `Rename the outfit ${o}`, text: `Its looks (${looks.join(', ')}), its clips and their files get the new name. It starts with when she wears it: day, hot, evening, cold or night.`, input: 'New name', value: o, ok: 'Rename' });
  if (!to || to === o) return;
  const r = await api(`/api/choom/${state.cid}/renameoutfit`, { from: o, to: to.trim().toLowerCase() });
  state.choom = r.choom;
  toast(`${o} is ${to} now: ${looks.length} looks and ${Object.keys(r.renamed).length} clips renamed`);
  render();
}
async function deleteLook(look) {
  if (!(await ask({ title: `Delete ${look}?`, text: 'It goes from her project; its picture file stays in clean/. Clips that use it have to be dropped (or removed from the plan) first.', ok: 'Delete', danger: true }))) return;
  let r;
  try {
    r = await api(`/api/choom/${state.cid}/deletelook`, { look });
  } catch (e) {
    if (!/dropped clip/.test(e.message)) throw e;
    if (!(await ask({ title: `Delete ${look} and its dropped clips?`, text: `${e.message}, with their history. Their files stay in clips/.`, ok: 'Delete both', danger: true }))) return;
    r = await api(`/api/choom/${state.cid}/deletelook`, { look, withDropped: true });
  }
  state.choom = r.choom;
  toast(`${look} deleted${r.deleted.length ? `, with ${r.deleted.length} dropped clip${r.deleted.length > 1 ? 's' : ''}` : ''}`);
  render();
}
// A question in the page (the browser's own confirm and prompt can't be styled or tested): resolves
// to true, the typed text, or null when cancelled.
function ask({ title, text, input, value = '', ok = 'OK', cancel = 'Cancel', danger = false }) {
  const d = $('#askDialog');
  $('#askCancel').textContent = cancel;
  $('#askTitle').textContent = title;
  $('#askText').textContent = text || '';
  $('#askLabel').hidden = !input;
  $('#askInputName').textContent = input || '';
  $('#askInput').value = value;
  $('#askOk').textContent = ok;
  $('#askOk').classList.toggle('danger', danger);
  return new Promise((resolve) => {
    const done = (v) => { d.close(); $('#askOk').onclick = $('#askCancel').onclick = d.onclose = null; resolve(v); };
    $('#askOk').onclick = () => done(input ? $('#askInput').value : true);
    $('#askCancel').onclick = () => done(null);
    d.onclose = () => resolve(null);
    $('#askInput').onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); $('#askOk').click(); } };
    d.showModal();
    (input ? $('#askInput') : $('#askOk')).focus();
  });
}

// A look with no picture and no versions waiting: a new Choom whose first Klein versions were all
// discarded. Every other way to make a picture starts from one she has, so Klein cleans up her source
// picture again, from the last prompt (change it first if those versions went wrong).
function firstPicture(look, l) {
  const prompt = el('textarea', { rows: 4, value: l.klein || state.cleanPrompt || '' });
  const count = el('select', {}, ...[2, 3, 4, 6].map((n) => el('option', { value: n, selected: n === 3 }, `${n} versions`)));
  return el('div', { className: 'first-picture' },
    el('p', { className: 'muted' }, 'She has no picture for this look yet. Klein can clean up her source picture again:'),
    el('label', {}, 'Klein prompt', prompt),
    el('div', { className: 'row' }, count, el('button', {
      type: 'button', onclick: attempt(async () => {
        state.choom = (await api(`/api/choom/${state.cid}/reclean`, { look, prompt: prompt.value, count: Number(count.value) })).choom;
        toast('Klein is making new versions from her source picture; they show up here when done');
        renderLooks();
        pollJobs();
      }),
      tip: 'Make new versions of her first picture from the picture you gave when you added her',
    }, 'Make pictures again')));
}

// --- New looks: outfits, full body, asleep, places (Klein), the empty glass -----------------------
const draftUrl = (f) => `/media/draft/${encodeURIComponent(f.replace(/^drafts\//, ''))}`;
const WHEN = { evening: 'evenings, 6 to 11 pm', cold: 'cold days (under 45°F)', cool: 'cool days and nights (under 60°F)', hot: 'hot days (over 85°F)', day: 'daytime, taking turns with her usual clothes',
  night: 'nights, from 10 pm until she wakes (she sleeps in it)', chosen: 'only when she chooses it herself (glass_wear); she sleeps in it if it has an asleep look' };
// A new picture for a look she has, when it's the colour that's wrong (pictures.TRUE_COLOR_PROMPT).
const TRUE_COLOR = 'Make this picture look natural and true to life: clean neutral white light with accurate, realistic skin tones and colours and no colour cast. '
  + 'Keep everything else exactly the same: her face, expression, hair, clothes and pose, the framing, and the pure black background.';
const waistUp = (l) => ['main', 'relaxed'].includes(l.split('@')[0]);
// One of her places (the patio, the campfire), or clothes she wears only there (patio@coolstargaze).
const isPlaceLook = (l) => !['main', 'relaxed', 'full', 'asleep', 'gone', 'circle', 'circleside'].includes(l.split('@')[0]);
let promptEdited = false;
// The clothes of a look without what she has on that isn't clothes (pictures.clothes_of): its "She wears",
// else read from its Subject.
const ACCESSORY = /\b(headphones|headset|earbuds|earphones|glasses|spectacles|sunglasses|goggles|visor|earrings?|necklace|pendant|locket|choker|bracelets?|bangles?|wristwatch|rings?|piercings?|tattoos?|implants?|hair ?clips?|hairpins?|barrettes?|headband|tiara|circlet|ribbon)\b/i;
const ITEM_END = /\s+(?:in front of|in|on|with|at|against|to|close to|over|under|up|around|from|by|resting|tucked)\s/;
function clothesOf(look) {
  if ((look?.wearing || '').trim()) return look.wearing.trim().replace(/\.$/, '');
  const m = (look?.subject || '').match(/wearing (.+?)(, (?:glows|glowing|softly|against|her|in |standing|holding))/);
  const clothes = (m ? m[1] : '').split(/,\s*(?:and\s+)?|\s+and\s+/).map((i) => i.trim()).filter((i) => i && !ACCESSORY.test(`${i} `.split(ITEM_END)[0]));
  return clothes.length ? clothes.slice(0, -1).join(', ') + (clothes.length > 1 ? ' and ' : '') + clothes[clothes.length - 1] : '';
}
// A new picture for a look, started from another waist-up look: this look's clothes in that look's pose.
const otherPose = () => {
  const t = $('#outfitTarget').value, b = $('#outfitBase').value;
  return $('#outfitKind').value === 'redo' && !!t && !!b && t !== b && waistUp(t) && waistUp(b) && !!clothesOf(state.choom.looks[t]);
};
const outfitKind = () => $('#outfitKind').value;
// The same instructions as studio/pictures.py, shown so they can be edited before Klein runs.
function kleinPrompt() {
  const baseId = $('#outfitBase').value, base = state.choom.looks[baseId] || {};
  const wearing = $('#outfitWearing').value.trim().replace(/\.$/, '');
  let keep = (base.kleinKeep || 'her face, expression, hair and pose').replace(/[,. ]+$/, '');
  // An outfit on one of her full bodies: the keep line of the clothes she's in there, waist-up, without
  // her arms, and her pose, so the two full bodies match (as the server writes it).
  const own = state.choom.looks[baseId.includes('@') ? `main@${baseId.split('@')[1]}` : 'main']?.kleinKeep;
  if (outfitKind() === 'outfit' && baseId.split('@')[0] === 'full' && !base.kleinKeep && own) keep = `${fullKeep(own)}, and her pose`;
  // A full body or asleep picture keeps her clothes too: they are the point of an outfit's full body
  // (pictures.with_clothes). A full body stands relaxed, so it keeps no arms, hands or pose (Eve's crossed
  // arms), and what she holds without how (pictures.full_keep).
  const withClothes = (k) => (!k ? 'her face, hair and clothes' : /clothes/.test(k) ? k : `${k.replace(/,\s+and\s+(?=[^,]*$)/, ', ')}, and her clothes`);
  const kept = withClothes(base.kleinKeep ? keep : '');
  if (outfitKind() === 'full') {
    return 'Show her from head to toe, standing relaxed and facing the viewer, her whole figure in frame with a little black space above her head and below her feet. '
      + `Keep ${withClothes(base.kleinKeep ? fullKeep(keep) : '')} exactly as in the picture, with the same light on the same pure black background.${wearing ? ` She wears ${wearing}.` : ''}`;
  }
  if (outfitKind() === 'redo') {
    // From another waist-up look's picture: that picture with her clothes changed into this look's, so she
    // stands as she does there (pictures.redo_prompt). From its own picture: the colour put right.
    const clothes = otherPose() ? clothesOf(state.choom.looks[$('#outfitTarget').value]) : '';
    return clothes ? `Change her clothes: she now wears ${clothes}. Keep everything else exactly the same: ${keep}, the lighting, the framing, and the pure black background.` : TRUE_COLOR;
  }
  if (outfitKind() === 'place') {  // pictures.place_prompt: from her full body, keeping what her main look keeps
    const own = (base.kleinKeep || state.choom.looks.main?.kleinKeep || '').replace(/[,. ]+$/, '');
    const idea = chosenIdea(), frame = (idea?.frame || 'her whole figure in frame').replace(/[. ]+$/, '');
    const keepIt = withClothes(own ? fullKeep(own) : '');
    if ($('#outfitScene').checked) {
      return `Show her ${wearing || '…'}, ${frame}. ${idea?.setting || SCENE_SETTING} Keep ${keepIt} exactly as in the picture.`;
    }
    return `Show her ${wearing || '…'}, ${frame} with a little black space around her. `
      + `Keep ${keepIt} exactly as in the picture, with the same light on the same pure black background.`;
  }
  if (outfitKind() === 'placeoutfit') {  // pictures.place_outfit_prompt: only her clothes change (her pose too, if given)
    const place = state.choom.looks[baseId.split('@')[0]] || {};
    const own = (base.kleinKeep || state.choom.looks.main?.kleinKeep || 'her face, expression and hair').replace(/[,. ]+$/, '').replace(/,\s+and\s+(?=[^,]*$)/, ', ');
    const does = $('#outfitDoes').value.trim().replace(/\.$/, '');
    const newPose = does && does !== (place.does || '').trim().replace(/\.$/, '');
    const kept = [own, ...(newPose ? [] : ['her pose']), 'anything she holds',
      ...(place.scene ? ['the setting around her and its light', 'the black all around it'] : ['the lighting', 'the pure black background'])];
    return `Change her clothes: she now wears ${wearing || '…'}.${newPose ? ` She is ${does}.` : ''} Keep everything else exactly the same: ${kept.join(', ')}, and the framing.`;
  }
  if (outfitKind() === 'asleep') {
    return 'She has dozed off peacefully: her eyes are gently closed, her face is soft and relaxed, and her head tips slightly down and to one side. '
      + `Keep everything else exactly the same: ${kept}, the lighting, the framing, and the pure black background.`;
  }
  return `Change her clothes: she now wears ${wearing || '…'}. Keep everything else exactly the same: ${keep}, the lighting, the framing, and the pure black background.`;
}
// Ready-made activities and places (activities.json): picking one fills in the form.
const SCENE_SETTING = 'Warm light falls softly on her and fades smoothly into pure black all around, so that only black touches the edges of the picture.';
let ideas = [];
const chosenIdea = () => ideas.find((i) => i.id === $('#outfitIdea').value) || null;
async function loadIdeas() {
  if (ideas.length) return;
  ideas = (await api('/api/activities')).presets;
  $('#outfitIdea').replaceChildren(el('option', { value: '' }, 'My own (write it below)'),
    ...ideas.map((i) => el('option', { value: i.id }, `${i.title}${i.start === 'outfit' ? ' (from an outfit\'s full body)' : ''}`)));
}
// The full body an idea starts from: her usual one, or for a workout an outfit's full body named by its
// hint words, tried in order (Eve's full@dayspandex before anything "tank"), never one she wears only when
// she chooses it (the glass would put it on for the workout), else her usual one.
function ideaBase(idea, bases) {
  const usual = bases.includes('full') ? 'full' : bases[0];
  if (idea.start !== 'outfit') return usual;
  const outfits = bases.filter((l) => l.startsWith('full@') && !l.startsWith('full@chosen'));
  for (const w of idea.startHint || []) {
    const hit = outfits.find((l) => l.includes(w));
    if (hit) return hit;
  }
  return usual;
}
$('#outfitIdea').addEventListener('input', () => {
  const idea = chosenIdea();
  promptEdited = false;
  if (idea) {
    $('#outfitName').value = idea.name;
    $('#outfitWearing').value = idea.does;
    $('#outfitScene').checked = !!idea.scene;
    const bases = [...$('#outfitBase').options].map((o) => o.value);
    $('#outfitBase').value = ideaBase(idea, bases);
  }
  updateOutfitForm();
});
$('#outfitScene').addEventListener('input', () => { promptEdited = false; updateOutfitForm(); });
// pictures.full_keep: her keep line without her pose, for a full body.
const POSE_WORDS = /\b(arms?|hands?|fingers?|pose|posture|crossed|clasped|raised|at her sides?)\b/i;
function fullKeep(keep) {
  return keep.replace(/[,. ]+$/, '').split(/,\s*(?:and\s+)?/).map((p) => p.trim()).filter(Boolean)
    .map((p) => { const held = p.match(/^(.+?)\s+(?:that\s+)?she\s+(?:holds|is holding|carries)\b/i); return held ? held[1] : POSE_WORDS.test(p) ? null : p; })
    .filter(Boolean).join(', ');
}
function outfitLookId() {
  const kind = outfitKind(), b = $('#outfitBase').value, o = b.split('@')[1];
  if (kind === 'redo') return $('#outfitTarget').value;
  // A full body or asleep look started from an outfit is that outfit's own (full@dayspandex, asleep@night).
  if (kind === 'full' || kind === 'asleep') return o ? `${kind}@${o}` : kind;
  const name = $('#outfitName').value.toLowerCase().replace(/[^a-z0-9]/g, '');
  if (kind === 'gone') return 'gone';
  if (kind === 'place') return name || '…';
  if (kind === 'placeoutfit') return `${b.split('@')[0]}@${$('#outfitWhen').value}${name}`;  // clothes she wears only there
  return `${b.split('@')[0]}@${$('#outfitWhen').value}${name}`;  // from another outfit too, in its pose
}
function updateOutfitForm() {
  const kind = outfitKind();
  $$('#newOutfit .when').forEach((e) => { e.hidden = kind !== 'outfit' && kind !== 'placeoutfit'; });
  $$('#newOutfit .named').forEach((e) => { e.hidden = !['outfit', 'place', 'placeoutfit'].includes(kind); });
  $$('#newOutfit .placeoutfit').forEach((e) => { e.hidden = kind !== 'placeoutfit'; });
  $('#outfitWhenLabel').textContent = kind === 'placeoutfit' ? 'She wears them there on' : 'She wears it on';
  $$('#newOutfit .redo').forEach((e) => { e.hidden = kind !== 'redo'; });
  $$('#newOutfit .place').forEach((e) => { e.hidden = kind !== 'place'; });
  if (kind === 'place') loadIdeas().catch(() => {});
  $$('#newOutfit .klein').forEach((e) => { e.hidden = kind === 'gone'; });
  $('#newOutfit .wearing').hidden = kind === 'asleep' || kind === 'redo' || kind === 'gone';
  $('#outfitNameLabel').textContent = kind === 'place' ? 'Name (dumbbells, patio)' : kind === 'placeoutfit' ? 'Name (stargaze, blanket)' : 'Name (optional)';
  $('#outfitName').placeholder = kind === 'place' ? 'campfire' : kind === 'placeoutfit' ? 'stargaze' : 'dress';
  $('#outfitWearingLabel').textContent = kind === 'full' ? 'What she wears below the waist (optional; her top is kept)'
    : kind === 'place' ? 'Where she is and how' : kind === 'placeoutfit' ? 'She wears there' : 'She now wears';
  $('#outfitWearing').placeholder = kind === 'place' ? 'sitting on the ground beside a small campfire, her knees drawn up and her hands held toward the flames, looking up at the viewer'
    : 'a long burgundy dress with thin straps';
  $('#outfitMake').textContent = kind === 'gone' ? 'Make it' : 'Make pictures';
  if (!promptEdited) $('#outfitPrompt').value = kleinPrompt();
  const id = outfitLookId();
  if (kind === 'redo') {
    const n = Object.values(state.choom.clips).filter((c) => (c.from === id || c.to === id) && c.status !== 'dropped').length;
    const b = $('#outfitBase').value;
    $('#outfitLook').textContent = otherPose()
      ? `${id} gets a new picture made from ${b}: she stands as in ${b} (its arms, what it holds or doesn't), in ${id}'s clothes (${clothesOf(state.choom.looks[id])}). Its Subject becomes ${b}'s with those clothes, and its ${n} clip${n === 1 ? '' : 's'} will be planned again from it (old takes kept)`
      : b && b !== id
        ? `${id} gets the new picture, made from ${b}'s picture: say in the prompt what should change (as it stands it asks only for truer colour, so you would get ${b} back). Its ${n} clip${n === 1 ? '' : 's'} will be planned again from it (old takes kept)`
        : `${id} gets the new picture; its ${n} clip${n === 1 ? '' : 's'} will be planned again from it (old takes kept)`;
  } else {
    $('#outfitLook').textContent = state.choom.looks[id]?.picture ? `she already has ${id}${kind === 'outfit' ? ': give it a name' : ''}` : `becomes the look ${id}`;
  }
}
function renderOutfitForm() {
  // Klein can start from any of her waist-up looks (an outfit too; asleep only from her usual clothes,
  // a night outfit or a chosen one), and a new picture for a look from any look at all.
  const kind = outfitKind(), looks = state.choom.looks;
  const withPicture = lookOrder(looks).filter((l) => looks[l].picture);
  // A place starts from her full body (or a waist-up look): it's framed wide like the full body.
  // An outfit can start from a full body too (its clothes changed on her whole figure, for a full-body change).
  const bases = withPicture.filter((l) => kind === 'redo' || (kind === 'place' && l.split('@')[0] === 'full') ||
                                          (kind === 'placeoutfit' && isPlaceLook(l) && !!looks[l].does) ||
                                          (kind === 'outfit' && l.split('@')[0] === 'full') ||
                                          (kind !== 'placeoutfit' && waistUp(l) && (kind !== 'asleep' || !l.includes('@') || /^(night|chosen)/.test(l.split('@')[1]))));
  const wasTarget = $('#outfitTarget').value;
  $('#outfitTarget').replaceChildren(...withPicture.map((l) => el('option', { value: l, selected: l === (wasTarget || state.planLook) }, l)));
  const home = state.choom.sequence.length ? state.choom.clips[state.choom.sequence[0]].from : bases[0];
  const wardrobeBase = bases.find((l) => state.choom.looks[l].wardrobe) || home;
  const was = kind === 'place' ? (chosenIdea() ? ideaBase(chosenIdea(), bases) : bases.includes($('#outfitBase').value) ? $('#outfitBase').value : 'full')
    : kind === 'placeoutfit' ? (bases.includes($('#outfitBase').value) ? $('#outfitBase').value : bases[0]) : $('#outfitBase').value;
  $('#outfitBase').replaceChildren(...bases.map((l) => el('option', { value: l, selected: l === (was || wardrobeBase) }, l)));
  if (!$('#outfitWhen').options.length) $('#outfitWhen').replaceChildren(...Object.entries(WHEN).map(([k, v]) => el('option', { value: k }, v)));
  fillDoes();
  updateOutfitForm();
}
// Clothes for a place: her pose there starts as the place's (or the look's she starts from), and follows a
// change of the starting look unless he wrote a new one.
let doesFrom = null;
function fillDoes() {
  if (outfitKind() !== 'placeoutfit') return;
  const b = $('#outfitBase').value, now = $('#outfitDoes').value.trim();
  if (!now || now === (state.choom.looks[doesFrom]?.does || '').trim()) $('#outfitDoes').value = state.choom.looks[b]?.does || '';
  doesFrom = b;
}
$('#outfitBase').addEventListener('input', fillDoes);
['outfitBase', 'outfitWhen', 'outfitName', 'outfitWearing', 'outfitDoes'].forEach((id) => $(`#${id}`).addEventListener('input', updateOutfitForm));
// A prompt changed by hand still takes what she wears: typing in "She now wears" puts it in place of the
// clothes the prompt names (after "wears", to the end of that sentence). It used to stop following once
// the prompt was touched anywhere ("Change her clothes and hair"), and Discard brings such a prompt back:
// four tries at Genesis's worn shop shirt sent Klein the same new button-down (2026-10-16).
const WEARS = /(\bwears )([\s\S]*?)(\.(?=\s|$))/;
function followWearing() {
  if (!promptEdited) return;
  const p = $('#outfitPrompt'), wearing = $('#outfitWearing').value.trim().replace(/\.$/, '');
  if (outfitKind() === 'full') {  // optional there: its own sentence at the end
    const without = p.value.replace(/\s*She wears [\s\S]*?\.(?=\s|$)/, '');
    p.value = wearing ? `${without} She wears ${wearing}.` : without;
  } else if (WEARS.test(p.value)) {
    p.value = p.value.replace(WEARS, (all, before, clothes, after) => `${before}${wearing || '…'}${after}`);
  }
}
$('#outfitWearing').addEventListener('input', followWearing);
$('#outfitRefs').addEventListener('change', () => { $('#outfitRefsHint').hidden = !$('#outfitRefs').files.length; });
// A new picture for a look starts from that look's own picture unless you choose another.
$('#outfitTarget').addEventListener('input', () => { $('#outfitBase').value = $('#outfitTarget').value; updateOutfitForm(); });
const readFile = (file) => new Promise((ok, fail) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => fail(r.error); r.readAsDataURL(file); });
$('#outfitKind').addEventListener('input', () => {
  promptEdited = false;
  renderOutfitForm();
  if (outfitKind() === 'redo') { $('#outfitBase').value = $('#outfitTarget').value; updateOutfitForm(); }
});
$('#outfitPrompt').addEventListener('input', () => { promptEdited = true; });
$('#outfitMake').addEventListener('click', attempt(async () => {
  if (outfitKind() === 'gone') {
    state.choom = (await api(`/api/choom/${state.cid}/outfit`, { kind: 'gone', base: 'main' })).choom;
    toast('The empty glass is ready: plan “Walking on and off” in her full body (and main, to vanish and appear)');
    renderLooks();
    return;
  }
  if (outfitKind() === 'place' && !/^[a-z][a-z0-9]*$/.test($('#outfitName').value.trim().toLowerCase())) return toast('Name the place (letters and digits: campfire)', true);
  if (outfitKind() === 'place' && !$('#outfitWearing').value.trim() && !promptEdited) return toast('Say where she is and how', true);
  if (outfitKind() === 'outfit' && !$('#outfitWearing').value.trim() && !promptEdited) return toast('Say what she wears', true);
  if (outfitKind() === 'placeoutfit' && !$('#outfitWearing').value.trim()) return toast('Say what she wears there', true);
  if (outfitKind() === 'placeoutfit' && !/^[a-z][a-z0-9]*$/.test($('#outfitName').value.trim().toLowerCase())) return toast('Name the clothes (letters and digits: stargaze)', true);
  // A prompt changed before "She now wears" was filled in stops following it and keeps the "…" where her
  // clothes go: Genesis's shop shirt and ponytail never reached Klein that way (2026-10-16).
  if ($('#outfitPrompt').value.includes('wears …')) {
    const wearing = $('#outfitWearing').value.trim().replace(/\.$/, '');
    if (!wearing) return toast('The prompt still says “…” where her clothes go: say what she wears', true);
    $('#outfitPrompt').value = $('#outfitPrompt').value.replace('wears …', `wears ${wearing}`);
  }
  // Klein reads only the prompt, and the look's Subject line is written from "She now wears": they have
  // to name the same clothes, or the picture and its clips go two ways (a new shirt said to be worn).
  const wears = $('#outfitWearing').value.trim().replace(/\.$/, '');
  if (wears && ['outfit', 'full', 'placeoutfit'].includes(outfitKind()) && !$('#outfitPrompt').value.includes(wears)) {
    return toast('The prompt names different clothes from “She now wears”, and Klein only reads the prompt: make them the same', true);
  }
  const file = $('#outfitUpload').files[0], refs = [...$('#outfitRefs').files];
  state.choom = (await api(`/api/choom/${state.cid}/outfit`, {
    kind: outfitKind(), base: $('#outfitBase').value, when: $('#outfitWhen').value, name: $('#outfitName').value,
    wearing: $('#outfitWearing').value, prompt: $('#outfitPrompt').value, count: Number($('#outfitCount').value),
    look: $('#outfitTarget').value, upload: file ? await readFile(file) : undefined,
    ...(outfitKind() === 'place' ? { scene: $('#outfitScene').checked, activity: chosenIdea()?.id || undefined } : {}),
    ...(outfitKind() === 'placeoutfit' ? { does: $('#outfitDoes').value } : {}),
    refs: refs.length ? await Promise.all(refs.map(readFile)) : undefined,
  })).choom;
  $('#outfitUpload').value = ''; $('#outfitRefs').value = ''; $('#outfitRefsHint').hidden = true;
  promptEdited = false;
  $('#outfitWearing').value = ''; $('#outfitName').value = ''; $('#outfitIdea').value = ''; $('#outfitScene').checked = false; $('#outfitDoes').value = '';
  toast('Klein is making the pictures; they show up here when done (after any render ahead of it)');
  renderLooks();
  pollJobs();
}));

function renderDrafts() {
  const drafts = state.choom.drafts || {};
  $('#drafts').replaceChildren(...Object.entries(drafts).map(([look, d]) => el('section', { className: 'draft' },
    el('h3', {}, look),
    el('p', { className: 'muted' }, d.wearing ? `She wears ${d.wearing}. ` : '', d.status === 'making' ? 'Klein is making the pictures\u2026'
      : d.status === 'failed' ? 'Klein failed; see the work list.' : 'Pick the one that keeps her most herself.'),
    el('div', { className: 'pics' }, ...(d.pictures || []).map((f) => el('figure', {},
      el('img', { src: draftUrl(f), alt: `${look} version`, loading: 'lazy', onclick: () => { $('#zoomImg').src = draftUrl(f); $('#zoom').showModal(); } }),
      el('button', {
        className: 'ghost', type: 'button', onclick: attempt(async () => {
          const res = await api(`/api/choom/${state.cid}/adopt`, { look, picture: f });
          state.choom = res.choom;
          // Its Subject may be new (her clothes in another look's pose): an unsaved edit of the old one goes.
          $$('#looksGrid [data-dirty]').filter((e) => e.dataset.look === look).forEach((e) => { delete e.dataset.dirty; });
          toast(res.replanned ? `${look} has its new picture: ${res.replanned.length} clips planned again; render them from Plan & render`
            : `${look} is a look now: plan its clips in Plan & render`);
          renderLooks();
        }),
        tip: 'Make this version the look',
      }, 'Use this one')))),
    el('div', { className: 'row' }, el('button', {
      className: 'ghost', type: 'button', onclick: attempt(async () => {
        state.choom = (await api(`/api/choom/${state.cid}/discard`, { look })).choom;
        renderLooks();
        refillOutfitForm(look, d);
      }),
      tip: 'Throw these versions away and put their settings back in the form, to change the prompt and try again (the files stay in clean/drafts)',
    }, 'Discard')))));
}
// Discarded versions: the form comes back as it was for them (kind, start look, when and name, what
// she wears, the prompt, how many), so a new try is one changed line away instead of starting over.
function refillOutfitForm(look, d) {
  if (!d.kind) return;  // a new Choom's first picture: not from this form
  promptEdited = false;
  $('#outfitKind').value = d.kind;
  renderOutfitForm();
  if (d.base) $('#outfitBase').value = d.base;
  if (d.kind === 'redo') $('#outfitTarget').value = look;
  if (d.kind === 'outfit' || d.kind === 'placeoutfit') {
    const part = look.split('@')[1] || '';  // versions made before the form was kept: from the look's name
    const when = d.when || Object.keys(WHEN).find((w) => part.startsWith(w)) || $('#outfitWhen').value;
    $('#outfitWhen').value = when;
    $('#outfitName').value = d.name ?? part.slice(when.length);
  }
  if (d.kind === 'place') {  // the place's name, its setting and the idea it came from
    $('#outfitName').value = d.name || look;
    $('#outfitScene').checked = !!d.scene;
    loadIdeas().then(() => { $('#outfitIdea').value = d.activity || ''; }).catch(() => {});
  }
  $('#outfitWearing').value = d.wearing || '';
  if (d.kind === 'placeoutfit') { $('#outfitDoes').value = d.does || state.choom.looks[d.base]?.does || ''; doesFrom = d.base; }
  if (d.count) $('#outfitCount').value = String(d.count);
  updateOutfitForm();
  if (d.prompt && d.prompt !== $('#outfitPrompt').value) { $('#outfitPrompt').value = d.prompt; promptEdited = true; }
  $('#newOutfit').open = true;
  $('#newOutfit').scrollIntoView({ block: 'start' });
  toast(d.upload || d.refs?.length ? 'Its settings are back in the form; choose the pictures from your computer again'
    : 'Its settings are back in the form: change what you like and make pictures again');
}
$('#zoom').addEventListener('click', () => $('#zoom').close());

// --- A new Choom -----------------------------------------------------------------------------------
$('#newChoomButton').addEventListener('click', () => {
  if (!$('#ncPrompt').value) $('#ncPrompt').value = state.cleanPrompt || '';
  $('#newChoom').showModal();
});
$('#ncClean').addEventListener('change', () => { $('#ncPrompt').disabled = !$('#ncClean').checked; });
$('#ncCreate').addEventListener('click', attempt(async () => {
  const name = $('#ncName').value.trim();
  const file = $('#ncPicture').files[0];
  if (!name || !file) return toast('Give her name and a picture', true);
  const picture = await new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(new Error('could not read the picture'));
    r.readAsDataURL(file);
  });
  const id = name.toLowerCase().replace(/[^a-z0-9]/g, '');
  await api('/api/new-choom', {
    id, name, color: $('#ncColor').value, style: $('#ncStyle').value, picture, who: $('#ncWho').value,
    clean: $('#ncClean').checked, prompt: $('#ncPrompt').value,
  });
  $('#newChoom').close();
  state.tab = 'looks';
  state.cid = id;
  await loadChooms();
  toast($('#ncClean').checked ? `Klein is cleaning up ${name}'s picture; pick one under Looks` : `${name} is in the Studio`);
  pollJobs();
}));

// --- Jobs -----------------------------------------------------------------------------------------
const STATE_WORDS = { waiting: 'waiting', running: 'running', done: 'done', failed: 'failed', cancelled: 'cancelled',
  paused: 'paused', cancelling: 'stopping…' };
const LIVE = ['waiting', 'running', 'paused', 'cancelling'];
const GPU = ['render', 'build', 'picture', 'still', 'song', 'stage'];
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
// A render's or build's time left (progress.left, seconds at its pace so far), in words.
function leftWords(s) {
  if (s == null) return '';
  const m = Math.round(s / 60);
  return m < 1 ? 'under a minute left' : m < 60 ? `about ${m} min left` : `about ${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''} left`;
}
// Where a queue's render stands, for the clips queued in it.
function queueWords(queue) {
  const job = state.jobs.find((j) => j.kind === 'render' && LIVE.includes(j.status) && [j.args.queue, ...(j.args.earlier || [])].includes(queue));
  if (!job) return 'queued';
  if (job.status === 'running') return 'rendering now';
  if (job.status === 'paused' || state.worklist?.paused) return 'queued, the work list is paused';
  if (job.not_before > Date.now() / 1000) return `queued, render at ${clock(job.not_before)}`;
  return 'queued, waiting for the GPU';
}
function queuedSummary(c) {
  const groups = {};
  for (const k of Object.values(c.clips)) if (k.status === 'queued') { const w = queueWords(k.queue); groups[w] = (groups[w] || 0) + 1; }
  return Object.entries(groups).map(([w, n]) => `${n} ${w}`).join(' · ');
}
// What a job just started waits behind, in words (the server says what's ahead of it).
function startWords(r, now) {
  if (r.ahead?.paused) return 'Queued; the work list is paused, so it starts when you resume';
  if (r.ahead?.jobs?.length) return `Queued; it starts after the ${r.ahead.jobs[0]}${r.ahead.jobs.length > 1 ? ` and ${r.ahead.jobs.length - 1} more` : ''} ahead of it on the GPU`;
  return now;
}
async function pollJobs() {
  try {
    const was = state.jobs.filter((j) => j.status === 'running');
    const before = was.map((j) => j.id).join() + `:${was.find((j) => j.kind === 'render')?.progress?.done ?? ''}`;
    const res = await api('/api/jobs');
    state.jobs = res.jobs;
    state.worklist = res.worklist || {};
    const running = state.jobs.filter((j) => j.status === 'running');
    const waiting = state.jobs.filter((j) => j.status === 'waiting');
    const pill = $('#jobsButton');
    const r = running.find((j) => j.kind === 'render');
    const b = running.find((j) => j.kind === 'build' && j.progress?.total);
    const sg = running.find((j) => j.kind === 'song');
    const lastFailed = state.jobs.length && state.jobs[state.jobs.length - 1].status === 'failed';
    const wl = state.worklist;
    // Paused, unless a job picked with Run next is on the GPU (then the pill shows that job).
    const held = wl.paused && !running.some((j) => GPU.includes(j.kind));
    const holding = wl.stepAside ? 'Stepping aside · ' : 'Pausing · ';
    pill.className = `jobs-pill${held ? ' paused' : running.length ? ' busy' : lastFailed ? ' failed' : ''}`;
    $('#jobsText').textContent = held ? `Paused${waiting.length ? ` · ${waiting.length} waiting` : ''}`
      : r ? `${wl.pausing ? holding : 'Rendering '}${r.progress?.done ?? 0}/${r.progress?.total || r.args.clips}`
        : b ? `${wl.pausing ? holding : 'Building '}${b.progress.done}/${b.progress.total}`
        : sg ? `${wl.pausing ? holding : ''}Song · ${sg.progress?.step || 'working'}${sg.progress?.total ? ` ${sg.progress.done}/${sg.progress.total}` : ''}`
        : running.length ? `${wl.pausing ? holding : ''}${{ build: 'Building', picture: 'Klein', still: 'Still relief', relaunch: 'Reloading the glass', review: 'Checking' }[running[0].kind] || 'Working'}…`
          : waiting.length ? `${waiting.length} waiting` : lastFailed ? 'Last job failed' : 'Idle';
    renderPaused();
    renderJobs();
    // Refresh her clips when work starts or ends, or when a render lands another clip.
    const after = running.map((j) => j.id).join() + `:${r?.progress?.done ?? ''}`;
    if (before !== after && state.cid) await refresh();
  } catch { /* the server may be restarting */ }
}
setInterval(pollJobs, 8000);

function renderJobs() {
  const wl = state.worklist || {};
  $('#pauseButton').textContent = (wl.paused || wl.pausing) && !wl.stepAside ? 'Resume' : 'Pause';
  const newest = [...state.jobs].reverse();
  const live = newest.filter((j) => LIVE.includes(j.status));  // a long render stays on top of its reviews
  $('#jobsList').replaceChildren(...[...live, ...newest.filter((j) => !live.includes(j))].slice(0, 15).map((j) => {
    const p = j.progress || {};
    const pct = p.total ? Math.round(100 * p.done / p.total) : 0;
    const what = j.kind === 'render' ? `${j.args.clips} clips (${j.args.queue})`
      : j.kind === 'relaunch' ? (j.args.chooms?.length ? `after building ${j.args.chooms.map(nameOf).join(', ')}${j.args.now ? ', now' : ''}` : 'Restart the glass')
        : j.kind === 'selfie' ? `${j.args.label} (H3 Image; a render steps aside for it)`
          : j.kind === 'song' ? `“${j.args.title}”${j.args.approve ? ' onto the glass' : j.args.outfit ? ` in ${j.args.outfit}` : ''}${j.args.auto ? ' (the night\'s song, her wish)' : ''}${j.args.outside ? ' (started by hand, watched here)' : ''}${j.args.result ? ` · ${j.args.result}` : ''}`
          : j.kind === 'stage' ? `${j.args.name || j.args.key}: ${j.args.step === 'swap' ? 'her in the new stage clothes' : j.args.step === 'hand' ? `a hand redrawn (${(j.args.views || []).join(', ')})` : `her views (${(j.args.views || []).join(', ')})`}`
          : j.args.choom || '';
    const when = j.status !== 'waiting' ? '' : j.next ? ', runs next' : j.after ? ' until the render has finished'
      : j.not_before > Date.now() / 1000 ? ` until ${clock(j.not_before)}` : '';
    // Run next: a waiting GPU job jumps the line; a render running now steps aside after the clip it's on.
    const canJump = j.status === 'waiting' && GPU.includes(j.kind) && !j.after && !j.next;
    const renderOn = state.jobs.some((k) => k.kind === 'render' && k.status === 'running' && k.id !== j.id);
    return el('div', { className: `job ${j.status}` },
      el('div', { className: 'row' }, el('span', {}, el('span', { className: 'kind' }, j.kind), ` ${what}`),
        el('span', { className: 'state' }, `${STATE_WORDS[j.status]}${when}${j.status === 'running' && p.total ? ` · ${p.done}/${p.total} ${j.kind === 'song' ? p.unit || '' : p.step || ''}` : ''}`)),
      // A build's steps (cut-outs, then reliefs) each count their own clips; its time left counts the rest too.
      j.status === 'running' && (p.stage || p.left != null || (j.kind === 'song' && p.step)) ? el('div', { className: 'state' },
        [p.stage ? `step ${p.stage.replace('/', ' of ')}${j.kind === 'song' && p.step ? `: ${p.step}` : ''}` : j.kind === 'song' ? p.step : '', leftWords(p.left)].filter(Boolean).join(' · ')) : null,
      ['render', 'build', 'song'].includes(j.kind) && j.status === 'running' && p.total ? el('div', { className: 'bar' }, el('i', { style: `width:${pct}%` })) : null,
      j.error ? el('div', { className: 'state' }, j.error) : null,
      j.log?.length && j.status !== 'done' ? el('pre', {}, j.log.slice(-8).join('\n')) : null,
      ['waiting', 'running', 'paused'].includes(j.status) ? el('div', { className: 'job-actions' },
        canJump ? el('button', {
          className: 'ghost', type: 'button',
          onclick: attempt(async () => {
            state.worklist = (await api(`/api/jobs/${j.id}/next`, {})).worklist;
            toast(state.worklist.stepAside ? 'Runs next: the render steps aside once the clip it\'s on has landed, and carries on by itself after'
              : state.worklist.paused || state.worklist.pausing ? 'Runs next, while the rest of the work list stays paused' : 'Runs next');
            pollJobs();
          }),
          tip: renderOn ? 'Run this next: the render steps aside once the clip it\'s on has landed (up to a few minutes), then carries on by itself when this is done'
            : 'Run this next, ahead of the rest of the work list',
        }, 'Run next') : null,
        el('button', {
          className: 'ghost', type: 'button', onclick: attempt(async () => { await api(`/api/jobs/${j.id}/cancel`, {}); pollJobs(); }),
          tip: j.kind === 'render' ? 'Stop Wan2GP; clips not rendered yet go back to planned' : 'Cancel this job',
        }, 'Cancel')) : null);
  }));
  if (!state.jobs.length) $('#jobsList').replaceChildren(el('p', { className: 'muted' }, 'No work yet.'));
}
$('#jobsButton').addEventListener('click', () => { $('#jobsPanel').hidden = !$('#jobsPanel').hidden; renderJobs(); });

// Restart the glass (Donny, Nov 15: it hung, and it took closing the page by hand): launch.sh closes the
// glass page and its helpers and opens them again, right away. It asks first, saying what would be cut off.
$('#restartGlass').addEventListener('click', attempt(async () => {
  const g = await api('/api/glass');
  const said = [];
  if (g.down) said.push('The glass isn’t answering at all; this starts it again.');
  else {
    if (g.silent != null && g.silent > 15) said.push(`The glass page hasn’t reported for ${g.silent < 120 ? `${g.silent} s` : `${Math.round(g.silent / 60)} min`}: it looks stuck.`);
    else if (g.mood && g.mood !== 'idle') said.push(`${g.choom || 'A Choom'} is ${g.mood === 'speaking' ? 'talking' : g.mood} on it right now: a restart cuts her off.`);
    else if (g.queued) said.push(`${g.choom || 'A Choom'} has something waiting to be said: a restart drops it.`);
    if (g.talk) said.push('A conversation at the tower is under way.');
    if (g.glassOff) said.push('It’s switched off (the Glass button) and stays off after the restart.');
  }
  if (g.reload) said.push(g.reload.args?.chooms?.length
    ? `A reload after building ${g.reload.args.chooms.map(nameOf).join(', ')} is ${g.reload.status === 'running' ? 'waiting for a quiet moment' : 'on the work list'}: it goes now instead, and tidies up after the build as usual.`
    : 'A restart is already on its way; this only hurries it.');
  if (!said.length) said.push('Nobody is talking on it now.');
  const ok = await ask({
    title: 'Restart the glass?',
    text: `${said.join(' ')} The glass goes dark for about 15 seconds while it closes the page and its listeners (ears, eyes) and opens them again on the Portrait; whoever was on it carries on.`,
    ok: 'Restart it', danger: true,
  });
  if (!ok) return;
  const r = await api('/api/glass/restart', {});
  toast(r.how === 'new' ? 'Restarting the glass; it’s back in about 15 seconds (the work list shows how it went)'
    : r.how === 'already' ? 'The glass is restarting already' : 'The reload waiting on the work list goes now');
  $('#jobsPanel').hidden = false;
  pollJobs();
  setTimeout(pollJobs, 4000);
}));
// Restart the Studio (Donny, Dec 12: a code fix only loads when the Studio program starts again, and
// neither Restart the glass nor reloading the page does that). The button is marked when its code is newer.
async function studioNow() {
  const s = await api('/api/studio');
  $('#restartStudio').classList.toggle('due', s.newer.length > 0);
  $('#restartStudio').textContent = s.newer.length ? '↻ Restart the Studio (new code waiting)' : '↻ Restart the Studio';
  return s;
}
$('#restartStudio').addEventListener('click', attempt(async () => {
  const s = await studioNow();
  const said = [`It has been running since ${new Date(s.started * 1000).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })}.`,
    s.newer.length ? `Its code has changed since then (${s.newer.join(', ')}): the restart loads it.` : 'Its code hasn’t changed since then.',
    s.running.length ? `Running now: ${s.running.join(', ')}. A render, build, picture or song carries on and is picked up again; a check starts over.` : 'Nothing is running now.'];
  const ok = await ask({ title: 'Restart the Studio?', text: `${said.join(' ')} The page stops answering for a few seconds, then reloads by itself. The glass is not touched.`, ok: 'Restart it' });
  if (!ok) return;
  await api('/api/studio/restart', {});
  toast('Restarting the Studio; the page reloads when it is back');
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 1000));
    try {
      const now = await (await fetch('/api/studio')).json();
      if (now.started > s.started) return location.reload();
    } catch (e) { /* still down */ }
  }
  toast('The Studio hasn’t come back after 40 seconds; ask Claude to look');
}));
studioNow().catch(() => {});
setInterval(() => studioNow().catch(() => {}), 60000);
$('#jobsClose').addEventListener('click', () => { $('#jobsPanel').hidden = true; });

// The work list's pause: what's on the GPU finishes its item (a render, the clip it's on), then
// nothing more starts there until it's resumed.
function renderPaused() {
  const wl = state.worklist || {};
  $('#pausedBanner').hidden = !(wl.paused || wl.pausing);
  $('#resumeButton').hidden = !!wl.stepAside;  // stepping aside ends by itself
  if (!(wl.paused || wl.pausing)) return;
  if (wl.stepAside) {
    const picked = state.jobs.find((j) => j.next && j.status === 'waiting') || state.jobs.find((j) => GPU.includes(j.kind) && j.status === 'running' && j.kind !== 'render');
    const what = picked ? ({ build: 'the build', picture: 'Klein\'s pictures', still: 'the still relief', render: 'the other render' }[picked.kind] || 'the job you picked') : 'the job you picked';
    $('#pausedText').textContent = wl.pausing
      ? `The render steps aside once the clip it's on has landed, so ${what} can run next. It carries on by itself after.`
      : `The render has stepped aside while ${what} runs. It carries on by itself when that's done.`;
    return;
  }
  const r = state.jobs.find((j) => j.kind === 'render' && j.status === 'running');
  const other = state.jobs.find((j) => GPU.includes(j.kind) && j.status === 'running');
  const held = state.jobs.filter((j) => GPU.includes(j.kind) && ['waiting', 'paused'].includes(j.status)).length;
  $('#pausedText').textContent = wl.pausing
    ? (r ? `Pausing: the render stops once the clip it's on has landed (clip ${(r.progress?.done ?? 0) + 1} of ${r.progress?.total || r.args.clips}).`
      : `Pausing: the ${other?.kind || 'job'} running now finishes first.`)
    : `The work list is paused${held ? `: ${held} job${held === 1 ? '' : 's'} waiting` : ''}. Nothing starts on the GPU until you resume.`;
}
async function resumeWork() {
  state.worklist = (await api('/api/jobs/resume', {})).worklist;
  toast('Resumed: the work list carries on');
  pollJobs();
}
$('#resumeButton').addEventListener('click', attempt(resumeWork));
$('#pauseButton').addEventListener('click', attempt(async () => {
  if ((state.worklist?.paused || state.worklist?.pausing) && !state.worklist?.stepAside) return resumeWork();
  await pollJobs();  // what's running right now, not as of the last poll
  const r = state.jobs.find((j) => j.kind === 'render' && j.status === 'running');
  const other = state.jobs.find((j) => GPU.includes(j.kind) && j.status === 'running');
  const mins = Math.round(state.minutesPerClip || 6);
  $('#pauseWhat').textContent = r
    ? `The render finishes the clip it's on (clip ${(r.progress?.done ?? 0) + 1} of ${r.progress?.total || r.args.clips}, up to about ${mins} minutes), then stops. Its other clips stay queued and render when you resume.`
    : other ? `The ${{ build: 'build', picture: 'Klein pictures', still: 'still relief' }[other.kind] || other.kind} running now finishes first (it can't stop halfway without starting over), then the work list holds.`
      : 'Nothing is running on the GPU now, so it pauses straight away.';
  $('#pauseDialog').showModal();
}));
$('#pauseCancel').addEventListener('click', () => $('#pauseDialog').close());
$('#pauseConfirm').addEventListener('click', attempt(async () => {
  $('#pauseDialog').close();
  state.worklist = (await api('/api/jobs/pause', {})).worklist;
  toast(state.worklist.paused ? 'Paused: nothing starts on the GPU until you resume' : 'Pausing: it stops when the item it is on is finished');
  pollJobs();
}));

// Clean-up: what nothing uses any more, and disk use.
const CLEAN_WORDS = { dropped: 'Videos of dropped clips', takes: 'Old takes (re-rolls replaced them)', drafts: 'Klein versions no look is waiting on',
  queues: 'Finished render queues', caches: 'Cut-out and depth caches of clips she no longer has',
  depth: 'Depth maps of clips already on the glass' };
const gb = (b) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.max(0, Math.round(b / 1e6))} MB`);
const cleanDay = (t) => new Date(t * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' });
const cleanSpan = (v) => (v.oldest ? (cleanDay(v.oldest) === cleanDay(v.newest) ? cleanDay(v.oldest) : `${cleanDay(v.oldest)} to ${cleanDay(v.newest)}`) : '');
const cleanBy = (by, fmt) => Object.entries(by || {}).filter(([, n]) => n).map(([cid, n]) => `${cid[0].toUpperCase() + cid.slice(1)} ${fmt(n)}`).join(', ');
// What each one is, and what deleting it costs (Donny, Nov 9: "give more detail").
const CLEAN_WHY = {
  dropped: () => 'Clips you dropped in Review. Once deleted, a dropped clip can\'t be watched or brought back.',
  takes: () => 'Takes a re-roll replaced, older than the days below. Once deleted, they\'re gone from Earlier takes.',
  drafts: (v) => `${v.count - (v.folders || 0)} pictures Klein made that weren't picked (${cleanBy(v.by, String)}), and ${v.folders || 0} small folders of Klein's settings and logs, ${cleanSpan(v)}. The picture picked for a look is a copy of its own and stays. Once deleted, you can't go back and pick another version from an old batch.`,
  queues: (v) => `What each render handed Wan2GP, ${cleanSpan(v)}: its list of clips and a copy of every start and end picture. Nothing reads them after the render: every clip keeps its prompt, seed and pictures in her project, and a re-roll makes a new queue. Each render's log and clip list stay.`,
  caches: () => 'Left by clips that are dropped or no longer in her project. They\'re made again only if such a clip comes back.',
  depth: (v) => `Depth Anything's depth for every frame of each clip built onto the glass, about 300 MB a clip (${cleanBy(v.by, gb)}). The glass never reads them: it plays the built videos. A build that has to make a clip again makes its depth again, about 20 s a clip. Each Choom's main clip keeps hers, and builds now drop these by themselves.`,
};
async function surveyCleanup() {
  $('#cleanupGo').disabled = true;
  $('#cleanupGo').textContent = 'Delete the ticked';
  delete $('#cleanupGo').dataset.armed;
  const r = await api(`/api/housekeeping?takes_days=${Number($('#cleanupDays').value) || 30}`);
  $('#cleanupDisk').textContent = `Workspace ${gb(r.disk.workspace)} · portraits ${gb(r.disk.portraits)} · ${gb(r.disk.free)} free of ${gb(r.disk.total)}`;
  $('#cleanupList').replaceChildren(...Object.keys(CLEAN_WORDS).map((k) => el('label', { className: 'check' },
    el('input', { type: 'checkbox', value: k, disabled: !r[k].count, onchange: () => {
      const ticked = $$('#cleanupList input:checked');
      $('#cleanupGo').disabled = !ticked.length;
    } }),
    el('span', {}, ` ${CLEAN_WORDS[k]}: ${r[k].count ? `${r[k].count} · ${gb(r[k].bytes)}` : 'nothing'}`,
       r[k].count ? el('small', { className: 'why' }, CLEAN_WHY[k](r[k])) : null))));
  state.cleanup = r;
}
$('#cleanupButton').addEventListener('click', attempt(async () => { $('#cleanupDialog').showModal(); await surveyCleanup(); }));
$('#cleanupDays').addEventListener('change', attempt(surveyCleanup));
$('#cleanupClose').addEventListener('click', () => $('#cleanupDialog').close());
$('#cleanupGo').addEventListener('click', attempt(async () => {
  const cats = $$('#cleanupList input:checked').map((i) => i.value);
  const go = $('#cleanupGo');
  if (!go.dataset.armed) {  // a second click deletes: the dialog itself is the confirmation
    const n = cats.reduce((a, k) => a + state.cleanup[k].count, 0), b = cats.reduce((a, k) => a + state.cleanup[k].bytes, 0);
    go.dataset.armed = '1';
    go.textContent = `Really delete ${n} files (${gb(b)})?`;
    return;
  }
  const r = await api('/api/housekeeping', { categories: cats, takesDays: Number($('#cleanupDays').value) || 30 });
  toast(`Freed ${gb(Object.values(r.freed).reduce((a, b) => a + b, 0))}`);
  await surveyCleanup();
}));

// --- Tooltips -------------------------------------------------------------------------------------
let tipTimer = null;
let tipFor = null;
function showTip(target) {
  const tip = $('#tip');
  tip.textContent = target.dataset.tip;
  tip.hidden = false;
  const r = target.getBoundingClientRect();
  const t = tip.getBoundingClientRect();
  let x = Math.min(Math.max(8, r.left + r.width / 2 - t.width / 2), window.innerWidth - t.width - 8);
  let y = r.bottom + 8;
  if (y + t.height > window.innerHeight - 8) y = r.top - t.height - 8;
  tip.style.left = `${x}px`;
  tip.style.top = `${Math.max(8, y)}px`;
}
function hideTip() { clearTimeout(tipTimer); tipFor = null; $('#tip').hidden = true; }
document.addEventListener('mouseover', (e) => {
  const target = e.target.closest?.('[data-tip]');
  if (target === tipFor) return;
  hideTip();
  if (!target) return;
  tipFor = target;
  tipTimer = setTimeout(() => showTip(target), 450);
});
document.addEventListener('focusin', (e) => {
  const target = e.target.closest?.('[data-tip]');
  if (target && target.matches(':focus-visible')) { tipFor = target; showTip(target); }
});
['mousedown', 'scroll', 'keydown', 'focusout', 'dragstart'].forEach((ev) => document.addEventListener(ev, hideTip, true));

// A changed address (a link, back and forward) opens that view.
window.addEventListener('hashchange', () => {
  const was = { cid: state.cid, tab: state.tab, f: state.reviewFilter };
  fromHash();
  if (was.cid !== state.cid) openChoom(state.cid).catch((e) => toast(e.message, true));
  else if (was.tab !== state.tab || was.f !== state.reviewFilter) render();
});

loadChooms().catch((e) => { $('#intro').textContent = `Couldn’t reach the Studio: ${e.message}`; });
pollJobs();

// ---- Long moves (Dec 2026, studio/longmove.py) ------------------------------------------------------------
// A move of up to a few minutes made of pieces, each a clip from a picture to a picture: her look, a pose of the
// move (a picture of her sitting, made for it), or the last frame of a piece that ended free. Donny's idea
// (Dec 29): "you pick 2 to 10 chained moves. each move gets a prompt and a view of what rendered then you can
// pick it re roll it or discard it"; a dissolve or a fade between pieces "on the ones I cant get to blend seamless".
const LONG_STATUS = { unplanned: 'not planned', planned: 'planned', queued: 'rendering', rendered: 'to review', kept: 'kept', dropped: 'dropped' };
state.longOutfit ||= {};
state.longOpen ??= null;  // the long move whose card is open (one at a time is enough)
function renderLongMoves() {
  const c = state.choom, moves = c.longMoves || {};
  $('#longCount').textContent = Object.keys(moves).length ? `(${Object.keys(moves).length})` : '';
  const fulls = Object.keys(c.looks).filter((l) => l.split('@')[0] === 'full' && c.looks[l].picture);
  const spots = Object.entries(c.longSpots || {});  // her spots at whole-glass places: {porch: "porch"}
  const was = $('#longLook').value;  // kept across a refresh: a draft or a save elsewhere re-shows the page
  $('#longLook').replaceChildren(
    el('optgroup', { label: 'her full body' }, ...fulls.map((l) => el('option', { value: l }, l === 'full' ? 'full body, her usual clothes' : `full body, ${l.split('@')[1]}`))),
    ...(spots.length ? [el('optgroup', { label: 'at a place (made under each sky)' }, ...spots.map(([l, w]) => el('option', { value: l }, `${l}, at her ${w}`)))] : []));
  if (was && [...$('#longLook').options].some((o) => o.value === was)) $('#longLook').value = was;
  $('#longListHead').hidden = !Object.keys(moves).length;
  $('#longList').replaceChildren(...Object.entries(moves).map(([key, m]) => longCard(key, m, fulls)));
}
function longCard(key, m, fulls) {
  const cid = state.cid;
  // A long move at a place is made under each sky its spot has (porch@skyday), as one on her full body is in each outfit.
  const place = Boolean(m.world);
  const lookNames = place ? Object.keys(state.choom.looks).filter((l) => l.split('@')[0] === m.look && state.choom.looks[l].picture) : fulls;
  const outfits = [...new Set(['', ...Object.keys(m.outfits || {}), ...lookNames.filter((l) => l.includes('@')).map((l) => l.split('@')[1])])];
  const SKY_WORDS = { '': 'dusk (its own picture)', skyday: 'a clear day', skygrey: 'a grey day', skysnow: 'snow', skynight: 'night' };
  const outfitWord = (o) => (place ? SKY_WORDS[o] || o : o || 'her usual clothes');
  const outfit = state.longOutfit[`${cid}/${key}`] ?? '';
  const pieces = (m.outfits || {})[outfit] || m.plan.map((p, i) => ({ ...p, n: i + 1, status: 'unplanned' }));
  const poses = Object.keys(m.poses || {});
  const send = (body, said) => attempt(async () => {
    const r = await api(`/api/choom/${cid}/long`, { key, outfit: outfit || undefined, ...body });
    state.choom = r.choom;
    if (said) toast(said);
    render();
  });
  // Its poses: a word, what it is, and a picture (sent from his computer) for these clothes.
  const poseRows = poses.map((pose) => {
    const pic = m.poses[pose].pictures?.[outfit || ''];
    const file = el('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp', onchange: attempt(async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const upload = await new Promise((ok) => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(f); });
      await send({ op: 'pose', pose, upload }, `picture for ${pose} saved`)();
    }) });
    return el('div', { className: 'long-pose' },
      pic ? el('img', { src: pictureUrl(pic), title: pic }) : el('div', { className: 'long-nopic' }, 'no picture yet'),
      el('div', { className: 'long-pose-text' }, el('b', {}, pose), el('span', { className: 'muted' }, m.poses[pose].about || ''),
        el('label', { className: 'long-file', tip: place ? 'Her in this pose at the spot, under this sky: the same view as the spot\'s picture' : 'Her in this pose, the same size and framing as her full-body look, on black' }, pic ? 'New picture: ' : 'Send a picture: ', file)));
  });
  // Its pieces: from, to, seconds, join, how she starts (after a free end or in a pose), what she does.
  const ends = ['look', ...poses];
  const rows = m.plan.map((p, i) => {
    const sel = (opts, v, name) => el('select', { name }, ...opts.map(([val, label]) => el('option', { value: val, selected: String(v ?? '') === val }, label)));
    const from = sel([['look', 'her look'], ...(i ? [['last', 'last frame before']] : []), ...poses.map((x) => [x, x])], p.from, 'from');
    const to = sel([['', 'free (wherever it ends)'], ...ends.map((x) => [x, x === 'look' ? 'her look' : x])], p.to, 'to');
    const secs = sel([5, 7, 10, 12, 15].map((s) => [String(s), `${s} s`]), p.seconds, 'seconds');
    const join = sel([['cut', 'cut'], ['dissolve', 'dissolve'], ['fade', 'fade through black']], p.join, 'join');
    const starts = el('input', { name: 'startsAs', value: p.startsAs || '', placeholder: 'sitting cross-legged on the floor facing the viewer, her hands resting on her knees' });
    const text = el('textarea', { name: 'text', rows: 3, value: p.text });
    // How she starts matters only after a free end (or to say more than a pose's own words): hidden from her look.
    const startsField = el('label', { className: 'field', hidden: p.from === 'look' }, 'How she is at the start', starts);
    from.addEventListener('change', () => { startsField.hidden = from.value === 'look'; });
    const st = pieces[i] || {};
    const name = st.name;
    const actions = [];
    if (['unplanned', 'planned', 'dropped'].includes(st.status)) actions.push(el('button', { type: 'button', onclick: send({ op: 'piece', n: i + 1 }, `piece ${i + 1} planned`) }, st.status === 'planned' ? 'Plan again' : 'Plan'));
    if (st.status === 'planned') actions.push(el('button', { type: 'button', onclick: attempt(async () => {
      await api('/api/render', { picks: [[cid, name]] }); toast(`piece ${i + 1} rendering`); await openChoom(cid, true);
    }) }, 'Render'));
    if (st.status === 'rendered' || st.status === 'kept') {
      actions.push(el('video', { src: clipUrl(name), controls: true, muted: true }));
      if (st.status === 'rendered') actions.push(el('button', { type: 'button', onclick: attempt(async () => {
        const r = await api(`/api/choom/${cid}/status`, { names: [name], status: 'kept' }); state.choom = r.choom; if (r.said) toast(r.said.join('; ')); render();
      }) }, 'Keep'));
      actions.push(el('button', { type: 'button', onclick: attempt(async () => {
        state.choom = (await api(`/api/choom/${cid}/reroll`, { names: [name] })).choom; toast(`piece ${i + 1} planned again with a new seed`); render();
      }) }, 'Re-roll'));
    }
    const tagClass = st.stale ? 'tag flag' : st.status === 'kept' ? 'tag status-kept' : 'tag';
    const video = actions.find((a) => a.tagName === 'VIDEO');
    return el('div', { className: 'long-piece' },
      el('div', { className: 'long-row' }, el('b', {}, `Piece ${i + 1}`),
        el('label', {}, 'from', from), el('label', {}, 'to', to), el('label', {}, 'length', secs),
        i < m.plan.length - 1 ? el('label', {}, 'then', join) : null,
        el('span', { className: tagClass }, (LONG_STATUS[st.status] || st.status || '') + (st.stale ? ', stale: re-roll it' : ''))),
      startsField, el('label', { className: 'field' }, 'What she does', text),
      actions.length ? el('div', { className: 'long-take' }, video || null, el('div', { className: 'long-row' }, ...actions.filter((a) => a !== video))) : null);
  });
  const box = el('div', { className: 'long-pieces' }, ...rows);
  const readPieces = () => $$('.long-piece', box).map((d) => {
    const v = (n) => d.querySelector(`[name="${n}"]`).value;
    return { from: v('from'), to: v('to') || null, seconds: Number(v('seconds')), join: d.querySelector('[name="join"]')?.value || 'cut', startsAs: v('startsAs'), text: v('text') };
  });
  const posesNow = () => Object.fromEntries(poses.map((x) => [x, m.poses[x].about || '']));
  const addPiece = () => {
    const p = readPieces();
    const last = p[p.length - 1];
    if (p.length >= 10) return toast('a long move has 10 pieces at most', true);
    if (last) last.to = last.to === 'look' ? null : last.to;
    p.push({ from: last ? (last.to || 'last') : 'look', to: 'look', seconds: 10, join: 'cut', text: 'She ...' });
    send({ op: 'plan', pieces: p, poses: posesNow() })();
  };
  const addPose = () => {
    const pose = prompt('A short word for the pose (sit, lie, kneel):', ''); if (!pose) return;
    const about = prompt('How she is in it, as the prompt says it:', 'sitting cross-legged on the floor facing the viewer, her hands resting on her knees, small in the lower half of the frame');
    send({ op: 'plan', pieces: readPieces().length ? readPieces() : [{ from: 'look', to: 'look', seconds: 10, text: 'She ...' }], poses: { ...posesNow(), [pose.toLowerCase()]: about || '' } }, `pose ${pose} added`)();
  };
  // A first draft of the pieces from a description (the Mac's LM Studio): edit them, then Save the pieces.
  function draftRow() {
    const text = el('textarea', { rows: 2, value: m.about || m.name, placeholder: 'What happens, start to finish: she sits down on the floor, stays a while looking around, then gets back up' });
    const mode = el('select', {}, el('option', { value: 'free' }, 'each piece from the last frame of the one before'),
      el('option', { value: 'poses' }, 'through pose pictures (sitting, lying ...)'));
    const go = el('button', { type: 'button', tip: 'A first draft of its poses and pieces, replacing the ones above: edit them before planning' }, 'Draft the pieces');
    go.onclick = attempt(async () => {
      if (pieces.some((p) => !['unplanned'].includes(p.status)) && !confirm(`This replaces the pieces of "${m.name}" with a new draft. Its clips and its joined move stay, but its plan changes. Replace them?`)) return;
      go.disabled = true; go.textContent = 'Drafting...';
      try {
        const { draft } = await api('/api/longdraft', { description: text.value, mode: mode.value, choom: cid, key, outfit: outfit || undefined });
        await send({ op: 'plan', pieces: draft.pieces, poses: { ...posesNow(), ...draft.poses } }, `${draft.pieces.length} pieces drafted: read them over, then Plan piece 1`)();
      } finally { go.disabled = false; go.textContent = 'Draft the pieces'; }
    });
    go.className = 'primary';
    const row = el('div', { className: 'long-draft' }, el('label', { className: 'field' }, `What happens in "${m.name}", start to finish`, text),
      el('div', { className: 'long-draft-go' }, mode, go));
    if (!pieces.some((p) => p.status !== 'unplanned')) return row;
    // Started already: drafting again replaces its pieces, so it's tucked behind a button.
    row.hidden = true;
    go.textContent = 'Draft again';
    const show = el('button', { type: 'button', onclick: () => { row.hidden = false; show.hidden = true; } }, 'Draft its pieces again...');
    return el('div', {}, show, row);
  }
  const sisters = state.chooms.map((x) => x.id || x).filter((x) => x !== cid);
  const copyTo = el('select', {}, ...sisters.map((x) => el('option', { value: x }, x)));
  // What she asks for and the line about it, changed in place (the short name stays: it's in the clips' names).
  function nameRow() {
    const nameIn = el('input', { value: m.name, maxLength: 70 });
    const aboutIn = el('input', { value: m.about || '', placeholder: 'what it is, in a line (her closet shows it)' });
    return el('div', { className: 'long-edit' },
      el('label', { className: 'field' }, 'What she asks for', nameIn),
      el('label', { className: 'field' }, 'What it is, in a line', aboutIn),
      el('button', { type: 'button', onclick: () => send({ op: 'rename', name: nameIn.value, about: aboutIn.value }, 'name saved')() }, 'Save the name'));
  }
  const removeButton = el('button', { type: 'button', className: 'long-remove', tip: 'Its planned pieces go with it; rendered clips stay in Review', onclick: attempt(async () => {
    if (!confirm(`Remove the long move "${m.name}"? Its planned pieces go with it; any rendered clips stay in Review.`)) return;
    const r = await api(`/api/choom/${cid}/long`, { key, op: 'remove' });
    state.choom = r.choom;
    if (state.longOpen === openKey) state.longOpen = null;
    toast((r.said || ['removed']).join('; '));
    render();
  }) }, 'Remove this long move');
  const copyRow = el('div', { className: 'long-row long-copy' }, 'Copy it to', copyTo, el('button', { type: 'button', tip: 'Her plan, poses and pieces; her own pictures are made from her look', onclick: attempt(async () => {
    await api('/api/longcopy', { from: cid, key, to: copyTo.value }); toast(`${m.name}: copied to ${copyTo.value}; plan its pieces in her Long moves`);
  }) }, 'Copy'));
  const kept = pieces.length && pieces.every((p) => p.status === 'kept' && !p.stale);
  const joined = (m.joined || {})[outfit];
  const joinedName = joined?.clip;
  const keptN = pieces.filter((p) => p.status === 'kept' && !p.stale).length;
  const onGlass = Object.values(m.joined || {}).some((j) => state.choom.sequence.includes(j.clip));
  const where = place ? `at her ${m.world}, ${m.look}` : 'her full body';
  const how = Object.keys(m.joined || {}).length ? `joined${onGlass ? ', on the glass' : ''}` : m.plan.length ? `${keptN} of ${m.plan.length} pieces kept` : 'no pieces yet';
  const openKey = `${cid}/${key}`;
  return el('details', { className: 'long-move', open: state.longOpen === openKey,
                         ontoggle: (e) => { if (e.target.open) state.longOpen = openKey; else if (state.longOpen === openKey) state.longOpen = null; } },
    el('summary', { className: 'long-head' }, el('h4', {}, m.name), el('span', { className: 'muted' }, `${key} · ${where} · ${how}`)),
    nameRow(),
    el('div', { className: 'long-row' }, el('label', {}, place ? 'Under' : 'In', el('select', { onchange: (e) => { state.longOutfit[`${cid}/${key}`] = e.target.value; render(); } },
      ...outfits.map((o) => el('option', { value: o, selected: o === outfit }, outfitWord(o))))),
      el('span', { className: 'muted' }, place ? `at her ${m.world}: each sky has its own pieces and pose pictures; on the glass it plays under the sky it's made for` : 'each set of clothes has its own pieces and pose pictures')),
    el('h5', {}, 'Poses'), ...poseRows,
    el('div', { className: 'long-row' }, el('button', { type: 'button', onclick: addPose }, 'Add a pose'),
      poses.length ? null : el('span', { className: 'muted' }, 'none: its pieces chain from last frames')),
    el('h5', {}, 'Pieces'), draftRow(), box,
    el('div', { className: 'long-row' },
      el('button', { type: 'button', className: 'primary', onclick: () => send({ op: 'plan', pieces: readPieces(), poses: posesNow() }, 'pieces saved')() }, 'Save the pieces'),
      el('button', { type: 'button', onclick: addPiece }, 'Add a piece'),
      el('button', { type: 'button', className: 'primary', disabled: !kept, tip: kept ? 'One clip from every piece, kept: then put it on the glass and build her' : 'every piece kept first', onclick: send({ op: 'join' }, 'joined') }, 'Join')),
    joinedName ? el('div', { className: 'long-take long-joined' }, el('video', { src: clipUrl(joinedName), controls: true, muted: true }),
      el('div', { className: 'long-row' }, el('b', {}, 'Joined'), el('span', { className: 'muted' }, `${Math.round((joined.frames || 0) / 24)} s`),
        el('label', {}, el('input', { type: 'checkbox', checked: state.choom.sequence.includes(joinedName), onchange: attempt(async (e) => {
          state.choom = (await api(`/api/choom/${cid}/place`, { names: [joinedName], on: e.target.checked })).choom;
          toast(e.target.checked ? 'on the glass after her next build' : 'off the glass after her next build'); render();
        }) }), 'on the glass'))) : null,
    el('div', { className: 'long-row long-foot' }, copyRow, removeButton));
}
$('#longCreate').addEventListener('click', attempt(async () => {
  const key = $('#longKey').value.trim().toLowerCase().replace(/[^a-z0-9]/g, '');
  const name = $('#longName').value.trim();
  if (!key || !name) return toast('A short name and what she asks for, please', true);
  const cid = state.cid, what = $('#longWhat').value.trim(), go = $('#longCreate');
  state.choom = (await api(`/api/choom/${cid}/long`, { op: 'create', key, name, about: $('#longAbout').value.trim(), look: $('#longLook').value })).choom;
  state.longOpen = `${cid}/${key}`;
  let said = `${name}: made. Add its pieces below`;
  if (what) {  // its first pieces, drafted from what happens (the Mac's LM Studio)
    go.disabled = true; go.textContent = 'Drafting its pieces...';
    try {
      const { draft } = await api('/api/longdraft', { description: what, mode: $('#longMode').value, choom: cid, key });
      state.choom = (await api(`/api/choom/${cid}/long`, { op: 'plan', key, pieces: draft.pieces, poses: draft.poses })).choom;
      said = `${name}: ${draft.pieces.length} pieces drafted. Read them over, then Plan piece 1`;
    } catch (e) {
      said = `${name}: made, but the draft didn't work (${e.message}). Draft it in its card`;
    } finally { go.disabled = false; go.textContent = 'Make the long move'; }
  }
  for (const id of ['#longKey', '#longName', '#longAbout', '#longWhat']) $(id).value = '';
  toast(said);
  render();
}));
