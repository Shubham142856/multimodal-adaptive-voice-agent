/* The customers' page: one button, then the call. It uses the look and the light forms of the studio, and shows a customer
   three things: the words in large type, what is on record about the order, and how long an answer takes.

   ../?to=<id of an assistant> opens the page of that assistant; without it, the first one answers.
   What an assistant wanted to say and was not allowed to is shown in the studio, not here. */

import { Call, waitParts } from './call.js';
import { Recording } from './audio.js';
import { Feed, Mine } from './studio/feed.js';
import { Picture } from './studio/picture.js';
import { COL, Lights, ico, isDark, moment, printOf, room, shape, still } from './studio/lights.js';
import { Facts } from './studio/facts.js';
import { address, load, rows } from './receipt.js';

const $ = id => document.getElementById(id), body = document.body, bound = (x, a, b) => Math.min(b, Math.max(a, x));
const make = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const set = (e, v) => { if (e.textContent !== v) e.textContent = v; }, label = (e, sign, text) => { if (e.dataset.now !== text) { e.dataset.now = text; e.innerHTML = ico(sign); e.append(text); } };
const stamp = t => `${Math.floor(t / 60000)}:${String(Math.floor(t / 1000) % 60).padStart(2, '0')}`, secs = ms => (ms / 1000).toFixed(1) + '\u00a0s';

/* who answers; the sample call was recorded with this one */
const MAVA = { id: 'mava', name: 'Mava', business: 'the store', base: 'abby', col: 'blue', v: { f0: 215.1, rate: 4.7, hnr: 16, life: 4, warm: -.3, open: .6 } };
let setup = null, who = MAVA;         // setup is what this server can do; null when the page runs without one
let on = null;                        // the call on the screen: live, or a finished one that is looked at again
const lights = new Lights({ man: id => id === who.id ? who : null, v: m => m.v, call: () => on }), facts = new Facts($('facts'));

/* One form, two places. It flies from one to the other when the element that carries its id changes. */
function view(v) {
  body.dataset.view = v; const calling = v !== 'before';
  for (const [e, name, yes] of [['big', 'core', !calling], ['far', 'core', calling], ['caller', 'head', calling], ['stream', 'stream', calling]]) yes ? $(e).dataset[name] = name === 'core' ? who.id : '' : delete $(e).dataset[name];
  $('far').dataset.k = .34; shown = -1; lights.wire.ring = -2; scrollTo(0, 0);
}
function paintWho() {
  document.title = `Talk to ${who.name}`; set($('brand'), who.name); set($('name'), who.name); set($('business'), who.business);
  set($('title'), `Talk to ${who.name}`); set($('sub'), `${who.name} is the automated assistant of ${who.business}. Just speak, and interrupt whenever you like. You can ask for a person at any time.`);
  $('text').placeholder = 'You can also type'; $('text').setAttribute('aria-label', `Type to ${who.name}`); tint();
}
const tint = () => { $('light').innerHTML = ico(isDark() ? 'sun' : 'moon'); document.documentElement.style.setProperty('--call', COL[who.col][isDark() ? 0 : 1]); };

/* ── the words ─────────────────────────────────────────────────────────── */

let shown = -1, shownCall = null, words = [];
/* The largest size at which both sides of the exchange fit. */
function fit() { const box = $('words'); for (let s = bound(innerWidth * .046, 30, 62); ; s *= .9) { box.style.setProperty('--s', s + 'px'); if (s < 19 || box.scrollHeight <= box.clientHeight + 1) return; } }

