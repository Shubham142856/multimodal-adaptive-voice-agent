/* The studio: assistants and their voices, calls while they happen, and calls that are over.

   The look, the light forms and the screens come from "Blue Moon Voice". What was sample data there is the
   real engine here: a change to an assistant changes its next call, and everything that moves is moved by sound
   that is being spoken. stage.js and people.js draw the forms and are used as they were. */

import { Call, timing } from '../call.js';
import { Recording, Tone } from '../audio.js';
import { levels, socket } from '../line.js';
import { Mine, Watch, deed } from './feed.js';
import { Picture } from './picture.js';

const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)], root = document.documentElement, view = $('#view'), still = matchMedia('(prefers-reduced-motion:reduce)').matches;
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`), mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`, money = v => '$' + Number(v).toFixed(2);
const day = v => new Date(v + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'long' }), listed = l => l.length > 1 ? l.slice(0, -1).join(', ') + ' and ' + l.at(-1) : l[0] || '';
const I = { play: '<path d="M8 5.500v13l10.500-6.500z" fill="currentColor"/>', stop: '<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor"/>', pause: '<path d="M9 6v12M15 6v12" stroke-width="3"/>', plus: '<path d="M12 5v14M5 12h14"/>', back: '<path d="M15 5l-7 7 7 7"/>', send: '<path d="M12 19V5M6 11l6-6 6 6"/>', mic: '<rect x="9" y="3.500" width="6" height="11" rx="3"/><path d="M5.500 11.500a6.500 6.500 0 0013 0M12 18v3"/>', off: '<path d="M9 9v2.500a3 3 0 005 2.200M15 10V6.500a3 3 0 00-5.700-1.300M5.500 11.500a6.500 6.500 0 0010.500 5M18.500 11.500a6.500 6.500 0 01-.500 2.500M12 18v3M4 4l16 16"/>', ear: '<path d="M4 14v-2a8 8 0 0116 0v2"/><rect x="3" y="13.500" width="4.500" height="6.500" rx="2"/><rect x="16.500" y="13.500" width="4.500" height="6.500" rx="2"/>', phone: '<path d="M6.500 4h3l1.500 4-2 1.500a11 11 0 005.500 5.500l1.500-2 4 1.500v3a2 2 0 01-2.200 2A16 16 0 014.500 6.200 2 2 0 016.500 4z"/>', check: '<path d="M5 12.500l4.500 4.500L19 7.500"/>', search: '<circle cx="11" cy="11" r="6"/><path d="M15.500 15.500L20 20"/>', shield: '<path d="M12 3.500l7 2.500v5.500c0 4.500-3 7.500-7 9-4-1.500-7-4.500-7-9V6z"/><path d="M9.500 9.500l5 5M14.500 9.500l-5 5"/>', clock: '<circle cx="12" cy="12" r="8"/><path d="M12 7.500V12l3 2"/>', person: '<circle cx="12" cy="8.500" r="3.800"/><path d="M4.500 20a7.500 7.500 0 0115 0"/>', sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.600 5.600L7 7M17 17l1.400 1.400M5.600 18.400L7 17M17 7l1.400-1.400"/>', moon: '<path d="M19.500 14.500A8 8 0 019.500 4.500a8 8 0 1010 10z"/>' };
const ico = n => `<svg viewBox="0 0 24 24" aria-hidden="true">${I[n]}</svg>`, did = d => `<div class="did">${ico(d[0])}<span>${esc(d[1])}</span></div>`;

/* ── colours: one pair for the dark room, one for the light ── */
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255), isDark = () => root.dataset.theme !== 'light', tone = c => rgb(c[isDark() ? 0 : 1]);
const COL = { blue: ['#5c9dff', '#2358cf'], sea: ['#35d9a4', '#0a7f63'], rose: ['#ff8fae', '#c23062'], ice: ['#c7d8ff', '#48608f'], gold: ['#ffd06b', '#a36a00'], sky: ['#55d3ff', '#0b7ba8'] }, CALLER = ['#ffa95c', '#c05a00'];
const WEAVE = { abby: 0, joan: 1, edith: 2, otto: 3, reva: 2, hugh: 3, nell: 0, ila: 0, arun: 1 };

/* ── what the server knows ── */
let W = { assistants: [], voices: [], orders: [], hears: [], thinks: [], speaks: [], customer: '' }, desk = { calls: [], waiting: [], decided: [] }, calls = [], keeps = 12, online = false;
const api = async (path, way = 'GET', body) => {
  let r; try { r = await fetch(new URL('../api/' + path, import.meta.url), { method: way, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body && JSON.stringify(body) }); } catch { throw Error('The server does not answer. Is it still running?'); }
  if (!r.ok) throw Error((await r.json().catch(() => ({}))).detail || 'That did not work. Try again.'); return r;
};
const men = () => W.assistants, man = id => id === 'draft' ? draft : men().find(m => m.id === id), voice = id => W.voices.find(v => v.id === id) || W.voices[0], PLAIN = () => ({ pitch: 0, pace: 1, warm: 0, breath: 0 });
async function save(m, change) { const now = await (await api('assistants/' + m.id, 'PUT', { ...m, ...change })).json(); Object.assign(m, now); return m; }
async function loadCalls() { try { ({ calls, keeps } = await (await api('calls')).json()); } catch { return; } if (route === 'calls') go(true); if (route === 'assistants') paintHead(); if (route === 'live' && feed?.over) paintLive(true); }

function staff() {
  const ws = socket('ws/staff');
  ws.onopen = () => { if (!online && W.assistants.length) loadCalls(); online = true; };
  ws.onmessage = m => { const then = desk.calls.length; desk = JSON.parse(m.data); paintOdd(); if (then > desk.calls.length) loadCalls(); pickUp(); paintHead(); paintLive(); };
  ws.onclose = () => { online = false; setTimeout(staff, 1500); }; decide = (id, yes) => ws.send(JSON.stringify({ type: 'approval.decide', action_id: id, approve: yes }));
}
let decide = () => { };

/* ── the call on the screen ── */
let feed = null;
const hooks = {
  event(f, e) { if (f !== feed) return; if (e.type === 'agent.done' && f.ask) { f.send('caller.typed', { text: f.ask }); f.ask = ''; } paintLive(['session.started', 'watch.start', 'deaf', 'person.joined', 'person.left'].includes(e.type)); if (e.type === 'session.started' || e.type === 'watch.start') paintHead(); },
  ended(f) { if (f !== feed) return; f.seconds = f.clock() / 1000; paintLive(true); paintHead(); },
};
const onCall = () => feed && !feed.over && feed.assistant ? feed : null;
function pickUp() { if (feed && !feed.over) return; const next = desk.calls.find(c => c.id !== feed?.id); if (next) follow(next.id); }
function follow(id) { if (feed?.id === id && !feed.over) return; feed?.close?.(); feed = new Watch(id, hooks); paintLive(true); }
async function ring(m, mic, ask) { hush(); feed?.close?.(); feed = new Mine(hooks); feed.ask = ask; feed.name = W.customer; location.hash = 'live'; paintLive(true); await feed.open(mic && !W.typing_only, { assistant: m.id }); }

