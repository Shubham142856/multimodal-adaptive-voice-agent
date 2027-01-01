import { Call, clamp, loudness as levelOf } from './call.js';
import { Tape } from './tape.js';
import { Mic, Recording, Speaker } from './audio.js';

const $ = id => document.getElementById(id), body = document.body;
const make = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const set = (e, v) => { if (e.textContent !== v) e.textContent = v; };
const stamp = t => `${Math.floor(t / 60000)}:${String(Math.floor(t / 1000) % 60).padStart(2, '0')}`;
const day = v => /^\d{4}-\d\d-\d\d/.test(v) ? new Date(v.slice(0, 10) + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'long' }) : v;

const tape = new Tape($('tape')), idle = new Call();
let setup = null;        // what this server can do; null when the page runs without one
let call = idle, T = 0, live = null, replay = null;
const view = v => { body.dataset.view = v; shown = -1; };

/* ── the words ─────────────────────────────────────────────────────────── */

const FACTS = {
  order_id: ['Order'], item: ['Item'], total: ['Price', v => '$' + Number(v).toFixed(2)], payment: ['Your payment', v => ({ captured: 'received' })[v] || v],
  order_payment_flag: ['The order says'], status: ['Delivery', v => v.replace('_', ' ')], delivered_on: ['Delivered', day], arrives_on: ['Arrives', day],
  refund: ['Refund', v => ({ waiting: 'waiting for approval', succeeded: 'paid back', refused: 'declined', unknown: 'checking', executing: 'checking', none: 'none' })[v] || v],
};
let shown = -1, shownCall = null, words = [], boxes = {};

/* The largest size at which the text still fits the space that belongs to it. */
function fit(el, room) {
  const top = clamp(innerWidth * .052, 30, 78);
  for (let s = top; ; s *= .88) { el.style.fontSize = s + 'px'; if (s < 21 || el.offsetHeight <= room) return; }
}

function write() {
  shown = call.version; shownCall = call; body.dataset.floor = call.floor;
  const turn = call.latest, mava = $('mava'), you = $('you'), h = tape.h, agentTurn = [...call.turns].reverse().find(t => t.clauses.length);
  const asked = call.partial || [...call.turns].reverse().find(t => t.text)?.text;
  if (body.dataset.view !== 'before') {
    you.classList.toggle('live', !!call.partial);
    set(you, asked || (call.problem ? '' : ' ')); if (call.problem) set(you, call.problem);
  }
  const room = share => h * share - tape.hill - 50 - document.querySelector('header').offsetHeight;     // between the top line and the hill
  fit(you, room(.62));
  you.style.setProperty('--shrink', clamp(room(.38) / Math.max(1, you.offsetHeight), Math.min(1, 17 / parseFloat(you.style.fontSize)), 1));

  words = []; mava.replaceChildren();
  const show = agentTurn && (agentTurn === turn || !turn.text || !turn.clauses.length) ? agentTurn : null;
  for (const c of show?.clauses || []) {
    for (const w of c.words) {
      const claim = c.claims.find(a => w.ch + w.w.length > a.start && w.ch < a.end && a.fact), s = make('span', { textContent: w.w });
      if (claim) s.dataset.fact = claim.fact;
      if (w.w) mava.append(s, ' '); words.push({ s, c, at: w.at, fact: claim?.fact, cut: show.cut });
    }
    if (c.draft) mava.append(make('s', { textContent: c.draft }), make('small', { textContent: 'Written, but not said. Nothing on record proves it.' }));
  }
  const facts = $('facts'), want = Object.keys(FACTS).filter(f => call.facts.has(f)).slice(0, innerWidth < 560 ? 6 : 8);
  for (const f of Object.keys(boxes)) if (!want.includes(f)) { boxes[f].box.remove(); delete boxes[f]; }
  want.forEach((f, i) => {
    const b = boxes[f] ??= (() => { const dd = make('dd'), box = make('div', {}, make('dt', { textContent: FACTS[f][0] }), dd); return { box, dd }; })();
    const v = call.facts.get(f); b.id = v.id; set(b.dd, String((FACTS[f][1] || String)(v.value))); if (facts.children[i] !== b.box) facts.insertBefore(b.box, facts.children[i] || null);
  });
  fit(mava, h * .62 - tape.hill - facts.offsetHeight - 78);
}