function write() {
  const call = on.call, turn = call.latest, answer = call.turns.findLast(t => t.clauses.length), mava = $('mava'); shown = call.version; shownCall = call;
  set($('you'), call.partial || call.turns.findLast(t => t.text)?.text || ''); $('you').classList.toggle('live', !!call.partial);
  words = []; mava.replaceChildren();
  const show = answer && !call.partial && (answer === turn || !turn.text) ? answer : null;
  for (const c of show?.clauses || []) c.words.forEach((w, i) => {
    if (!w.w) return; const s = make('span', { className: 'w off', textContent: w.w }), look = /"(.*)"/.exec(shape(c.complete && on.clips.get(c.id), w.at, c.words[i + 1]?.at ?? c.ms, w.w)); if (look) s.style.cssText = look[1];
    mava.append(s, ' '); words.push({ s, c, at: w.at, cut: show.cut });
  });
  body.dataset.floor = call.floor; facts.show(call, innerWidth < 560 ? 6 : 8); fit(); light();
}
function light() {
  const T = on.clock(), done = new Map();
  for (const w of words) { if (!done.has(w.c)) done.set(w.c, on.call.played(w.c, T)); const said = done.get(w.c) > w.at; w.s.classList.toggle('off', !said); w.s.classList.toggle('gone', !said && T > w.cut); }
  facts.light(on.call, T);
  const t = on.call.turns.findLast(t => t.wait), wait = t?.wait, open = wait && wait.b === null && t.cut > T && !on.over; let say = '';
  if (open && T - wait.a > 300) say = secs(T - wait.a); else if (wait?.b > wait?.a) say = `Answered after ${secs(t.trace?.wait_ms ?? wait.b - wait.a)}`;
  set($('wait'), say); set($('state'), on.problem && on.call.state === 'Connected' ? on.problem : on.call.state);
}

/* ── one loop draws everything ─────────────────────────────────────────── */

function frame(now) {
  requestAnimationFrame(frame); if (document.hidden) { lights.last = now; return; }
  const dt = lights.tick(now);
  if (on) { on.tick(); if (on) { if (shown !== on.call.version || shownCall !== on.call) write(); else light(); } }
  lights.draw(dt);
}
setInterval(() => { if (document.hidden) on?.tick(); }, 250);          // a hidden tab draws nothing, but a call in it goes on

/* ── a live call ───────────────────────────────────────────────────────── */

class Live extends Mine {
  live = true;
  constructor() { super({ event: (_, e) => { if (e.type === 'call.key') this.key = e.key; else if (e.type === 'deaf') { this.problem = this.noMic; $('mute').hidden = true; $('text').focus(); } } }); this.assistant = who; }
  ended(rec, why) {
    on = null; rec.key = this.key; if (rec.log.some(e => e.type === 'play')) return review(rec);
    view('before'); set($('sorry'), why === 'Call ended' ? '' : why + '. Please try again.');
  }
}
async function ring(withMic) {
  $('start').disabled = $('typing').disabled = true; set($('sorry'), ''); const line = new Live(); set($('me'), 'You');
  $('mute').hidden = !withMic; $('mute').setAttribute('aria-pressed', false); label($('mute'), 'mic', 'Mute'); $('photo').disabled = false; label($('photo'), 'camera', 'Add a photo'); $('person').disabled = false; label($('person'), 'person', 'Talk to a person');
  on = line; view('call'); if (!withMic) $('text').focus();
  try { await line.open(withMic, { assistant: who.id, ...(proof && { who: proof }) }); } finally { $('start').disabled = $('typing').disabled = false; }
}

/* ── a finished call: the same picture, moved by hand ──────────────────── */

class Replay extends Feed(class { }) {
  T = 0; playing_ = false; clock = () => this.T; assistant = who;
  constructor(rec) {
    super(); this.rec = rec; this.d = rec.end; this.log = [...rec.log].sort((a, b) => a.t - b.t); this.callerPic = Picture.of(rec.caller.pcm, rec.caller.rate, rec.caller.from);
    for (const [id, c] of rec.clips) this.clips.set(id, Picture.of(c.pcm, c.rate));
    this.sound = { d: rec.end, caller: this.callerPic, clips: this.clips, plays: this.log.filter(e => e.type === 'play' && this.clips.has(e.clause_id)) }; this.seek(0);
  }
  seek(t) {
    t = bound(t, 0, this.d); if (!this.call || t < this.T) { this.call = new Call(this.rec.caller.track); this.next = 0; } this.T = t;
    while (this.next < this.log.length && this.log[this.next].t <= t) { const e = this.log[this.next++]; this.call.apply(e); if (e.type === 'agent.audio') { const clip = this.rec.clips.get(e.clause_id); if (clip) { this.call.sound(e.clause_id, clip.env); this.call.clauses.get(e.clause_id).complete = true; } } }
  }
  play() { if (this.T >= this.d - 50) this.seek(0); this.rec.play(this.T); this.playing_ = true; }
  pause() { this.rec.stop(); this.playing_ = false; }
  tick() { if (this.playing_) { this.seek(this.rec.now()); if (this.T >= this.d) this.pause(); } player(this); }
}
let drawn = '';
function player(r) {
  const p = $('print'), k = r.T / r.d, key = [Math.round(k * p.clientWidth / 4), p.clientWidth, isDark()].join(); label($('play'), r.playing_ ? 'pause' : 'play', r.playing_ ? 'Pause' : 'Play'); set($('clock'), `${stamp(r.T)} of ${stamp(r.d)}`);
  p.lastElementChild.style.transform = `translateX(${k * p.clientWidth}px)`; if (drawn === key) return; drawn = key;
  printOf(p.firstElementChild, f => moment(r.sound, f, lights.tmp), k, 9, 4, who.col); p.setAttribute('aria-valuemax', Math.round(r.d / 1000)); p.setAttribute('aria-valuenow', Math.round(r.T / 1000)); p.setAttribute('aria-valuetext', stamp(r.T));
}
/* move to a place, and go on playing if it was playing */
function jump(t) { const r = on, was = r.playing_; r.pause(); r.seek(t); if (was) r.play(); }