/* ── a voice outside a call: "Hear" ── */
const solo = { id: null, tmp: new Float32Array(14), had: new Map() };
function hush() { solo.turn = (solo.turn || 0) + 1; try { solo.src?.stop(); } catch { } solo.src = solo.id = null; solo.wait = false; paintPlay(); }
async function hear(m) {
  hush(); const my = solo.turn, key = JSON.stringify([m.base, m.greet, m.here, m.c.pitch, m.c.pace]); const ac = solo.ac ??= new AudioContext(); ac.resume(); solo.id = m.id; solo.wait = true; paintPlay();
  let pcm = solo.had.get(key); if (!pcm) try { pcm = new Int16Array(await (await api('hear', 'POST', m === draft ? { ...m, name: m.name.trim() || voice(m.base).name, business: m.business.trim() || 'your business' } : m)).arrayBuffer()); solo.had.set(key, pcm); } catch (e) { if (solo.turn === my) { hush(); toast(e.message); } return; }
  if (solo.turn !== my) return; const t = solo.tone = new Tone(ac, ac.destination), b = ac.createBuffer(1, pcm.length, 24000), ch = b.getChannelData(0), s = ac.createBufferSource(); t.set(m.c); for (let i = 0; i < ch.length; i++) ch[i] = pcm[i] / 32768; t.breathe(ch);
  s.buffer = b; s.connect(t.input); s.start(solo.t0 = ac.currentTime + .03); s.onended = () => { if (solo.turn === my) hush(); }; solo.src = s; solo.pic = Picture.of(pcm, 24000); solo.wait = false; paintPlay();
}
function paintPlay() { $$('[data-hear]').forEach(b => { const on = solo.id === b.dataset.hear, say = on ? solo.wait ? 'One moment' : 'Stop' : b.dataset.say; if (b.dataset.now === say) return; b.dataset.now = say; b.innerHTML = ico(on ? 'stop' : 'play') + esc(say); }); }

/* ── the forms on the stage ── */
const cores = {}, person = { form: 0, loud: 0 }, wire = { a: new Float32Array(32), b: new Float32Array(32), g: new Float32Array(4), acc: 0, ring: -2, since: 0 }; let T = 0, draft = null;
function look(m) { const v = voice(m.base).v, c = m.c, up = Math.log2(v.f0 * 2 ** (c.pitch / 12) / 150); return { kind: WEAVE[m.base] || 0, lobes: Math.round(clamp(2 + (v.rate - 4.8) * 3.2, 2, 6)), depth: .045 + v.life * .017, fuzz: clamp((12.5 - v.hnr) / 14, 0, .4) + c.breath * .95, pitch: up, warm: c.warm, twist: v.open * 1.4 + 1, size: 1 - .17 * up + c.warm * .05, spin: .16 * c.pace ** 3 }; }
function stepCores(dt, list) {
  const seen = new Set(), k = 1 - Math.exp(-dt * 16), slow = 1 - Math.exp(-dt * 7), live = onCall();
  for (const el of $$('[data-core]')) {
    const id = el.dataset.core, m = man(id); if (!m) continue; const b = el.getBoundingClientRect(), R = Math.min(b.width, b.height) * (+el.dataset.k || .35), x = b.left + b.width / 2, y = b.top + b.height / 2;
    const o = cores[id] ??= { form: 0, delay: still ? 0 : (+el.dataset.i || 0) * .09, turn: seen.size * 1.3, bands: new Float32Array(14), loud: 0, dx: 0, dy: 0, dr: 0, vx: 0, vy: 0, vr: 0, touch: 0, kick: 0 }; seen.add(id);
    if (o.el !== el) { if (o.el && o.x != null && o.form > .4 && !still) { o.dx = o.x - x; o.dy = o.y - y; o.dr = Math.log(Math.max(8, o.R) / R); } o.el = el; }
    for (const [p, v] of [['dx', 'vx'], ['dy', 'vy'], ['dr', 'vr']]) for (let s = 0; s < 2; s++) { o[v] += (-90 * o[p] - 18 * o[v]) * dt / 2; o[p] += o[v] * dt / 2; }
    o.x = x + o.dx; o.y = y + o.dy; o.R = R * Math.exp(o.dr); const L = look(m); o.L ||= { ...L }; if (o.L.kind !== L.kind) { o.form = Math.min(o.form, .42); o.L.kind = L.kind; } for (const q in L) if (q !== 'kind') o.L[q] = lerp(o.L[q], L[q], slow);
    if (o.delay > 0) o.delay -= dt; else o.form = still ? 1 : Math.min(1, o.form + dt / 1.5);
    let loud = 0; const B = solo.tmp; B.fill(0); if (solo.id === id && solo.src) loud = solo.pic.at((solo.ac.currentTime - solo.t0) * 1000, B); else if (live?.assistant.id === id) loud = live.feel('agent', B);
    for (let i = 0; i < 14; i++) o.bands[i] = lerp(o.bands[i], still ? 0 : B[i], B[i] > o.bands[i] ? k : k * .6); o.loud = lerp(o.loud, loud, k); o.touch = lerp(o.touch, el.matches(':hover,:hover *') || el.parentElement.matches(':hover') ? 1 : 0, slow); o.kick *= Math.exp(-dt * 2.2); if (!still) o.turn += dt * (o.L.spin + o.kick);
    list.push(coreOf(o, m));
  }
  for (const id in cores) if (!seen.has(id)) { const o = cores[id], m = man(id); o.el = null; o.form -= dt / .42; if (o.form <= 0 || !m) { delete cores[id]; continue; } list.push(coreOf(o, m)); }
}
const coreOf = (o, m) => { const L = o.L, col = tone(COL[m.col]), dark = isDark(); return { t: 'core', x: o.x, y: o.y, r: o.R * L.size, turn: o.turn, form: o.form, kind: L.kind, lobes: L.lobes, depth: L.depth, fuzz: L.fuzz, pitch: L.pitch, warm: L.warm, twist: L.twist, touch: o.touch, bands: o.bands, loud: o.loud, col, hi: dark ? col.map(v => lerp(v, 1, .75)) : col.map(v => v * .45), glow: .13 + L.warm * .05 + o.loud * .18, gain: dark ? 1.1 : 1 }; };
function stepWire(dt, list) {
  const h = $('[data-head]'), s = $('[data-stream]'), f = onCall(); if (!h || !f) { person.form = 0; return; }
  const k = 1 - Math.exp(-dt * 16), lc = f.feel('caller'), lb = f.feel('agent'); person.loud = lerp(person.loud, lc, k); person.form = still ? 1 : Math.min(1, person.form + dt / 1.3);
  for (wire.acc += dt; wire.acc > 1 / 30; wire.acc -= 1 / 30) { wire.a.copyWithin(1, 0); wire.b.copyWithin(1, 0); wire.a[0] = still ? 0 : lc; wire.b[0] = still ? 0 : lb; }
  let ring = f.ring(); wire.since += dt; if (ring !== wire.ring && wire.ring > 0 && wire.ring < 3 && wire.since < .18) ring = wire.ring;      // a check takes milliseconds; the eye needs longer
  if (ring !== wire.ring) { wire.ring = ring; wire.since = 0; $$('.gate').forEach((g, i) => g.classList.toggle('on', i === ring)); } for (let i = 0; i < 4; i++) wire.g[i] = lerp(wire.g[i], i === ring ? 1 : 0, 1 - Math.exp(-dt * 10));
  const b = h.getBoundingClientRect(), r = Math.min(b.width / 2.15, b.height / 2.75), x = b.left + b.width * .46, y = b.top + b.height * .44, ca = tone(CALLER), dark = isDark(), base = dark ? [.30, .42, .80] : [.45, .55, .78]; list.push({ t: 'head', x, y, r, turn: -.55, loud: person.loud, form: person.form, col: ca, hi: dark ? [.50, .64, 1] : [.16, .25, .50], glow: .05 + person.loud * .12 });
  const c = cores[f.assistant.id], q = s.getBoundingClientRect(), x0 = x + r * .92, x1 = c ? c.x - c.R * 1.28 : q.right; list.push({ t: 'stream', x0, x1, y: y + r * .44, h: Math.min(r * .86, (x1 - x0) / 7), a: wire.a, b: wire.b, gates: wire.g, step: wire.acc * 30, form: person.form, ca, cb: tone(COL[f.assistant.col]), base }); $$('.gate').forEach((g, i) => g.style.left = `${x0 - q.left + (x1 - x0) * (i + .5) / 4}px`);
}