function light() {
  const done = new Map(), now = new Set();
  for (const w of words) {
    if (!done.has(w.c)) done.set(w.c, call.played(w.c, T));
    const said = done.get(w.c) > w.at; w.s.classList.toggle('said', said); w.s.classList.toggle('cut', !said && T > w.cut);
    if (said && w.fact && done.get(w.c) < w.at + 1900) now.add(w.fact);
  }
  for (const b of Object.values(boxes)) b.box.classList.toggle('hit', now.has(b.id));
}

/* ── one loop draws everything ─────────────────────────────────────────── */

function frame(clock) {
  requestAnimationFrame(frame);
  if (live) live.tick();
  if (replay) replay.tick();
  tape.size();
  const before = body.dataset.view === 'before', base = tape.settle(before ? 'caller' : call.floor, clock, before ? tape.h - $('orders').offsetHeight - (innerWidth < 560 ? 40 : 60) : undefined);
  document.querySelector('.you').style.transform = `translateY(${Math.round((base - (before ? 34 : tape.hill + 42)) * 2) / 2}px)`;
  document.querySelector('.mava').style.transform = `translateY(${Math.round((base + tape.hill + 30) * 2) / 2}px)`;
  if (shown !== call.version || shownCall !== call) write();
  light(); tape.draw(call, T);
  set($('state'), before ? 'Not on a call' : call.state);
}

/* ── a live call ───────────────────────────────────────────────────────── */

class Live {
  constructor() { this.t0 = performance.now(); this.clock = () => performance.now() - this.t0; this.log = []; }

  async start(withMic) {
    this.speaker = new Speaker(this.clock); this.mic = new Mic(this.clock, pcm => this.ws?.readyState === 1 && this.ws.send(pcm.buffer));
    this.call = call = new Call(this.mic.track); call.state = 'Connecting'; T = 0; view('call');
    if (withMic) try { await this.mic.open(); } catch (e) { this.deaf(e); }
    const ws = this.ws = new WebSocket(new URL('ws/call', location.href.replace(/^http/, 'ws'))); ws.binaryType = 'arraybuffer';
    ws.onopen = () => this.send('call.start', { hears: $('hears')?.value, thinks: $('thinks')?.value, speaks: $('speaks')?.value });
    ws.onmessage = m => typeof m.data === 'string' ? this.event(JSON.parse(m.data)) : this.sound(new Uint8Array(m.data));
    ws.onclose = () => this.finish(this.why || (this.ending ? 'Call ended' : 'The connection dropped'));
    this.reports = setInterval(() => { this.speaker.advance(e => this.keep(e)); this.tell(); }, 100);
  }
  deaf(e) {
    call.problem = e.name === 'NotAllowedError' ? 'The browser blocked the microphone. You can type instead.' : 'No microphone found. You can type instead.';
    $('mute').hidden = true; call.version++; $('text').focus();
  }
  send(type, fields = {}) { if (this.ws?.readyState === 1) this.ws.send(JSON.stringify({ type, ...fields })); }
  keep(e) { this.log.push(e); this.call.apply(e); }
  event(e) {
    e.server_t = e.t; e.t = this.clock();
    if (e.type === 'agent.hold') this.speaker.hold();
    if (e.type === 'agent.release') this.speaker.release();
    if (e.type === 'agent.cancel') { this.speaker.advance(x => this.keep(x)); this.speaker.cancel(); }
    if (e.type === 'caller.speaking' || e.type === 'caller.final') this.call.problem = '';
    if (e.type === 'session.ended') { this.why = e.reason; return; }             // kept once, when the sound has stopped too
    this.keep(e);
  }
  /* first byte: length of the clause id; then the id, then 16 bit samples at 24 kHz */
  sound(b) {
    const n = b[0], id = new TextDecoder().decode(b.subarray(1, 1 + n)), pcm = new Int16Array(b.slice(1 + n).buffer), c = this.call.clauses.get(id);
    if (!c) return; this.speaker.push(id, c.turn, pcm);
    const step = 768, env = []; for (let i = 0; i < pcm.length; i += step) env.push(levelOf(pcm, i, Math.min(pcm.length, i + step)));
    this.call.sound(id, env); this.call.version++;
  }
  tell() { const r = this.speaker.report; if (r && (r.turn_id !== this.told?.turn_id || r.played_ms !== this.told.played_ms)) { this.told = r; this.send('playback', r); } }
  tick() { T = this.clock(); this.speaker.advance(e => this.keep(e)); }
  finish(why) {
    if (this.over) return; this.over = true; clearInterval(this.reports); this.speaker.advance(e => this.keep(e)); this.mic.close();
    this.keep({ type: 'session.ended', t: this.clock(), reason: why }); call.state = why; live = null; $('mute').hidden = false;
    const rec = Recording.fromLive(this.log, this.mic, this.speaker); this.speaker.close();
    if (this.log.some(e => e.type === 'play')) review(rec, why); else { call = idle; view('before'); set($('you'), why === 'Call ended' ? 'Ask Mava about one of these orders.' : why + '. Please try again.'); }
  }
}

