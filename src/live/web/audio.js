/* Ears and mouth of the page: the microphone, the loudspeaker, and playing a finished call again. */

import { STEP, envelope, loudness } from './call.js';

const RATE = 24000;

export class Mic {
  constructor(clock, onFrame) { this.clock = clock; this.onFrame = onFrame; this.track = { from: 0, env: [] }; this.pcm = []; this.muted = false; this.floor = .02; }
  async open() {
    this.media = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    this.ac = new AudioContext(); await this.ac.audioWorklet.addModule(new URL('./mic-worklet.js', import.meta.url));
    const node = this.node = new AudioWorkletNode(this.ac, 'mic', { numberOfOutputs: 0 });
    this.ac.createMediaStreamSource(this.media).connect(node); await this.ac.resume();
    node.port.onmessage = ({ data }) => this.frame(this.muted ? new Int16Array(data.length) : data);
  }
  frame(pcm) {
    if (!this.pcm.length) { this.from = this.clock(); this.track.from = Math.floor(this.from / STEP); }
    const v = loudness(pcm, 0, pcm.length);
    this.floor += (v - this.floor) * (v < this.floor ? .2 : .002);          // room noise, learned slowly
    this.track.env.push(Math.max(0, v - this.floor * 1.4)); this.pcm.push(pcm); this.onFrame(pcm);
  }
  close() { this.node?.disconnect(); this.media?.getTracks().forEach(t => t.stop()); this.ac?.close().catch(() => {}); }
}

/* The sliders of the studio that work on sound already made: warmth and breath. Pitch and pace are asked of the voice itself. */
export class Tone {
  constructor(ac, to) {
    this.lo = ac.createBiquadFilter(); this.hi = ac.createBiquadFilter(); this.lo.type = 'lowshelf'; this.hi.type = 'highshelf'; this.lo.frequency.value = 320; this.hi.frequency.value = 3200;
    this.input = this.lo; this.lo.connect(this.hi).connect(to); this.breath = this.level = this.b = this.l = 0;
  }
  set({ warm = 0, breath = 0 } = {}) { this.breath = breath; this.lo.gain.value = warm * 7 - breath * 2; this.hi.gain.value = warm * -6; }
  breathe(x) {
    if (this.breath < .03) return;
    for (let i = 0; i < x.length; i++) {
      this.level += (Math.abs(x[i]) - this.level) * .004; const n = Math.random() * 2 - 1;
      this.l += (n - this.l) * .62; this.b += (this.l - this.b) * .32; x[i] += (this.l - this.b) * this.level * this.breath * 1.3;      // roughly 2 to 6 kHz
    }
  }
}

export class Speaker {
  constructor(clock) {
    this.clock = clock; this.ac = new AudioContext({ sampleRate: RATE, latencyHint: 'interactive' }); this.pieces = []; this.edge = 0; this.clips = new Map();
    this.gain = this.ac.createGain(); this.gain.connect(this.ac.destination); this.tone = new Tone(this.ac, this.gain);
  }
  push(id, turn, pcm, rate = RATE) {
    const agent = rate === RATE, buf = this.ac.createBuffer(1, pcm.length, rate), ch = buf.getChannelData(0); for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768; if (agent) this.tone.breathe(ch);
    const soon = this.ac.currentTime, src = this.ac.createBufferSource(), at = this.edge > soon + .01 ? this.edge : soon + (agent ? .03 : .12), clip = this.clips.get(id) || { pcm: [], ms: 0, rate };       // a colleague's voice arrives live, so it gets a small reserve
    src.buffer = buf; src.connect(agent ? this.tone.input : this.gain); src.start(at); this.edge = at + buf.duration;
    this.pieces.push({ id, turn, off: clip.ms, at, ms: buf.duration * 1000, done: 0, src });
    clip.pcm.push(pcm); clip.ms += buf.duration * 1000; this.clips.set(id, clip);
  }
  hold() { this.gain.gain.setTargetAtTime(0, this.ac.currentTime, .012); this.pausing = setTimeout(() => this.ac.suspend(), 50); }
  release() { clearTimeout(this.pausing); this.ac.resume(); this.gain.gain.setTargetAtTime(1, this.ac.currentTime, .012); }
  cancel() { clearTimeout(this.pausing); for (const p of this.pieces) { try { p.src.stop(); } catch { } } this.pieces = []; this.edge = 0; this.gain.gain.value = 1; this.ac.resume(); }

