/* Turns whatever the microphone delivers into 16 kHz, 16 bit, 512 samples (32 ms) at a time.
   The low-pass keeps sounds above 8 kHz from folding back into the speech. */
class Mic extends AudioWorkletProcessor {
  constructor() {
    super();
    const ratio = this.ratio = sampleRate / 16000, half = this.half = Math.ceil(8 * ratio), cut = Math.min(1, 1 / ratio) * .94;
    this.taps = 64; this.table = [];
    for (let p = 0; p < this.taps; p++) {
      const f = p / this.taps, k = new Float32Array(2 * half); let sum = 0;
      for (let i = 0; i < 2 * half; i++) { const x = i - half + 1 - f, s = x ? Math.sin(Math.PI * cut * x) / (Math.PI * x) : cut; k[i] = s * (.5 + .5 * Math.cos(Math.PI * clampUnit(x / half))); sum += k[i]; }
      for (let i = 0; i < 2 * half; i++) k[i] /= sum;
      this.table.push(k);
    }
    this.buf = new Float32Array(0); this.pos = half; this.out = new Int16Array(512); this.n = 0;
  }
  process([input]) {
    if (!input.length) return true;
    const a = input[0], b = new Float32Array(this.buf.length + a.length); b.set(this.buf); b.set(a, this.buf.length);
    while (this.pos + this.half < b.length) {
      const i = Math.floor(this.pos), k = this.table[Math.floor((this.pos - i) * this.taps)]; let s = 0;
      for (let j = 0; j < k.length; j++) s += b[i - this.half + 1 + j] * k[j];
      this.out[this.n++] = Math.max(-1, Math.min(1, s)) * 32767; this.pos += this.ratio;
      if (this.n === 512) { this.port.postMessage(this.out.slice()); this.n = 0; }
    }
    const drop = Math.max(0, Math.floor(this.pos) - this.half); this.buf = b.slice(drop); this.pos -= drop;
    return true;
  }
}
const clampUnit = x => Math.max(-1, Math.min(1, x));
registerProcessor('mic', Mic);