/* ── a finished call: the same picture, moved by hand ──────────────────── */

class Replay {
  constructor(rec, title) { this.rec = rec; this.title = title; this.playing = false; this.seek(0); }
  seek(t) {
    T = clamp(t, 0, this.rec.end);
    if (!this.call || T < this.at) { this.call = new Call(this.rec.caller.track); this.next = 0; this.log = [...this.rec.log].sort((a, b) => a.t - b.t); }
    while (this.next < this.log.length && this.log[this.next].t <= T) {
      const e = this.log[this.next++]; this.call.apply(e);
      if (e.type === 'agent.audio') { const clip = this.rec.clips.get(e.clause_id); if (clip) this.call.sound(e.clause_id, clip.env); }
    }
    this.at = T; call = this.call;
  }
  play() { if (T >= this.rec.end - 50) this.seek(0); this.rec.play(T); this.playing = true; }
  pause() { this.rec.stop(); this.playing = false; }
  tick() {
    if (this.playing) { this.seek(this.rec.now()); if (T >= this.rec.end) this.pause(); }
    $('seek').value = T; $('seek').style.setProperty('--p', 100 * T / this.rec.end + '%'); set($('clock'), stamp(T));
    set($('play'), this.playing ? 'Pause' : T >= this.rec.end - 50 ? 'Play again' : T ? 'Continue' : 'Play it back');
  }
}

const STAGES = [['noticing you had finished', ['turn_ended']], ['writing down your words', ['stt_final']], ['composing and checking the answer', ['llm_first_token', 'clause_ready', 'gate_passed']], ['the voice', ['tts_first_audio', 'playback_started']]];
/* Work that ran while another part was still going cost the caller nothing, so it counts as zero. */
function parts(stages) {
  const order = STAGES.flatMap(s => s[1]), cost = {}; let at = 0, reached = 0;
  for (const m of order) if (m in stages) { at += stages[m]; cost[m] = Math.max(0, at - reached); reached = Math.max(reached, at); }
  return STAGES.map(([name, marks]) => [name, marks.reduce((s, m) => s + (cost[m] || 0), 0)]).filter(p => p[1] >= 20);
}

function review(rec, title, autoplay) {
  replay = new Replay(rec, title); $('seek').max = rec.end; if (!autoplay) replay.seek(rec.end); view('after');
  const whole = new Call(); for (const e of [...rec.log].sort((a, b) => a.t - b.t)) whole.apply(e);
  const list = whole.turns.filter(t => t.text || t.clauses.length), waits = list.filter(t => t.trace).map(t => t.trace.wait_ms).sort((a, b) => a - b), stopped = [...whole.clauses.values()].filter(c => c.draft).length;
  const mid = waits.length ? (waits[(waits.length - 1) >> 1] + waits[waits.length >> 1]) / 2000 : 0;
  set($('after-title'), (waits.length ? `Mava usually answered after ${mid.toFixed(1)} seconds` : 'The call, as text') + (stopped ? ` and held back ${stopped > 1 ? stopped : 'one'} of its own sentences.` : '.'));
  $('exchanges').replaceChildren(...list.map(t => {
    const start = t.wait?.a ?? rec.log.find(e => e.type === 'play' && whole.clauses.get(e.clause_id)?.turn === t.id)?.t ?? 0;
    const at = make('button', { className: 'at', textContent: stamp(start) }); at.onclick = () => { const on = replay.playing; replay.pause(); replay.seek(Math.max(0, start - 2500)); if (on) replay.play(); scrollTo({ top: 0, behavior: 'smooth' }); };
    const words = make('div'), wait = make('div', { className: 'wait' });
    if (t.text) words.append(make('p', { className: 'asked', textContent: t.text }));
    for (const c of t.clauses) if (c.draft) words.append(make('s', { textContent: c.draft }));
    words.append(make('p', { className: 'said', textContent: t.clauses.map(c => c.text).filter(Boolean).join(' ') + (t.cut < Infinity && t.clauses.length ? ' (interrupted)' : '') }));
    if (t.trace) {
      const p = parts(t.trace.stages), most = Math.max(...p.map(x => x[1]));
      wait.append(make('b', { textContent: (t.trace.wait_ms / 1000).toFixed(1) + ' s' }), make('div', { className: 'parts' }, ...p.map(([, ms]) => { const i = make('i', { className: ms === most ? 'longest' : '' }); i.style.flex = ms; return i; })),
        make('p', { textContent: 'Most of it was ' + p.find(x => x[1] === most)[0] + `, ${(most / 1000).toFixed(1)}\u00a0s.` }));
    }
    return make('li', {}, at, words, wait);
  }));
  $('after').hidden = false; if (autoplay) replay.play();
}