function review(rec, play) {
  drawn = ''; on = new Replay(rec); if (!play) on.seek(rec.end); view('after');
  const whole = new Call(); for (const e of on.log) whole.apply(e); const list = whole.turns.filter(t => t.text || t.clauses.some(c => c.text || c.person));
  const waits = list.filter(t => t.trace).map(t => t.trace.wait_ms).sort((a, b) => a - b), n = waits.length, mid = n && (waits[n - 1 >> 1] + waits[n >> 1]) / 2;
  set($('after-title'), n ? `${who.name} usually answered after ${(mid / 1000).toFixed(1)} seconds` : 'The call, as text');
  $('exchanges').replaceChildren(...list.map(t => {
    const start = t.wait?.a ?? on.log.find(e => e.type === 'play' && whole.clauses.get(e.clause_id)?.turn === t.id)?.t ?? 0, at = make('button', { className: 'at num', type: 'button', textContent: stamp(start) }), said = make('div'), wait = make('div', { className: 'took' });
    at.onclick = () => { jump(Math.max(0, start - 2500)); scrollTo({ top: 0, behavior: still ? 'instant' : 'smooth' }); }; at.setAttribute('aria-label', `Go to ${stamp(start)}`);
    if (t.text) said.append(make('p', { className: 'asked', textContent: t.text }));
    const text = t.clauses.map(c => c.text || (c.person ? 'A colleague talked here.' : '')).filter(Boolean).join(' '); if (text) said.append(make('p', { textContent: text + (t.cut < Infinity ? ' (interrupted)' : '') }));
    if (t.trace) { const p = waitParts(t.trace.stages), most = Math.max(...p.map(x => x[1])); wait.append(make('b', { textContent: secs(t.trace.wait_ms) }), make('div', { className: 'parts', ariaHidden: 'true' }, ...p.filter(x => x[1] >= 20).map(x => { const i = make('i', { className: x[1] === most ? 'longest' : '' }); i.style.flex = x[1]; return i; })), make('span', { className: 'small', textContent: `mostly ${p.find(x => x[1] === most)[0]}` })); }
    return make('li', {}, at, said, wait);
  }));
  if (play) on.play();
  $('receipt').hidden = true; if (rec.key) load(rec.key).then(r => { if (!r || on?.rec !== rec) return; $('receipt-rows').replaceChildren(...rows(r)); label($('copy'), 'link', 'Copy the link'); $('receipt').hidden = false; }).catch(() => { });
}

/* A photo is drawn anew before it leaves this device: smaller, and without the place where it was taken. */
async function photo(file) {
  const b = $('photo'), call = on, say = (sign, text, free) => { if (on !== call) return; label(b, sign, text); b.disabled = !free; }; say('camera', 'Sending');
  try {
    const img = await createImageBitmap(file, { imageOrientation: 'from-image' }), k = Math.min(1, 1600 / Math.max(img.width, img.height)), c = Object.assign(document.createElement('canvas'), { width: Math.round(img.width * k), height: Math.round(img.height * k) });
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); const blob = await new Promise(r => c.toBlob(r, 'image/jpeg', .85));
    const r = await fetch('api/photo', { method: 'POST', body: blob, headers: { 'X-Call-Key': call.key } }); if (r.status === 429) return say('check', 'No more photos'); if (!r.ok) throw 0;
    say('check', 'Photo sent', true); setTimeout(() => say('camera', 'Add another', true), 2500);
  } catch { say('camera', 'Try another photo', true); }
}

