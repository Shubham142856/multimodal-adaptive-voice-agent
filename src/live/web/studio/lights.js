/* What the studio and the customers' page draw with: colours, signs, the light forms, and the picture of a sound.

   stage.js puts points of light on the screen. This decides where they stand and how they move: each assistant has a
   form made from the measurements of its voice, and sound that is being spoken is the only thing that moves it.
   stage.js and people.js have to be loaded before, as ordinary scripts. */

const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)], root = document.documentElement;
export const still = matchMedia('(prefers-reduced-motion:reduce)').matches, PLAIN = { pitch: 0, pace: 1, warm: 0, breath: 0 };
const I = { flag: '<path d="M6 21V4M6 5h12l-3 4 3 4H6"/>', camera: '<path d="M4 8.500h3.500L9 6h6l1.500 2.500H20v10H4z"/><circle cx="12" cy="13" r="3"/>', link: '<path d="M10 14a4 4 0 0 0 5.700 0l3-3a4 4 0 0 0-5.700-5.700l-1 1M14 10a4 4 0 0 0-5.700 0l-3 3a4 4 0 0 0 5.700 5.700l1-1"/>', play: '<path d="M8 5.500v13l10.500-6.500z" fill="currentColor"/>', stop: '<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor"/>', pause: '<path d="M9 6v12M15 6v12" stroke-width="3"/>', plus: '<path d="M12 5v14M5 12h14"/>', back: '<path d="M15 5l-7 7 7 7"/>', send: '<path d="M12 19V5M6 11l6-6 6 6"/>', mic: '<rect x="9" y="3.500" width="6" height="11" rx="3"/><path d="M5.500 11.500a6.500 6.500 0 0013 0M12 18v3"/>', off: '<path d="M9 9v2.500a3 3 0 005 2.200M15 10V6.500a3 3 0 00-5.700-1.300M5.500 11.500a6.500 6.500 0 0010.500 5M18.500 11.500a6.500 6.500 0 01-.500 2.500M12 18v3M4 4l16 16"/>', ear: '<path d="M4 14v-2a8 8 0 0116 0v2"/><rect x="3" y="13.500" width="4.500" height="6.500" rx="2"/><rect x="16.500" y="13.500" width="4.500" height="6.500" rx="2"/>', phone: '<path d="M6.500 4h3l1.500 4-2 1.500a11 11 0 005.500 5.500l1.500-2 4 1.500v3a2 2 0 01-2.200 2A16 16 0 014.500 6.200 2 2 0 016.500 4z"/>', check: '<path d="M5 12.500l4.500 4.500L19 7.500"/>', search: '<circle cx="11" cy="11" r="6"/><path d="M15.500 15.500L20 20"/>', shield: '<path d="M12 3.500l7 2.500v5.500c0 4.500-3 7.500-7 9-4-1.500-7-4.500-7-9V6z"/><path d="M9.500 9.500l5 5M14.500 9.500l-5 5"/>', clock: '<circle cx="12" cy="12" r="8"/><path d="M12 7.500V12l3 2"/>', person: '<circle cx="12" cy="8.500" r="3.800"/><path d="M4.500 20a7.500 7.500 0 0115 0"/>', chart: '<path d="M5 20V11M12 20V4M19 20v-6" stroke-width="3"/>', down: '<path d="M12 4v11M7 10.500l5 5 5-5M5 20h14"/>', table: '<path d="M4 6h16M4 12h16M4 18h16M10 6v12"/>', sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.600 5.600L7 7M17 17l1.400 1.400M5.600 18.400L7 17M17 7l1.400-1.400"/>', moon: '<path d="M19.500 14.500A8 8 0 019.500 4.500a8 8 0 1010 10z"/>' };
export const ico = n => `<svg viewBox="0 0 24 24" aria-hidden="true">${I[n]}</svg>`;

/* ── one colour for the dark room, one for the light ── */
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
export const isDark = () => root.dataset.theme !== 'light', tone = c => rgb(c[isDark() ? 0 : 1]);
export const COL = { blue: ['#5c9dff', '#2358cf'], sea: ['#35d9a4', '#0a7f63'], rose: ['#ff8fae', '#c23062'], ice: ['#c7d8ff', '#48608f'], gold: ['#ffd06b', '#a36a00'], sky: ['#55d3ff', '#0b7ba8'] }, CALLER = ['#ffa95c', '#c05a00'];
const WEAVE = { abby: 0, joan: 1, edith: 2, otto: 3, reva: 2, hugh: 3, nell: 0, ila: 0, arun: 1 };
/* The choice of room is shared by both pages. */
export const room = {
  start() { root.dataset.theme = localStorage.getItem('bmv.theme') || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'); },
  turn() { root.dataset.theme = isDark() ? 'light' : 'dark'; localStorage.setItem('bmv.theme', root.dataset.theme); },
};

/* ── the forms ──
   Elements say where: data-core="id of an assistant", data-head for the caller, data-stream for the sound between them.
   host   man(id) an assistant, v(assistant) the measurements of its voice, call() the call on the screen or null,
          hear(id, bands) optional: how loud it is right now outside a call */
export class Lights {
  cores = {}; person = { form: 0, loud: 0 }; tmp = new Float32Array(14); T = 0;
  wire = { a: new Float32Array(32), b: new Float32Array(32), g: new Float32Array(4), acc: 0, ring: -2, since: 0 };

  constructor(host) { this.host = host; this.ratio = Math.min(2, devicePixelRatio || 1); this.last = this.heavy = 0; }
  start(canvas) { let ok = false; try { ok = Stage.start(canvas); } catch (e) { console.error(e); } if (!ok) root.classList.add('flat'); this.fit(); }
  fit() { Stage.size(innerWidth, innerHeight, this.ratio); }
  /* seconds since the last picture */
  tick(now) { const raw = (now - this.last) / 1000; this.last = now; this.heavy = raw > .026 && raw < .3 ? this.heavy + 1 : Math.max(0, this.heavy - 1); const dt = clamp(raw, 0, .05); if (!still) this.T += dt; return dt; }
  draw(dt) {
    if (!Stage.ok) return; const list = []; this.cores_(dt, list); this.wire_(dt, list); Stage.draw(list, this.T, isDark() ? 1 : 0);
    if (this.heavy > 45 && this.ratio > 1) { this.ratio = Math.max(1, this.ratio - .5); this.fit(); this.heavy = 0; }        // a slow computer gets fewer pixels, not fewer pictures
  }

  look(m) {
      const v = this.host.v(m), c = m.c || PLAIN, up = Math.log2(v.f0 * 2 ** (c.pitch / 12) / 150); return { kind: WEAVE[m.base] || 0, lobes: Math.round(clamp(2 + (v.rate - 4.8) * 3.2, 2, 6)), depth: .045 + v.life * .017, fuzz: clamp((12.5 - v.hnr) / 14, 0, .4) + c.breath * .95, pitch: up, warm: c.warm, twist: v.open * 1.4 + 1, size: 1 - .17 * up + c.warm * .05, spin: .16 * c.pace ** 3 }; }
  cores_(dt, list) {
    const { cores, tmp: B, host } = this;
    const seen = new Set(), k = 1 - Math.exp(-dt * 16), slow = 1 - Math.exp(-dt * 7), live = host.call();
    for (const el of $$('[data-core]')) {
      const id = el.dataset.core, m = host.man(id); if (!m) continue; const b = el.getBoundingClientRect(), R = Math.min(b.width, b.height) * (+el.dataset.k || .35), x = b.left + b.width / 2, y = b.top + b.height / 2;
      const o = cores[id] ??= { form: 0, delay: still ? 0 : (+el.dataset.i || 0) * .09, turn: seen.size * 1.3, bands: new Float32Array(14), loud: 0, dx: 0, dy: 0, dr: 0, vx: 0, vy: 0, vr: 0, touch: 0, kick: 0 }; seen.add(id);
      if (o.el !== el) { if (o.el && o.x != null && o.form > .4 && !still) { o.dx = o.x - x; o.dy = o.y - y; o.dr = Math.log(Math.max(8, o.R) / R); } o.el = el; }
      for (const [p, v] of [['dx', 'vx'], ['dy', 'vy'], ['dr', 'vr']]) for (let s = 0; s < 2; s++) { o[v] += (-90 * o[p] - 18 * o[v]) * dt / 2; o[p] += o[v] * dt / 2; }
      o.x = x + o.dx; o.y = y + o.dy; o.R = R * Math.exp(o.dr); const L = this.look(m); o.L ||= { ...L }; if (o.L.kind !== L.kind) { o.form = Math.min(o.form, .42); o.L.kind = L.kind; } for (const q in L) if (q !== 'kind') o.L[q] = lerp(o.L[q], L[q], slow);
      if (o.delay > 0) o.delay -= dt; else o.form = still ? 1 : Math.min(1, o.form + dt / 1.5);
      B.fill(0); const loud = host.hear?.(id, B) ?? (live?.assistant.id === id ? live.feel('agent', B) : 0);
      for (let i = 0; i < 14; i++) o.bands[i] = lerp(o.bands[i], still ? 0 : B[i], B[i] > o.bands[i] ? k : k * .6); o.loud = lerp(o.loud, loud, k); o.touch = lerp(o.touch, el.matches(':hover,:hover *') || el.parentElement.matches(':hover') ? 1 : 0, slow); o.kick *= Math.exp(-dt * 2.2); if (!still) o.turn += dt * (o.L.spin + o.kick);
      list.push(coreOf(o, m));
    }
    for (const id in cores) if (!seen.has(id)) { const o = cores[id], m = host.man(id); o.el = null; o.form -= dt / .42; if (o.form <= 0 || !m) { delete cores[id]; continue; } list.push(coreOf(o, m)); }
  }
  wire_(dt, list) {
    const { person, wire, cores } = this;
    const h = $('[data-head]'), s = $('[data-stream]'), f = this.host.call(); if (!h || !f) { person.form = 0; return; }
    const k = 1 - Math.exp(-dt * 16), lc = f.feel('caller'), lb = f.feel('agent'); person.loud = lerp(person.loud, lc, k); person.form = still ? 1 : Math.min(1, person.form + dt / 1.3);
    for (wire.acc += dt; wire.acc > 1 / 30; wire.acc -= 1 / 30) { wire.a.copyWithin(1, 0); wire.b.copyWithin(1, 0); wire.a[0] = still ? 0 : lc; wire.b[0] = still ? 0 : lb; }
    let ring = f.ring(); wire.since += dt; if (ring !== wire.ring && wire.ring > 0 && wire.ring < 3 && wire.since < .18) ring = wire.ring;      // a check takes milliseconds; the eye needs longer
    if (ring !== wire.ring) { wire.ring = ring; wire.since = 0; $$('.gate').forEach((g, i) => g.classList.toggle('on', i === ring)); } for (let i = 0; i < 4; i++) wire.g[i] = lerp(wire.g[i], i === ring ? 1 : 0, 1 - Math.exp(-dt * 10));
    const b = h.getBoundingClientRect(), r = Math.min(b.width / 2.15, b.height / 2.75), x = b.left + b.width * .46, y = b.top + b.height * .44, ca = tone(CALLER), dark = isDark(), base = dark ? [.30, .42, .80] : [.45, .55, .78]; list.push({ t: 'head', x, y, r, turn: -.55, loud: person.loud, form: person.form, col: ca, hi: dark ? [.50, .64, 1] : [.16, .25, .50], glow: .05 + person.loud * .12 });
    const c = cores[f.assistant.id], q = s.getBoundingClientRect(), x0 = x + r * .92, x1 = c ? c.x - c.R * 1.28 : q.right; list.push({ t: 'stream', x0, x1, y: y + r * .44, h: Math.min(r * .86, (x1 - x0) / 7), a: wire.a, b: wire.b, gates: wire.g, step: wire.acc * 30, form: person.form, ca, cb: tone(COL[f.assistant.col]), base }); $$('.gate').forEach((g, i) => g.style.left = `${x0 - q.left + (x1 - x0) * (i + .5) / 4}px`);
  }
}
const coreOf = (o, m) => { const L = o.L, col = tone(COL[m.col]), dark = isDark(); return { t: 'core', x: o.x, y: o.y, r: o.R * L.size, turn: o.turn, form: o.form, kind: L.kind, lobes: L.lobes, depth: L.depth, fuzz: L.fuzz, pitch: L.pitch, warm: L.warm, twist: L.twist, touch: o.touch, bands: o.bands, loud: o.loud, col, hi: dark ? col.map(v => lerp(v, 1, .75)) : col.map(v => v * .45), glow: .13 + L.warm * .05 + o.loud * .18, gain: dark ? 1.1 : 1 }; };

/* ── a sound as a picture: time from left to right, low at the bottom, high at the top ── */
const who = (w, mine) => w === 1 ? CALLER : w === 2 ? COL[mine] : null;
export function printOf(cv, at, done, rows, step, col) {
  const w = cv.clientWidth, h = cv.clientHeight; if (!w) return; const d = Math.min(2, devicePixelRatio || 1), g = cv.getContext('2d'); if (cv.width !== Math.round(w * d)) { cv.width = Math.round(w * d); cv.height = Math.round(h * d); } g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h); const cols = Math.floor(w / step), side = isDark() ? 0 : 1, rest = isDark() ? '#8d9bbd' : '#8693b3', rh = h / rows, max = Math.min(step, rh) * .56;
  for (let x = 0; x < cols; x++) { const [side2, B] = at((x + .5) / cols), c = who(side2, col); g.globalAlpha = x / cols <= done ? 1 : .38; g.fillStyle = c ? c[side] : rest; g.beginPath(); for (let r = 0; r < rows; r++) { const e = c ? Math.max(B[Math.floor(r / rows * 14)], B[Math.min(13, Math.ceil((r + .5) / rows * 14))] * .8) : 0, q = .55 + e ** 1.15 * (max - .2); if (!c && r !== rows >> 1) continue; const px = (x + .5) * step, py = h - (r + .5) * rh; g.moveTo(px + q, py); g.arc(px, py, q, 0, TAU); } g.fill(); } g.globalAlpha = 1;
}
/* who spoke at a place in a recording (0 nobody, 1 the caller, 2 the other side), and how it sounded */
export function moment(r, f, B) { const t = f * r.d, p = r.plays.find(p => t >= p.t && t < p.t + p.ms); if (p && r.clips.get(p.clause_id).at(p.off + t - p.t, B) > .06) return [2, B]; return r.caller.at(t - r.caller.from, B) > .1 ? [1, B] : [0, B]; }
/* a word said with weight is drawn with weight, a long one wide */
export const shape = (pic, a, b, w) => { if (!pic || b <= a) return ''; const loud = pic.mean(a, b), wide = (b - a) / (w.length * 62 + 90); return ` style="font-weight:${Math.round(430 + loud * 260)};font-stretch:${Math.round(clamp(88 + wide * 14, 88, 118))}%"`; };
