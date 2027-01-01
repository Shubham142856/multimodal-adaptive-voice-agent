/* Sound as numbers: loudness and fourteen bands, 25 times a second. Everything that moves in the studio is moved by these.
   src/live/record.py does the same for the small prints in the list of calls. */

const N = 1024, FPS = 25, EDGES = Array.from({ length: 15 }, (_, i) => 110 * (7200 / 110) ** (i / 14));
const cos = new Float32Array(N / 2), sin = new Float32Array(N / 2), flip = new Uint16Array(N);
for (let i = 0; i < N / 2; i++) { cos[i] = Math.cos(2 * Math.PI * i / N); sin[i] = -Math.sin(2 * Math.PI * i / N); }
for (let i = 0; i < N; i++) { let r = 0; for (let b = 1, x = i; b < N; b <<= 1, x >>= 1) r = r << 1 | x & 1; flip[i] = r; }
const re = new Float32Array(N), im = new Float32Array(N), unit = x => Math.min(1, Math.max(0, x));

export function bands(x, rate, out) {
  const n = Math.min(N, x.length); let sum = 0; out.fill(0); if (n < 64) return out;
  for (let i = 0; i < N; i++) { const j = flip[i], v = j < n ? x[j] / 32768 : 0; sum += v * v; re[i] = v * (.5 - .5 * Math.cos(2 * Math.PI * j / (n - 1))); im[i] = 0; }
  if (!sum) return out;
  for (let half = 1; half < N; half *= 2) for (let k = 0, s = N / 2 / half; k < N; k += half * 2) for (let j = 0; j < half; j++) {
    const a = k + j, b = a + half, c = cos[j * s], d = sin[j * s], tr = re[b] * c - im[b] * d, ti = re[b] * d + im[b] * c;
    re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti;
  }
  out[0] = unit((10 * Math.log10(sum / n + 1e-10) + 47) / 33) ** 1.5;
  for (let b = 0; b < 14; b++) {
    let p = 0; for (let i = Math.ceil(EDGES[b] * N / rate); i < EDGES[b + 1] * N / rate; i++) p += re[i] * re[i] + im[i] * im[i];
    out[b + 1] = unit((10 * Math.log10(p / (n * .375) / 512 + 1e-10) + 62 + b * 1.1) / 40) ** 1.4;
  }
  return out;
}

/* One stretch of sound. Pieces may have any size; a hole of more than 0.4 s becomes silence, so it stays in step with the clock. */
export class Picture {
  constructor(rate) { this.rate = rate; this.step = rate / FPS; this.rows = []; this.rest = new Int16Array(0); this.from = 0; }
  static of(pcm, rate, from = 0) { const p = new Picture(rate); p.from = from; p.push(pcm); return p; }
  get ms() { return this.rows.length * 1000 / FPS; }
  push(pcm, now) {
    if (now !== undefined) { const began = now - pcm.length / this.rate * 1000; if (!this.rows.length && !this.rest.length) this.from = began; else { const hole = began - this.from - this.ms - this.rest.length / this.rate * 1000; if (hole > 400) for (let i = Math.round(hole / 40); i > 0; i--) this.rows.push(new Float32Array(15)); } }
    const x = new Int16Array(this.rest.length + pcm.length); x.set(this.rest); x.set(pcm, this.rest.length); let at = 0;
    for (; at + this.step <= x.length; at += this.step) this.rows.push(bands(x.subarray(at, at + this.step), this.rate, new Float32Array(15)));
    this.rest = x.slice(at);
  }
  /* loudness at a moment, in milliseconds since the sound began; the bands go into out */
  at(ms, out) {
    const q = ms / 1000 * FPS, i = Math.floor(q), a = this.rows[i], b = this.rows[i + 1] || a, k = q - i; if (!a) { out?.fill(0); return 0; }
    if (out) for (let j = 0; j < 14; j++) out[j] = a[j + 1] + (b[j + 1] - a[j + 1]) * k;
    return a[0] + (b[0] - a[0]) * k;
  }
  /* how loud a stretch was on average: a word said with weight is drawn with weight */
  mean(from, to) { const a = this.rows.slice(Math.floor(from / 40), Math.max(Math.floor(from / 40) + 1, Math.ceil(to / 40))); return a.length ? a.reduce((s, r) => s + r[0], 0) / a.length : 0; }
}