/* ── screens ── */
const GATES = ['Hears', 'Understands', 'Checks', 'Speaks'], hearBtn = (id, say, cls = '') => `<button class="btn ${cls}" type="button" data-hear="${id}" data-say="${esc(say)}">${ico('play')}${esc(say)}</button>`;
const JOBS = [['Answers questions about the business', { orders: false, refunds: false }, 'only answers questions about the business'], ['Looks up orders', { orders: true, refunds: false }, 'looks up orders'], ['Looks up orders and asks for refunds', { orders: true, refunds: true }, 'looks up orders and asks a colleague to approve refunds']], jobOf = m => JOBS[m.orders ? m.refunds ? 2 : 1 : 0];
const voices = cur => W.voices.map(b => `<button type="button" class="chip" data-base="${b.id}" aria-pressed="${b.id === cur}"><span><b>${esc(b.name)}</b><small>${esc(b.speaks)}</small></span></button>`).join(''), swatches = cur => Object.keys(COL).map(k => `<button type="button" data-col="${k}" aria-pressed="${k === cur}" aria-label="${k}" style="--c:${COL[k][isDark() ? 0 : 1]}"></button>`).join('');
const PAGES = {
  assistants() {
    return `<section class="home"><div class="lead">${headHTML()}</div><div class="row" id="row">${men().map((m, i) => `<article class="who"><a href="#${m.id}" aria-label="Open ${esc(m.name)}"><span class="slot" data-core="${m.id}" data-i="${i}"></span><b>${esc(m.name)}</b><span class="small">${esc(m.business[0].toUpperCase() + m.business.slice(1))}</span></a>${hearBtn(m.id, 'Hear')}</article>`).join('')}<article class="who add"><a href="#new"><span class="slot"><span>${ico('plus')}</span></span><b>New assistant</b><span class="small">Pick a voice and a job</span></a></article></div><div class="pager" aria-hidden="true">${men().map((_, i) => `<i${i ? '' : ' class="on"'}></i>`).join('')}<i></i></div></section>`;
  },
  one(m, tab) {
    const c = m.c, sl = (k, n, lo, hi, a, b, st) => `<label class="sl"><span>${n}<output id="o-${k}"></output></span><input type="range" id="s-${k}" data-c="${k}" min="${lo}" max="${hi}" step="${st}" value="${c[k]}"><span><em>${a}</em><em>${b}</em></span></label>`, ed = (k, t) => `<span role="button" tabindex="0" data-ed="${k}">${esc(t)}</span>`, part = (k, id) => W[k].find(o => o.id === id && o.ready) || W[k].find(o => o.id === W.defaults[k]), facts = m.knows.split(/\n+|(?<=[.!?])\s+/).filter(Boolean).length, local = W.speaks.find(s => s.id === 'kokoro');
    const P = {
      voice: () => `${sl('pitch', 'Pitch', -4, 4, 'Lower', 'Higher', .5)}${sl('pace', 'Pace', .8, 1.25, 'Slower', 'Quicker', .01)}${sl('warm', 'Warmth', -1, 1, 'Crisp', 'Warm', .05)}${sl('breath', 'Breath', 0, 1, 'Clear', 'Breathy', .05)}<div class="part"><h2>Base voice</h2><div class="vo">${voices(m.base)}</div></div><div class="part"><h2>Colour</h2><div class="sw">${swatches(m.col)}</div></div>${local?.ready && m.base !== 'abby' ? `<div class="part"><label class="op"><input type="checkbox" id="here"${m.here ? ' checked' : ''}><span>Make this voice on this computer<small>Slower to start, but the words stay here.</small></span></label></div>` : ''}<div class="part"><button class="btn" type="button" data-do="reset">Reset the sliders</button></div>`,
      job: () => `<div class="job"><p>${ed('name', m.name)} answers calls for ${ed('business', m.business)}, and opens with ${ed('greet', `“${m.greet}”`)}</p><p>${esc(m.name)} ${ed('can', jobOf(m)[2])}, and knows ${ed('knows', facts ? `${facts} ${facts > 1 ? 'things' : 'thing'} about the business` : 'nothing else about the business yet')}.</p><p>${esc(m.name)} hears with ${ed('hears', part('hears', m.hears).label)} and thinks with ${ed('thinks', part('thinks', m.thinks).label)}.</p></div><p class="small below">Tap anything underlined to change it. The next call follows it.</p><p class="small below">An amount, a date or a promise is only spoken if a record or your own notes prove it. Callers can always ask for a person.</p>${m.id === 'mava' ? '' : `<div class="part"><button class="btn" type="button" data-do="remove">Remove ${esc(m.name)}</button></div>`}`,
      try: () => `<h2>Call ${esc(m.name)}</h2><p class="soft gap">${m.orders ? `You are ${esc(W.customer)}, a customer with these orders.` : `You are ${esc(W.customer)}, a customer.`}</p>${m.orders ? `<ul class="orders">${W.orders.map(o => `<li><b>${esc(o.order_id)}</b>${esc(o.note)}</li>`).join('')}</ul>` : ''}<div class="two"><button class="btn main" type="button" data-do="ring"${W.cannot ? ' disabled' : ''}>${ico('phone')}${W.typing_only ? 'Call and type' : 'Call with the microphone'}</button>${W.typing_only ? '' : `<button class="btn" type="button" data-do="type"${W.cannot ? ' disabled' : ''}>Call and type</button>`}</div>${W.cannot ? `<p class="err">${esc(W.cannot)}</p>` : ''}${W.cannot ? '' : `<div class="part"><h2>Or ask something right away</h2><div class="chips">${questions(m).map(q => `<button class="chip" type="button" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div></div>`}${m.id === 'mava' ? '<p class="small below">Your customers use the <a href="../" target="mava-call">call page</a>. They reach this assistant.</p>' : ''}` };
    return `<section class="one"><div class="left"><div class="hd"><h1 tabindex="-1">${esc(m.name)}</h1><p class="soft">${esc(m.business[0].toUpperCase() + m.business.slice(1))}</p></div><div class="slot" id="big" data-core="${m.id}" data-k=".33"></div><div class="ctl">${hearBtn(m.id, 'Hear the voice', 'main')}</div><p class="odd mid" id="odd"></p></div>
    <div class="panel"><nav class="tabs" aria-label="${esc(m.name)}">${[['voice', 'Voice', ''], ['job', 'Job', '-job'], ['try', 'Try a call', '-try']].map(t => `<a href="#${m.id}${t[2]}"${t[0] === tab ? ' aria-current="page"' : ''}>${t[1]}</a>`).join('')}</nav>${P[tab]()}</div></section>`;
  },
  live: () => '<section class="live" id="live"></section>',
  calls() {
    const p = calls.filter(c => c.person).length; if (!calls.length) return `<section class="calls"><div class="quiet"><h1 tabindex="-1">${keeps ? 'No calls yet' : 'Calls are not kept'}</h1><p class="soft">${keeps ? 'A finished call appears here, with both voices, until the server stops.' : 'The server was started with LIVE_KEEP_CALLS=0.'}</p><a class="btn main" href="#${men()[0]?.id || 'assistants'}-try">${ico('phone')}Try a call</a><a class="btn" href="#call-sample">${ico('play')}Hear a recorded call</a></div></section>`;
    return `<section class="calls"><div class="lead"><h1 tabindex="-1">${calls.length === 1 ? 'One recent call' : `${calls.length} recent calls`}</h1><p>${p ? `${p === 1 ? 'One' : p} needed a person. ` : ''}The last ${keeps} stay here until the server stops.</p></div><div class="tools2"><span></span><div class="chips" role="group" aria-label="Show">${['All', 'Settled', 'Needed a person'].map((t, i) => `<button class="chip" type="button" data-f="${i}" aria-pressed="${i === filter}">${t}</button>`).join('')}</div></div><div class="list" id="list"></div></section>`;
  },
  call: () => '<section class="call" id="call"><p class="soft">Opening the recording</p></section>',
  new() {
    draft ||= { id: 'draft', name: '', business: '', base: 'joan', col: 'gold', c: PLAIN(), orders: false, refunds: false, knows: '', here: false, hears: '', thinks: '' }; draft.greet = greeting(draft);
    return `<section class="one"><div class="left"><div class="hd"><h1 tabindex="-1">New assistant</h1><p class="soft">Choose how it sounds and what it does.</p></div><div class="slot" id="big" data-core="draft" data-k=".33"></div><div class="ctl">${hearBtn('draft', 'Hear the voice')}</div></div><form class="panel" id="make"><h2>Voice</h2><div class="vo gap">${voices(draft.base)}</div><div class="part"><h2>Colour</h2><div class="sw">${swatches(draft.col)}</div></div><label class="fld">Name<input id="n-name" autocomplete="off" maxlength="24" value="${esc(draft.name)}" placeholder="Asha"></label><label class="fld">Business<input id="n-business" autocomplete="off" maxlength="40" value="${esc(draft.business)}" placeholder="Asha Dental"></label><div class="part"><h2>Job</h2><div class="chips">${JOBS.map((j, i) => `<button type="button" class="chip" data-job="${i}" aria-pressed="${j === jobOf(draft)}">${j[0]}</button>`).join('')}</div></div><label class="fld">What it should know<textarea id="n-knows" rows="5" maxlength="1500" placeholder="We are open Monday to Saturday, 9 am to 7 pm. A check-up costs $40.">${esc(draft.knows)}</textarea></label><p class="small">One fact per sentence. The assistant repeats them in your words and adds nothing.</p><p class="err" id="n-err" role="alert" hidden></p><div class="part"><button class="btn main" type="submit">Create assistant</button></div></form></section>`;
  },
};
const greeting = d => `Hello, ${d.business.trim() || 'your business'}. This is ${d.name.trim() || voice(d.base)?.name || 'Asha'}, an automated assistant. How can I help?`;
function questions(m) { const q = []; if (m.orders) q.push('Where is my desk lamp?', m.refunds ? 'I want my money back for the headphones.' : 'Did my payment for the headphones go through?'); if (/\bopen\b/i.test(m.knows)) q.push('When are you open?'); if (/[$₹€£]\s?\d/.test(m.knows)) q.push('What does it cost?'); return [...q, 'Can I talk to a person?']; }
function headHTML() { const f = onCall(), free = men().filter(m => m.id !== f?.assistant.id).map(m => m.name), n = calls.length, p = calls.filter(c => c.person).length, w = desk.waiting.length; return `<h1 tabindex="-1" id="hl">${f ? `${esc(f.assistant.name)} is on a call.` : free.length > 1 ? 'Everyone is ready for the next call.' : `${esc(free[0] || '')} is ready for the next call.`}</h1><p id="hs">${w ? `${w === 1 ? 'A refund waits' : `${w} refunds wait`} for your decision. <a href="#live">Decide</a>` : f ? `<a href="#live">${f.mine ? 'Back to the call' : 'Watch the call'}</a>` : n ? `${n === 1 ? 'One recent call' : `${n} recent calls`}${p ? n === 1 ? ', and it needed a person' : `, ${p === 1 ? 'one' : p} needed a person` : ''}.` : 'Open an assistant to change its voice or to try a call.'}</p>${desk.trouble ? `<p class="odd">${esc(desk.trouble)}</p>` : ''}`; }

/* ── going from screen to screen ── */
let route = '', P = {}, filter = 0;
function go(same) {
  const h = decodeURIComponent(location.hash.slice(1)) || 'assistants', [id, tab] = h.split('-'), m = id !== 'draft' && man(id), prev = route; route = h; const sameMan = m && P.m === m; same = same === true; P = { m, tab: m ? (tab === 'job' || tab === 'try' ? tab : 'voice') : '' }; if (!sameMan && !same) hush(); if (!same || id !== 'call') pauseRec(); 
  const page = m ? 'one' : id === 'call' ? 'call' : PAGES[id] && id !== 'one' ? id : 'assistants'; if (page === 'assistants') route = 'assistants'; view.innerHTML = PAGES[page](m, P.tab); paintNav(); if (!same) { if (!(sameMan && innerWidth <= 820)) scrollTo({ top: 0, behavior: 'instant' }); if (prev) view.querySelector('h1')?.focus({ preventScroll: true }); }
  paintOdd(); if (m && P.tab === 'voice') outs(); if (page === 'live') paintLive(true); if (page === 'calls') paintList(); if (page === 'call') openCall(tab); paintPlay();
  const row = $('#row'); if (row) row.onscroll = () => { const i = Math.round(row.scrollLeft / (row.scrollWidth - row.clientWidth) * men().length); $$('.pager i').forEach((d, j) => d.classList.toggle('on', i === j)); }; spinBig();
}
function paintNav() { const key = P.m ? 'assistants' : route.startsWith('call') ? 'calls' : PAGES[route] ? route : 'assistants'; $$('#nav a').forEach(a => a.dataset.n === key ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')); const l = $('#nav [data-n=live]'), on = !!onCall() || desk.calls.length > 0, want = desk.waiting.length > 0 || desk.calls.some(c => c.wants_person); l.innerHTML = 'Live' + (on || want ? `<i class="dot${want ? ' want' : ''}"></i>` : ''); mark(); }
function paintOdd() { const o = $('#odd'); if (o) o.textContent = desk.trouble || ''; }
function mark() { const a = $('#nav [aria-current]'), k = $('#mark'); if (!a) return; k.style.width = a.offsetWidth + 'px'; k.style.transform = `translateX(${a.offsetLeft}px)`; }
function paintHead() { const l = $('.home .lead'); if (l) { const now = headHTML(); if (l.dataset.now !== now) { l.dataset.now = now; l.innerHTML = now; } } paintNav(); }
function outs() { const c = P.m.c, pc = v => Math.round(Math.abs(v) * 100) + '%', say = { pitch: c.pitch ? `${c.pitch > 0 ? '+' : '−'}${Math.abs(c.pitch)} semitones` : 'Unchanged', pace: Math.abs(c.pace - 1) > .005 ? pc(c.pace) : 'Unchanged', warm: c.warm ? (c.warm > 0 ? '+' : '−') + pc(c.warm) : 'Unchanged', breath: c.breath ? pc(c.breath) : 'None' }; for (const k in say) { const i = $('#s-' + k), z = { pitch: 50, pace: (1 - .8) / .45 * 100, warm: 50, breath: 0 }[k]; i.value = c[k]; $('#o-' + k).textContent = say[k]; i.style.setProperty('--p', (c[k] - i.min) / (i.max - i.min) * 100 + '%'); i.style.setProperty('--z', z + '%'); i.setAttribute('aria-valuetext', say[k]); } }

/* ── live ── */
function wish(r) { const o = r.order || {}; return `<div class="wish" data-a="${r.action_id}"><div><p>${esc(r.name)} wants ${money(r.amount)} back for the ${esc((o.item || 'order ' + r.order_id).toLowerCase())}.</p><p class="small">${[`Order ${esc(r.order_id)}`, o.payment === 'captured' && 'payment received', o.delivered_on && `delivered on ${day(o.delivered_on)}`, o.return_window && `return window ${esc(o.return_window)}`].filter(Boolean).join(', ')}</p></div><button class="btn main" type="button" data-yes="${r.action_id}">Pay back ${money(r.amount)}</button><button class="btn" type="button" data-no="${r.action_id}">Decline</button></div>`; }
function paintLive(all) {
  const s = $('#live'); if (!s) return; const f = feed, others = desk.calls.filter(c => c.id !== f?.id), state = !f ? 'quiet' : f.over ? 'over' : f.assistant ? 'on' : 'wait', open = desk.waiting, key = [state, f?.id, state === 'on' ? '' : JSON.stringify([open, calls.some(c => c.id === f?.id)])].join('|');
  if (state !== 'on') {
    if (s.dataset.key === key && !all) return; s.dataset.key = key;
    if (state === 'wait') s.innerHTML = '<div class="quiet"><h1 tabindex="-1">Connecting</h1></div>';
    else if (state === 'quiet') s.innerHTML = `<div class="quiet"><h1 tabindex="-1">${open.length ? 'Nobody is calling, but a decision is waiting' : 'Nobody is calling'}</h1>${open.map(wish).join('') || '<p class="soft">The next call shows up here by itself.</p>'}<div class="chips mid">${men().slice(0, 4).map(m => `<a class="btn${open.length ? '' : ' main'}" href="#${m.id}-try">${ico('phone')}Call ${esc(m.name)}</a>`).join('')}</div></div>`;
    else { const kept = calls.some(c => c.id === f.id); s.innerHTML = `<div class="quiet"><h1 tabindex="-1">${esc(f.why || 'The call has ended')}</h1><p class="soft">${f.assistant ? `${esc(f.assistant.name)} and ${esc(f.name)} talked for ${mmss(f.seconds || 0)}.` : 'The line never opened.'}</p>${f.acts?.length ? `<div class="sum">${f.acts.map(a => did([a.icon, a.text])).join('')}</div>` : ''}${open.map(wish).join('')}<div class="chips mid">${kept ? `<a class="btn main" href="#call-${f.id}">${ico('play')}Open the recording</a>` : ''}${f.assistant ? `<a class="btn" href="#${f.assistant.id}-try">${ico('phone')}Call ${esc(f.assistant.name)}</a>` : ''}</div></div>`; }
    return;
  }
  if (s.dataset.key !== key) {
    s.dataset.key = key; rowsOf.clear(); wire.ring = -2;
    s.innerHTML = `<div class="hd"><h1 tabindex="-1">${f.mine ? `You are talking to ${esc(f.assistant.name)}` : `${esc(f.name)} is talking to ${esc(f.assistant.name)}`}</h1><span class="time num" id="lt"></span></div><div class="wire"><i data-head></i><div class="str" data-stream>${GATES.map(g => `<span class="gate">${g}</span>`).join('')}</div><i data-core="${f.assistant.id}" data-k=".34"></i></div><div class="names"><div><b>${f.mine ? 'You' : esc(f.name)}</b>${f.mine ? `as ${esc(f.name)}` : 'Caller'}</div><div id="other"></div></div><div class="talk" id="talk" aria-live="off"></div><div id="wishes"></div><div class="bar" id="bar"></div>`; paintBar();
  } else if (all) paintBar();
  const w = $('#wishes'), here = open.filter(r => r.call_id === f.id), ids = here.map(r => r.action_id).join(); if (w.dataset.ids !== ids) { w.dataset.ids = ids; const t = $('#talk'), low = t.scrollHeight - t.scrollTop - t.clientHeight < 90; w.innerHTML = here.map(wish).join(''); if (low) t.scrollTop = 1e6; }
  const other = others.filter(c => !f.mine || c.id !== f.id).length, o = $('#bar [data-do=next]'); if (o) { o.hidden = !other || f.mine; o.textContent = other > 1 ? `${other} more calls` : 'Another call'; } paintTalk(f);
}
function paintBar() {
  const b = $('#bar'), f = onCall(); if (!b || !f) return; const guest = [...f.call.clauses.values()].some(c => c.person) && !f.acts.findLast(a => a.icon === 'person')?.text.endsWith('left'); $('#other').innerHTML = guest ? `<b>${f.person ? 'You' : 'A colleague'}</b>instead of ${esc(f.assistant.name)}` : `<b>${esc(f.assistant.name)}</b>${esc(f.assistant.business)}`; const box = (id, hint, label) => `<form class="ask" id="${id}"><input autocomplete="off" maxlength="200" placeholder="${esc(hint)}" aria-label="${esc(label)}"><button class="round" aria-label="Send">${ico('send')}</button></form>`, typed = b.querySelector('input')?.value || '', had = document.activeElement === b.querySelector('input');
  b.innerHTML = f.mine ? `${f.noMic || !f.mic.media ? '' : `<button class="btn" type="button" data-do="mute" aria-pressed="${f.mic.muted}">${ico(f.mic.muted ? 'off' : 'mic')}${f.mic.muted ? 'Unmute' : 'Mute'}</button>`}${box('say', f.noMic || 'You can also type', `Type to ${f.assistant.name}`)}<button class="btn main" type="button" data-do="end">End call</button>`
    : f.person ? `<button class="btn" type="button" data-do="mute" aria-pressed="${!!f.mic?.muted}">${ico(f.mic?.muted ? 'off' : 'mic')}${f.mic?.muted ? 'Unmute' : 'Mute'}</button><p class="soft grow">${f.call.clauses.has(f.person) ? `You are talking to ${esc(f.name)}.` : 'Putting you through.'}</p><button class="btn main" type="button" data-do="return">Give back to ${esc(f.assistant.name)}</button>`
      : `<button class="btn${f.aloud ? '' : ' main'}" type="button" data-do="listen" aria-pressed="${!!f.aloud}">${ico(f.aloud ? 'stop' : 'ear')}${f.aloud ? 'Stop listening' : 'Listen in'}</button>${box('whisper', `Whisper to ${f.assistant.name}`, `Whisper to ${f.assistant.name}. The caller does not hear it.`)}<button class="btn" type="button" data-do="take">${ico('person')}Take the call</button><button class="btn" type="button" data-do="next" hidden></button>`;
  const i = b.querySelector('input'); if (i) { i.value = typed; if (had) i.focus(); }
}
/* the words, each at the moment it is heard */
const rowsOf = new Map(); let waiting = [];
const shape = (pic, a, b, w) => { if (!pic || b <= a) return ''; const loud = pic.mean(a, b), wide = (b - a) / (w.length * 62 + 90); return ` style="font-weight:${Math.round(430 + loud * 260)};font-stretch:${Math.round(clamp(88 + wide * 14, 88, 118))}%"`; };
function script(call, acts, name, agent) {
  const out = []; for (const t of call.turns) {
    if (t.text) out.push({ k: 'c' + t.id, cls: 'c', name, text: t.text, turn: t });
    acts.forEach((a, i) => { if (a.turn === t.id) out.push({ k: 'x' + i, did: [a.icon, a.text] }); });
    for (const c of t.clauses) if (c.draft) out.push({ k: 'd' + c.id, did: ['shield', `Not said, because nothing proves it: “${c.draft}”`], held: true });
    const said = t.clauses.filter(c => c.text); if (said.length) out.push({ k: 's' + t.id, cls: 'a', name: agent, said, turn: t });
  } return out;
}
function paintTalk(f) {
  const t = $('#talk'); if (!t) return; const call = f.call, list = script(call, f.acts, f.mine ? 'You' : f.name, f.assistant.name); if (call.partial) list.push({ k: 'now', cls: 'c', name: f.mine ? 'You' : f.name, text: call.partial });
  const end = t.scrollHeight - t.scrollTop - t.clientHeight < 90; let last = null, fresh = false; const keep = new Set(list.map(r => r.k)); for (const [k, r] of rowsOf) if (!keep.has(k)) { r.el.remove(); rowsOf.delete(k); }
  for (const r of list) {
    const sig = r.did ? r.did[1] : r.text ?? r.said.map(c => c.id + c.text + (c.complete ? 1 : 0)).join('|'); let o = rowsOf.get(r.k);
    if (!o) { const el = document.createElement('div'); o = { el, sig: null }; rowsOf.set(r.k, o); fresh = true; } if (o.el.previousElementSibling !== last || !o.el.parentNode) last ? last.after(o.el) : t.prepend(o.el); last = o.el;
    if (o.sig === sig) continue; o.sig = sig; fresh = true;
    if (r.did) { o.el.className = 'did' + (r.held ? ' held' : ''); o.el.innerHTML = `${ico(r.did[0])}<span>${esc(r.did[1])}</span>`; }
    else { o.el.className = `ln ${r.cls}`; const old = new Set([...o.el.querySelectorAll('.w:not(.off)')].map(e => e.dataset.i)); o.el.innerHTML = `<small>${esc(r.name)}</small><p>${r.said ? r.said.map(c => c.words.map((w, i) => { const id = c.id + ':' + i, next = c.words[i + 1]?.at ?? c.ms, on = old.has(id) || f.past?.has(c.id); return w.w ? `<span class="w${on ? '' : ' off'}" data-i="${id}"${shape(f.clips.get(c.id), w.at, next, w.w)}>${esc(w.w)} </span>` : ''; }).join('')).join('') : esc(r.text)}</p>`; if (r.said) waiting.push(...[...o.el.querySelectorAll('.off')].map(el => ({ el, c: call.clauses.get(el.dataset.i.slice(0, el.dataset.i.lastIndexOf(':'))), i: +el.dataset.i.slice(el.dataset.i.lastIndexOf(':') + 1), turn: r.turn }))); }
  }
  if (fresh) { $$('#talk .ln').forEach((e, i, a) => e.classList.toggle('now', i >= a.length - 2)); if (end) t.scrollTo({ top: 1e6, behavior: still ? 'instant' : 'smooth' }); }
}
function stepWords(f) { const T = f.clock(), done = new Map(); waiting = waiting.filter(w => { if (!w.el.isConnected) return false; if (!done.has(w.c)) done.set(w.c, f.call.played(w.c, T)); if (done.get(w.c) > (w.c.words[w.i]?.at ?? 1e9)) { w.el.classList.remove('off'); return false; } if (T > w.turn.cut) { w.el.remove(); return false; } return true; }); }

/* ── calls that are over ── */
const who = (w, mine) => w === 1 ? CALLER : w === 2 ? COL[mine] : null;
function printOf(cv, at, done, rows, step, col) {
  const w = cv.clientWidth, h = cv.clientHeight; if (!w) return; const d = Math.min(2, devicePixelRatio || 1), g = cv.getContext('2d'); if (cv.width !== Math.round(w * d)) { cv.width = Math.round(w * d); cv.height = Math.round(h * d); } g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h); const cols = Math.floor(w / step), side = isDark() ? 0 : 1, rest = isDark() ? '#8d9bbd' : '#8693b3', rh = h / rows, max = Math.min(step, rh) * .56;
  for (let x = 0; x < cols; x++) { const [side2, B] = at((x + .5) / cols), c = who(side2, col); g.globalAlpha = x / cols <= done ? 1 : .38; g.fillStyle = c ? c[side] : rest; g.beginPath(); for (let r = 0; r < rows; r++) { const e = c ? Math.max(B[Math.floor(r / rows * 14)], B[Math.min(13, Math.ceil((r + .5) / rows * 14))] * .8) : 0, q = .55 + e ** 1.15 * (max - .2); if (!c && r !== rows >> 1) continue; const px = (x + .5) * step, py = h - (r + .5) * rh; g.moveTo(px + q, py); g.arc(px, py, q, 0, TAU); } g.fill(); } g.globalAlpha = 1;
}
function small(b64) { const u = Uint8Array.from(atob(b64 || ''), c => c.charCodeAt(0)), n = u.length / 16, B = new Float32Array(14); return f => { const i = Math.min(n - 1, Math.floor(f * n)) * 16; if (!n) return [0, B]; for (let j = 0; j < 14; j++) B[j] = u[i + 2 + j] / 255; return [u[i], B]; }; }
function paintList() { const l = $('#list'); if (!l) return; const some = calls.filter(c => !filter || (filter === 2) === c.person); l.innerHTML = some.map(c => `<a href="#call-${c.id}"><span><b>${esc(c.name)}</b><span class="small">${esc(c.assistant.name)}, ${esc(c.assistant.business)}</span></span><span class="out">${esc(c.did.at(-1) || `“${c.last}”`)}</span><canvas data-p="${c.id}" aria-hidden="true"></canvas><span class="tm num">${new Date(c.since * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}<br><span class="small">${mmss(c.seconds)}</span></span></a>`).join('') || '<p class="soft">None of the recent calls.</p>'; $$('#list canvas').forEach(cv => { const c = calls.find(x => x.id === cv.dataset.p); printOf(cv, small(c.print), 1, 6, 4, c.assistant.col); }); }

const rec = { on: false, t: 0 };
async function openCall(id) {
  const box = $('#call'); let R; try { R = id === 'sample' ? await Recording.fromFile(new URL('../sample-call.json', import.meta.url)) : await Recording.from(await (await api('calls/' + id)).json()); } catch (e) { if ($('#call') === box) box.innerHTML = `<div class="quiet"><h1 tabindex="-1">This recording is not here any more</h1><p class="soft">Recordings stay until the server stops, and only the last ${keeps} are kept.</p><a class="btn main" href="#calls">See the calls</a></div>`; return; }
  if ($('#call') !== box) return; const about = R.about.assistant ? R.about : { name: 'Priya', assistant: { ...MAVA_THEN }, did: [], since: 0 }, m = about.assistant, call = new Call(), log = [...R.log].sort((a, b) => a.t - b.t), acts = []; Object.assign(rec, { R, m, t: 0, on: false, d: R.end, last: -1, hit: null });
  const speaking = []; for (const e of log) { call.apply(e); if (e.type === 'caller.speaking') speaking.push(e.t); const d = deed(e); if (d) acts.push({ turn: e.turn_id || call.latest?.id, icon: d[0], text: d[1] }); }
  rec.caller = Picture.of(R.caller.pcm, R.caller.rate, R.caller.from); rec.clips = new Map([...R.clips].map(([k, c]) => [k, Picture.of(c.pcm, c.rate)])); rec.plays = log.filter(e => e.type === 'play' && rec.clips.has(e.clause_id)); const waits = log.filter(e => e.type === 'turn.trace').map(e => e.wait_ms).sort((a, b) => a - b), mid = waits.length ? (waits[waits.length - 1 >> 1] + waits[waits.length >> 1]) / 2000 : 0;
  const html = script(call, acts, about.name, m.name).map(r => {
    if (r.did) return did(r.did).replace('class="did"', `class="did${r.held ? ' held' : ''}"`); let words;
    if (r.said) words = r.said.flatMap(c => c.words.map((w, i) => { const p = rec.plays.find(p => p.clause_id === c.id && w.at >= p.off - 40 && w.at < p.off + p.ms); return p && w.w ? [w.w, p.t + w.at - p.off, shape(rec.clips.get(c.id), w.at, c.words[i + 1]?.at ?? c.ms, w.w)] : null; })).filter(Boolean);
    else { const end = r.turn.wait?.a ?? 0, from = Math.max(R.caller.from, speaking.filter(t => t < end).at(-1) ?? end - 2000) - 250, sr = R.caller.rate, cut = R.caller.pcm.slice(Math.max(0, (from - R.caller.from) * sr / 1000), Math.max(0, (end - R.caller.from) * sr / 1000)), ms = Math.max(300, end - from); words = timing(r.text, cut.length ? levels(cut, sr) : [1], ms).map((w, i, a) => [w.w, from + w.at, cut.length ? shape(rec.caller, from + w.at - R.caller.from, from + (a[i + 1]?.at ?? ms) - R.caller.from, w.w) : '']); }
    return words.length ? `<div class="ln ${r.cls}"><small>${esc(r.name)}</small><p>${words.map(w => `<span class="w" data-t="${Math.round(w[1])}"${w[2]}>${esc(w[0])} </span>`).join('')}</p></div>` : '';
  }).join(''), held = [...call.clauses.values()].filter(c => c.draft).length, done = about.did.length ? about.did : acts.map(a => a.text);
  box.innerHTML = `<a class="back" href="#calls">${ico('back')}Calls</a><h1 tabindex="-1">${esc(about.name)}</h1><p class="soft">${esc(m.name)}, ${esc(m.business)}. ${about.since ? new Date(about.since * 1000).toLocaleString([], { weekday: 'long', hour: 'numeric', minute: '2-digit' }) + ', ' : ''}${mmss(rec.d / 1000)} long</p><div class="print" id="print" role="slider" tabindex="0" aria-label="Place in the call" aria-valuemin="0" aria-valuemax="${Math.round(rec.d / 1000)}" aria-valuenow="0"><canvas></canvas><i></i></div><div class="play"><button class="btn main" id="pp" type="button"></button><span class="num soft" id="clock"></span><span class="small cap">Each column is the real sound: low at the bottom, high at the top</span></div><div class="cols"><div class="tr" id="tr">${html}</div><aside class="side"><h2>What ${esc(m.name)} did</h2><ul>${[...new Set(done)].map(d => `<li>${ico('check')}<span>${esc(d)}</span></li>`).join('')}${held ? `<li>${ico('shield')}<span>Held back ${held === 1 ? 'one sentence' : `${held} sentences`} that nothing proves</span></li>` : ''}${mid ? `<li>${ico('clock')}<span>Answered after ${mid.toFixed(1)} seconds, usually</span></li>` : ''}</ul></aside></div>`;
  const p = $('#print'), set = e => { const b = p.getBoundingClientRect(); seek(clamp((e.clientX - b.left) / b.width) * rec.d); }; p.onpointerdown = e => { p.setPointerCapture(e.pointerId); rec.drag = rec.on; pauseRec(); set(e); p.onpointermove = set; }; p.onpointerup = p.onpointercancel = () => { p.onpointermove = null; if (rec.drag) playRec(); rec.drag = false; };
  p.onkeydown = e => { const k = { ArrowRight: 2000, ArrowLeft: -2000 }[e.key]; if (k) { e.preventDefault(); const was = rec.on; pauseRec(); seek(clamp(rec.t + k, 0, rec.d)); if (was) playRec(); } }; $('#pp').onclick = () => rec.on ? pauseRec() : playRec(); $('#tr').onclick = e => { const w = e.target.closest('.w'); if (w) { pauseRec(); seek(+w.dataset.t); playRec(); } }; paintRec(true);
}
const MAVA_THEN = { id: 'mava', name: 'Mava', business: 'the store', col: 'blue', base: 'abby', c: null };
function moment(f) { const t = f * rec.d, p = rec.plays.find(p => t >= p.t && t < p.t + p.ms), B = solo.tmp; if (p && rec.clips.get(p.clause_id).at(p.off + t - p.t, B) > .06) return [2, B]; return rec.caller.at(t - rec.caller.from, B) > .1 ? [1, B] : [0, B]; }
function seek(t) { rec.t = t; paintRec(true); }
function playRec() { if (!rec.R) return; hush(); if (rec.t >= rec.d - 100) rec.t = 0; rec.on = true; rec.R.play(rec.t); paintRec(true); }
function pauseRec() { if (!rec.on) return; rec.on = false; rec.R.stop(); paintRec(true); }
function paintRec(all) { const p = $('#print'); if (!p) return; const k = rec.t / rec.d; p.querySelector('i').style.transform = `translateX(${k * p.clientWidth}px)`; $('#clock').textContent = `${mmss(rec.t / 1000)} of ${mmss(rec.d / 1000)}`; p.setAttribute('aria-valuenow', Math.round(rec.t / 1000)); p.setAttribute('aria-valuetext', mmss(rec.t / 1000)); if (all) $('#pp').innerHTML = ico(rec.on ? 'pause' : 'play') + (rec.on ? 'Pause' : 'Play'); const col = Math.round(k * p.clientWidth / 5); if (all || col !== rec.last) { rec.last = col; printOf(p.querySelector('canvas'), moment, k, 14, 5, rec.m.col); } let hit = null; for (const w of $$('#tr .w')) if (+w.dataset.t <= rec.t + 20 && rec.t > 0) hit = w; if (hit !== rec.hit) { rec.hit?.classList.remove('hit'); hit?.classList.add('hit'); rec.hit = hit; } }

/* ── changing an assistant ── */
const ASKS = { name: 'What is it called?', business: 'Who does it answer for?', greet: 'How does a call open?', can: 'What may it do?', knows: 'What should it know?', hears: 'What does it hear with?', thinks: 'What does it think with?' };
function edit(k) {
  const m = P.m, sh = $('#sheet'), ops = k === 'can' ? JOBS.map((j, i) => ({ id: i, label: j[0], ready: true, on: j === jobOf(m) })) : k === 'hears' || k === 'thinks' ? W[k].map(o => ({ ...o, on: o.id === (W[k].some(x => x.id === m[k] && x.ready) ? m[k] : W.defaults[k]) })) : null, hint = { greet: 'It has to say that this is an automated assistant.', knows: 'One fact per sentence, such as opening hours and prices. It repeats them in your words and adds nothing.' }[k] || '';
  sh.innerHTML = `<form><h2>${ASKS[k]}</h2>${ops ? ops.map(o => `<label class="op"><input type="radio" name="o" value="${o.id}"${o.on ? ' checked' : ''}${o.ready ? '' : ' disabled'}><span>${esc(o.label)}${o.ready ? '' : `<small>${esc(o.missing)}</small>`}</span></label>`).join('') : k === 'greet' || k === 'knows' ? `<textarea id="ed" rows="${k === 'knows' ? 8 : 3}" maxlength="${k === 'knows' ? 1500 : 200}" aria-label="${ASKS[k]}">${esc(m[k])}</textarea>` : `<input type="text" id="ed" maxlength="${k === 'name' ? 24 : 40}" aria-label="${ASKS[k]}" value="${esc(m[k])}">`}${hint ? `<p class="small gap">${hint}</p>` : ''}<p class="err" role="alert" hidden></p><div class="end"><button class="btn" type="button" data-do="shut">Cancel</button><button class="btn main">Save</button></div></form>`;
  sh.firstElementChild.onsubmit = async e => { e.preventDefault(); const v = ops ? sh.querySelector(':checked')?.value : $('#ed').value.trim(), change = k === 'can' ? JOBS[v][1] : { [k]: v }; try { await save(m, change); sh.close(); go(true); $(`[data-ed=${k}]`)?.focus(); toast('Saved'); } catch (x) { const er = sh.querySelector('.err'); er.hidden = false; er.textContent = x.message; } }; sh.showModal();
}
let tt; function toast(s) { const t = $('#toast'); t.textContent = s; t.classList.add('on'); clearTimeout(tt); tt = setTimeout(() => t.classList.remove('on'), 3200); }
function spinBig() { const b = $('#big'); if (!b) return; let x = null; b.onpointerdown = e => { x = e.clientX; b.setPointerCapture(e.pointerId); }; b.onpointermove = e => { const o = cores[b.dataset.core]; if (x == null || !o) return; const d = (e.clientX - x) * .011; o.turn += d; o.kick = clamp(d * 22, -5, 5); x = e.clientX; }; b.onpointerup = b.onpointercancel = () => x = null; }

/* ── what a click does ── */
const setLight = () => { $('#light').innerHTML = ico(isDark() ? 'sun' : 'moon'); }, oops = e => toast(e.message);
const DO = {
  reset: m => save(m, { c: PLAIN() }).then(() => { outs(); toast('Back to the plain voice'); }, oops), ring: m => ring(m, true), type: m => ring(m, false), shut: () => $('#sheet').close(),
  remove: async (m, t) => { if (!t.dataset.sure) { t.dataset.sure = 1; t.textContent = `Really remove ${m.name}?`; return; } try { await api('assistants/' + m.id, 'DELETE'); W.assistants = men().filter(x => x !== m); location.hash = 'assistants'; toast(`${m.name} was removed`); } catch (e) { oops(e); } },
  listen: () => { feed.listen(!feed.aloud); paintBar(); }, take: () => feed.takeCall().then(() => paintBar(), e => toast(e.name === 'NotAllowedError' ? 'Allow the microphone to talk to the caller.' : 'No microphone was found.')), return: () => { feed.giveBack(); paintBar(); },
  mute: () => { feed.mic.muted = !feed.mic.muted; paintBar(); }, end: () => feed.hangUp(), next: () => { const l = desk.calls, i = l.findIndex(c => c.id === feed.id); follow(l[(i + 1) % l.length].id); },
};
document.addEventListener('click', e => {
  const t = e.target.closest('button,[data-do],[data-ed]'); if (!t) return; const d = t.dataset, m = P.m, on = m || (route === 'new' ? draft : null);
  if (t.id === 'light') { root.dataset.theme = isDark() ? 'light' : 'dark'; localStorage.setItem('bmv.theme', root.dataset.theme); setLight(); $$('.sw').forEach(s => s.innerHTML = swatches(on.col)); paintList(); paintRec(true); }
  else if (d.hear) { if (solo.id === d.hear) return hush(); hear(man(d.hear)); }
  else if (d.base) { on.base = d.base; $$('[data-base]').forEach(b => b.setAttribute('aria-pressed', b === t)); if (on === draft) draft.greet = greeting(draft); (m ? save(m, {}) : Promise.resolve()).then(() => hear(on), oops); }
  else if (d.col) { on.col = d.col; $$('[data-col]').forEach(b => b.setAttribute('aria-pressed', b === t)); const o = cores[on.id]; if (o) o.kick = 3; if (m) save(m, {}).catch(oops); }
  else if (d.job) { Object.assign(draft, JOBS[d.job][1]); $$('[data-job]').forEach(b => b.setAttribute('aria-pressed', b === t)); }
  else if (d.ed) edit(d.ed); else if (d.q) ring(m, false, d.q); else if (d.f) { filter = +d.f; $$('[data-f]').forEach(b => b.setAttribute('aria-pressed', b === t)); paintList(); }
  else if (d.yes || d.no) { t.closest('.wish').querySelectorAll('button').forEach(b => b.disabled = true); decide(d.yes || d.no, !!d.yes); }
  else if (d.do) DO[d.do](m, t);
});
document.addEventListener('input', e => { const k = e.target.dataset?.c; if (k && P.m) { P.m.c[k] = +e.target.value; outs(); const o = cores[P.m.id]; if (k === 'pace' && o) o.kick = (P.m.c.pace - .9) * 4; if (solo.id === P.m.id) solo.tone?.set(P.m.c); } const f = /^n-(name|business|knows)$/.exec(e.target.id); if (f) { draft[f[1]] = e.target.value; draft.greet = greeting(draft); $('#n-err').hidden = true; } });
document.addEventListener('change', e => { if (!P.m) return; if (e.target.id === 'here') save(P.m, { here: e.target.checked }).catch(oops); const k = e.target.dataset?.c; if (k) save(P.m, {}).then(() => { if (solo.id === P.m?.id || k === 'pitch' || k === 'pace') hear(P.m); }, oops); });
document.addEventListener('submit', async e => {
  if (e.target.id === 'say' || e.target.id === 'whisper') { e.preventDefault(); const i = e.target.querySelector('input'), v = i.value.trim(); if (!v || !onCall()) return; i.value = ''; feed.send(e.target.id === 'say' ? 'caller.typed' : 'call.whisper', { text: v }); if (e.target.id === 'whisper') toast(`${feed.assistant.name} will take that into the next answer.`); }
  if (e.target.id === 'make') { e.preventDefault(); const er = $('#n-err'), n = draft.name.trim(), b = draft.business.trim(), bad = !n ? ['Give the assistant a name.', '#n-name'] : !b ? ['Add the name of the business.', '#n-business'] : null; if (bad) { er.hidden = false; er.textContent = bad[0]; $(bad[1]).focus(); return; } try { const { id: _, ...raw } = draft, m = await (await api('assistants', 'POST', raw)).json(); W.assistants.push(m); if (cores.draft) { cores[m.id] = cores.draft; delete cores.draft; } draft = null; location.hash = m.id + '-try'; toast(`${m.name} is ready`); } catch (x) { er.hidden = false; er.textContent = x.message; } }
});
document.addEventListener('keydown', e => { if (e.target.dataset?.ed && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); edit(e.target.dataset.ed); } });
addEventListener('hashchange', () => go()); addEventListener('resize', () => { fit(); mark(); paintList(); paintRec(true); });

/* ── the clock of the page ── */
let ratio = Math.min(2, devicePixelRatio || 1), last = 0, heavy = 0; const fit = () => Stage.size(innerWidth, innerHeight, ratio);
function frame(n) {
  requestAnimationFrame(frame); if (document.hidden) { last = n; return; } const raw = (n - last) / 1000, dt = clamp(raw, 0, .05), f = onCall(); last = n; if (!still) T += dt;
  if (f) { f.tick(); if ($('#talk')) { $('#lt').textContent = mmss(f.clock() / 1000); if (f.shown !== f.call.version) { f.shown = f.call.version; paintTalk(f); } stepWords(f); } }
  if (rec.on) { rec.t = rec.R.now(); if (rec.t >= rec.d) pauseRec(); else paintRec(); }
  if (!Stage.ok) return; const list = []; stepCores(dt, list); stepWire(dt, list); Stage.draw(list, T, isDark() ? 1 : 0);
  heavy = raw > .026 && raw < .3 ? heavy + 1 : Math.max(0, heavy - 1); if (heavy > 45 && ratio > 1) { ratio = Math.max(1, ratio - .5); fit(); heavy = 0; }
}
setInterval(() => { if (document.hidden) onCall()?.tick(); }, 250);       // a hidden tab draws nothing, but a call in it goes on

root.dataset.theme = localStorage.getItem('bmv.theme') || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
let ok = false; try { ok = Stage.start($('#stage')); } catch (e) { console.error(e); } if (!ok) root.classList.add('flat'); fit(); setLight();
try { W = await (await api('studio')).json(); await loadCalls(); staff(); go(); } catch (e) { view.innerHTML = `<section class="calls"><div class="quiet"><h1>The studio needs its server</h1><p class="soft">${esc(e.message)}</p></div></section>`; }
document.fonts?.ready.then(mark); requestAnimationFrame(frame); window.studio = { get feed() { return feed; }, get desk() { return desk; }, get rec() { return rec; }, cores, solo };
