/* The picture: one edge between two territories.

   Above it is the caller's side, below it the agent's. The caller's voice pushes the edge up, the
   agent's voice pulls it down, and the edge itself moves towards whoever does not have the floor.
   Left of the dot has happened. Right of it is sound the agent has ready and has not played yet. */

import { STEP, clamp } from './call.js';

const calm = matchMedia('(prefers-reduced-motion: reduce)');
const FONT = '"Schibsted Grotesk",system-ui,sans-serif';
export const SHARE = { nobody: .5, caller: .62, agent: .38 };

export class Tape {
  constructor(canvas) {
    this.c = canvas; this.g = canvas.getContext('2d'); this.base = null; this.last = 0;
    this.theme(); matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => this.theme());
  }
  theme() {
    const s = getComputedStyle(document.documentElement), probe = document.createElement('i');
    document.body.append(probe);
    const read = v => { probe.style.color = s.getPropertyValue(v); return getComputedStyle(probe).color; };
    this.col = { up: read('--up'), ink: read('--ink'), field: read('--field') }; probe.remove();
  }
  size() {
    const r = this.c.getBoundingClientRect(), d = Math.min(devicePixelRatio || 1, 2), W = Math.round(r.width * d), H = Math.round(r.height * d);
    if (this.c.width !== W || this.c.height !== H) { this.c.width = W; this.c.height = H; }
    this.g.setTransform(d, 0, 0, d, 0, 0);
    this.w = r.width; this.h = r.height; this.hill = clamp(r.height * .125, 44, 104);
  }

  /* Eases the edge towards its place and returns it, so the words can follow the same number. */
  settle(floor, clock, lowest = 1e9) {
    const to = Math.min(lowest, this.h * (SHARE[floor] ?? .5)), dt = Math.min(64, clock - this.last); this.last = clock;
    this.base = this.base === null || calm.matches ? to : this.base + (to - this.base) * (1 - Math.exp(-dt / 130));
    return this.base;
  }

  draw(call, T) {
    const { g, w, h, hill, base, col } = this, pps = clamp(w / 9, 84, 150) / 1000, now = w * (w < 560 ? .6 : .66), X = t => now + (t - T) * pps;
    g.clearRect(0, 0, w, h);

    // what the loudspeaker played, per step, for the part of the tape in view
    const from = Math.floor((T - now / pps) / STEP) - 2, to = Math.floor(T / STEP), down = new Float32Array(to - from + 2);
    for (const p of call.plays) {
      if (p.t + p.ms < from * STEP || p.t > T) continue;
      const c = call.clauses.get(p.clause_id); if (!c) continue;
      for (let i = Math.max(from, Math.ceil(p.t / STEP)); i * STEP < Math.min(p.t + p.ms, T); i++) down[i - from] = c.env[Math.floor((p.off + i * STEP - p.t) / STEP)] || 0;
    }
    const up = i => call.mic.env[i - call.mic.from] || 0, soft = (f, i) => (f(i - 1) + 2 * f(i) + f(i + 1)) / 4, dn = i => down[i - from] || 0;
    const edge = i => base - soft(up, i) * hill + soft(dn, i) * hill;

    g.fillStyle = col.field; g.beginPath(); g.moveTo(-4, h); g.lineTo(-4, edge(from));
    let px = X(from * STEP), py = edge(from);
    for (let i = from + 1; i <= to; i++) { const x = X(i * STEP), y = edge(i); g.quadraticCurveTo(px, py, (px + x) / 2, (py + y) / 2); px = x; py = y; }
    const here = py; g.quadraticCurveTo(px, py, now, here); g.lineTo(now + 14, base); g.lineTo(w + 4, base); g.lineTo(w + 4, h); g.closePath(); g.fill();

    this.ahead(call, T, now, pps, here); this.waits(call, T, X, base);
    g.fillStyle = col.ink; g.font = `500 15px ${FONT}`;
    for (const n of call.notes) { const x = X(n.t); if (x > -260 && n.t <= T) g.fillText(n.text, x, base - hill - 12); }

    // the dot is now
    g.beginPath(); g.arc(now, here, 8, 0, 7); g.fillStyle = call.held ? col.field : col.ink; g.fill(); g.lineWidth = 3; g.strokeStyle = col.ink; g.stroke();
  }

  /* Ready but not played. Only an outline: it can still be cancelled. */
  ahead(call, T, now, pps, here) {
    const t = call.latest, { g, base, hill, w } = this; if (!t || T >= t.cut) return;
    let x = now, y = here; g.strokeStyle = '#fff'; g.lineWidth = 2; g.lineJoin = 'round'; g.beginPath(); g.moveTo(x, y);
    for (const c of t.clauses) {
      const done = call.played(c, T); if (done >= c.ms) continue;
      for (let i = Math.ceil(done / STEP); i * STEP < c.ms && x < w + 10; i++) {
        const X = x + STEP * pps, Y = base + ((c.env[i - 1] || 0) + 2 * (c.env[i] || 0) + (c.env[i + 1] || 0)) / 4 * hill;
        g.quadraticCurveTo(x, y, (x + X) / 2, (y + Y) / 2); x = X; y = Y;
      }
    }
    if (x > now) { g.globalAlpha = .9; g.stroke(); g.globalAlpha = 1; }
  }

  waits(call, T, X, base) {
    const { g, col } = this; g.strokeStyle = col.ink; g.lineWidth = 2; g.font = `700 17px ${FONT}`; g.fillStyle = col.ink;
    for (const { wait, cut } of call.turns) {
      if (!wait || wait.a > T || (wait.b === null && cut <= T)) continue;       // an answer that was never heard has no wait
      const end = Math.min(wait.b ?? T, T, cut), a = X(wait.a), b = X(end); if (b < 0 || end - wait.a < 120) continue;
      const y = base - 16, s = ((end - wait.a) / 1000).toFixed(1) + ' s', half = g.measureText(s).width / 2;
      g.beginPath(); g.moveTo(a, y - 6); g.lineTo(a, y + 6); g.moveTo(a, y); g.lineTo(b, y); if (wait.b !== null) { g.moveTo(b, y - 6); g.lineTo(b, y + 6); } g.stroke();
      g.fillText(s, (a + b) / 2 - half, y - 11);
    }
  }
}