/* ── buttons ───────────────────────────────────────────────────────────── */

const reset = () => { replay?.pause(); replay = null; call = idle; T = 0; $('after').hidden = true; view('before'); set($('you'), 'Ask Mava about one of these orders.'); };
$('start').onclick = async () => { $('start').disabled = true; live = new Live(); try { await live.start(!setup?.typing_only); } finally { $('start').disabled = false; } };
$('sample').onclick = async () => { $('sample').disabled = true; try { review(await Recording.fromFile('sample-call.json'), 'Sample call', true); } finally { $('sample').disabled = false; } };
$('end').onclick = () => { if (!live) return; live.ending = true; live.send('session.end'); const l = live; setTimeout(() => l.finish('Call ended'), 400); };
$('mute').onclick = () => { const m = live.mic.muted = !live.mic.muted; $('mute').setAttribute('aria-pressed', m); set($('mute'), m ? 'Unmute' : 'Mute'); };
$('person').onclick = () => live?.send('person.wanted');
$('type').onsubmit = e => { e.preventDefault(); const text = $('text').value.trim(); if (text && live) { live.send('caller.typed', { text }); $('text').value = ''; } };
$('play').onclick = () => replay.playing ? replay.pause() : replay.play();
$('seek').oninput = e => { const on = replay.playing; replay.pause(); replay.seek(+e.target.value); if (on) replay.play(); };
$('again').onclick = reset;
addEventListener('resize', () => { shown = -1; });

/* ── what can this server do? ──────────────────────────────────────────── */

const ORDERS = [
  { order_id: 'A81', note: 'Headphones. Your payment went through, but the order says unpaid.' },
  { order_id: 'B207', note: 'Desk lamp. On its way to you.' },
  { order_id: 'E14', note: 'Kettle. Delivered too long ago for a refund.' },
];
function pick(id, list, chosen) {
  const s = make('select', { id }, ...list.map(o => make('option', { value: o.id, textContent: o.ready ? o.label : `${o.label} (${o.missing})`, disabled: !o.ready })));
  s.value = chosen; s.onchange = () => localStorage.setItem('mava.' + id, s.value); return s;
}
async function begin() {
  try { const r = await fetch('api/setup'); if (r.ok) setup = await r.json(); } catch { }
  $('orders').replaceChildren(...(setup?.orders || ORDERS).map(o => make('li', {}, make('b', { textContent: o.order_id }), make('span', { textContent: o.note }))));
  if (!setup) { $('start').hidden = true; $('sample').className = 'main'; set($('choices'), 'This page is running without its server, so it can only play the sample call.'); }
  else {
    const old = id => { const v = localStorage.getItem('mava.' + id), list = setup[id]; return list.some(o => o.id === v && o.ready) ? v : setup.defaults[id]; };
    $('choices').replaceChildren('Mava hears with ', pick('hears', setup.hears, old('hears')), ', thinks with ', pick('thinks', setup.thinks, old('thinks')), ' and speaks with ', pick('speaks', setup.speaks, old('speaks')), '. Refunds are decided on the ', make('a', { href: 'staff', target: 'mava-staff', textContent: 'staff page' }), '.');
    if (setup.cannot) { $('start').disabled = true; set($('you'), setup.cannot + ' Choose what is missing below.'); }
  }
  await document.fonts.ready; tape.size(); view('before'); requestAnimationFrame(frame);
}
begin();
window.mava = { get call() { return call; }, get T() { return T; }, get replay() { return replay; }, get live() { return live; } };