/* ── buttons ───────────────────────────────────────────────────────────── */

$('send').innerHTML = ico('send');
$('start').onclick = () => ring(!setup?.typing_only); $('typing').onclick = () => ring(false);
$('sample').onclick = async () => { $('sample').disabled = true; try { const rec = await Recording.fromFile('sample-call.json'); Object.assign(who = { ...MAVA }); paintWho(); set($('me'), 'Caller'); review(rec, true); } catch { set($('sorry'), 'The sample call could not be loaded.'); } finally { $('sample').disabled = false; } };
$('again').onclick = () => { on?.pause(); on = null; who = setup?.assistant || MAVA; paintWho(); view('before'); };
$('end').onclick = () => on?.hangUp();
$('mute').onclick = () => { const m = on.mic.muted = !on.mic.muted; $('mute').setAttribute('aria-pressed', m); label($('mute'), m ? 'off' : 'mic', m ? 'Unmute' : 'Mute'); };
$('person').onclick = () => { on?.send('person.wanted'); $('person').disabled = true; label($('person'), 'check', 'A colleague knows'); };
$('photo').onclick = () => $('file').click(); $('file').onchange = () => { const f = $('file').files[0]; $('file').value = ''; if (f && on?.live) photo(f); };
$('copy').onclick = async () => { const a = address(on.rec.key); try { await navigator.clipboard.writeText(a); label($('copy'), 'check', 'Copied'); setTimeout(() => label($('copy'), 'link', 'Copy the link'), 2500); } catch { open(a, '_blank', 'noopener'); } };
$('type').onsubmit = e => { e.preventDefault(); const text = $('text').value.trim(); if (text && on?.live) { on.send('caller.typed', { text }); $('text').value = ''; } };
$('play').onclick = () => on.playing_ ? on.pause() : on.play();
$('light').onclick = () => { room.turn(); tint(); };
{
  const p = $('print'); let was = false; const to = e => { const b = p.getBoundingClientRect(); on.seek(bound((e.clientX - b.left) / b.width, 0, 1) * on.d); };
  p.onpointerdown = e => { p.setPointerCapture(e.pointerId); was = on.playing_; on.pause(); to(e); p.onpointermove = to; }; p.onpointerup = p.onpointercancel = () => { p.onpointermove = null; if (was) on.play(); was = false; };
  p.onkeydown = e => { const k = { ArrowRight: 2000, ArrowLeft: -2000 }[e.key]; if (k) { e.preventDefault(); jump(on.T + k); } };
}
addEventListener('resize', () => { lights.fit(); shown = -1; drawn = ''; });

/* ── what can this server do? ──────────────────────────────────────────── */

const to = new URLSearchParams(location.search).get('to') || '', proof = new URLSearchParams(location.hash.slice(1)).get('who') || '';
if (proof) history.replaceState(null, '', location.pathname + location.search);          // it opens somebody's orders, so it does not stay in the address
try { const r = await fetch('api/setup?to=' + encodeURIComponent(to), proof ? { headers: { 'X-Who': proof } } : {}); if (r.ok) setup = await r.json(); } catch { }
if (setup) { who = setup.assistant; $('sample').hidden = who.id !== 'mava'; }
room.start(); lights.start($('stage')); paintWho();
const orders = setup?.orders || []; $('own').hidden = !orders.length; $('orders').replaceChildren(...orders.map(o => make('li', {}, make('b', { textContent: o.order_id }), make('span', { textContent: o.note }))));
if (!setup) { $('start').hidden = $('typing').hidden = true; $('sample').className = 'btn main'; set($('notice'), 'This page is running without its server, so it can only play the sample call.'); }
else { if (setup.cannot) { $('start').disabled = $('typing').disabled = true; set($('sorry'), 'Calls are not possible at the moment. Please try again later.'); } if (setup.typing_only) $('typing').hidden = true; if (setup.records) set($('notice'), 'The call is recorded, so that the team can check what was said.'); }
if (setup?.typing_only) set($('start'), 'Start the call and type');
view('before'); document.fonts?.ready.then(() => { shown = -1; }); requestAnimationFrame(frame);
window.mava = { get on() { return on; }, get call() { return on?.call; }, get T() { return on?.clock() ?? 0; }, lights };