  /* What came out since the last look. Joined into as few entries as the pauses allow. */
  advance(emit) {
    const now = this.ac.currentTime - (this.ac.outputLatency || this.ac.baseLatency || 0), T = this.clock();
    for (const p of this.pieces) {
      const done = Math.min(p.ms, Math.max(0, (now - p.at) * 1000)), more = done - p.done; if (more <= 0) continue;
      const l = this.last, start = T - more;
      if (l && l.clause_id === p.id && Math.abs(l.t + l.ms - start) < 70) l.ms += more;
      else emit(this.last = { type: 'play', clause_id: p.id, off: p.off + p.done, t: start, ms: more });
      p.done = done;
    }
    const turn = this.pieces.at(-1)?.turn;
    this.report = turn && { turn_id: turn, played_ms: Math.round(this.pieces.reduce((s, p) => s + (p.turn === turn ? p.done : 0), 0)) };
    this.pieces = this.pieces.filter(p => p.turn === turn || p.done < p.ms);
  }
  close() { this.cancel(); this.ac.close().catch(() => {}); }
}

const join = parts => { const out = new Int16Array(parts.reduce((s, p) => s + p.length, 0)); let at = 0; for (const p of parts) { out.set(p, at); at += p.length; } return out; };

/* A finished call: its log, the caller's sound from start to end, and one clip per clause. */
export class Recording {
  constructor(log, caller, clips) { this.log = log; this.caller = caller; this.clips = clips; this.end = Math.max(...log.map(e => e.t + (e.type === 'play' ? e.ms : 0))) + 500; }
  static fromLive(log, mic, speaker) {
    const clips = new Map(); for (const [id, c] of speaker.clips) clips.set(id, { rate: c.rate, pcm: join(c.pcm) });
    for (const c of clips.values()) c.env = envelope(c.pcm, c.rate);
    return new Recording(log, { from: mic.from || 0, rate: 16000, pcm: join(mic.pcm), track: mic.track }, clips);
  }
  static async fromFile(url) { const r = await fetch(url); if (!r.ok) throw Error(r.status); return Recording.from(await r.json()); }
  static async from(d) {
    const ac = new OfflineAudioContext(1, 1, RATE);
    const open = async b64 => { const b = await ac.decodeAudioData(Uint8Array.from(atob(b64), c => c.charCodeAt(0)).buffer), f = b.getChannelData(0); return { rate: RATE, pcm: Int16Array.from(f, v => Math.max(-1, Math.min(1, v)) * 32767) }; };
    const caller = { from: d.caller.from, ...(d.caller.audio ? await open(d.caller.audio) : { rate: RATE, pcm: new Int16Array(0) }) }, clips = new Map();
    caller.track = { from: Math.floor(caller.from / STEP), env: envelope(caller.pcm, RATE).map(v => Math.max(0, v - .03)) };
    await Promise.all(Object.entries(d.clips).map(async ([id, b64]) => { const c = await open(b64); c.env = envelope(c.pcm, c.rate); clips.set(id, c); }));
    return Object.assign(new Recording(d.log, caller, clips), { about: d });
  }

  play(T) {
    this.stop(); const ac = this.ac ??= new AudioContext({ sampleRate: RATE }); ac.resume(); if (!this.tone) { this.tone = new Tone(ac, ac.destination); this.tone.set(this.about?.assistant?.c); } this.src = []; this.from = T; this.at = ac.currentTime + .06;
    const put = (x, t, off, ms, to = ac.destination) => {
      if (t + ms <= T || !x.pcm.length) return; const late = Math.max(0, T - t), b = x.buf ??= this.buffer(x), s = ac.createBufferSource();
      s.buffer = b; s.connect(to); s.start(this.at + Math.max(0, t - T) / 1000, (off + late) / 1000, (ms - late) / 1000); this.src.push(s);
    };
    put(this.caller, this.caller.from, 0, this.caller.pcm.length / this.caller.rate * 1000);
    for (const e of this.log) if (e.type === 'play' && this.clips.has(e.clause_id)) put(this.clips.get(e.clause_id), e.t, e.off, e.ms, this.tone.input);
  }
  buffer({ pcm, rate }) { const b = this.ac.createBuffer(1, pcm.length, rate), ch = b.getChannelData(0); for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768; return b; }
  now() { return Math.min(this.end, this.from + Math.max(0, this.ac.currentTime - this.at) * 1000); }
  stop() { for (const s of this.src || []) { try { s.stop(); } catch { } } this.src = []; }
}
