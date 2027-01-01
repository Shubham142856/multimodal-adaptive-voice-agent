/* A call from this page: microphone and typing go out, events and the voice come in.

   It knows nothing about how the call looks. The callers' page and the studio both build on it. */

import { Call, loudness } from './call.js';
import { Mic, Recording, Speaker } from './audio.js';

export const socket = path => { const ws = new WebSocket(new URL(path, new URL('.', import.meta.url)).href.replace(/^http/, 'ws')); ws.binaryType = 'arraybuffer'; return ws; };
/* first byte: length of the clause id; then the id, then 16 bit samples. The agent speaks at 24 kHz, a colleague at 16 kHz. */
export function unpack(b) { const n = b[0], id = new TextDecoder().decode(b.subarray(1, 1 + n)); return { id, rate: id.startsWith('person') ? 16000 : 24000, pcm: new Int16Array(b.slice(1 + n).buffer) }; }
export function levels(pcm, rate) { const step = rate * .032, out = []; for (let i = 0; i < pcm.length; i += step) out.push(loudness(pcm, i, Math.min(pcm.length, i + step))); return out; }

export class Line {
  constructor() {
    this.t0 = performance.now(); this.clock = () => performance.now() - this.t0; this.log = [];
    this.speaker = new Speaker(this.clock); this.mic = new Mic(this.clock, pcm => { if (this.ws?.readyState === 1) this.ws.send(pcm.buffer); this.heard(pcm); });
    this.call = new Call(this.mic.track);
  }

  /* to be filled in by the page */
  deaf(error) { }                       // no microphone
  event(e) { }                          // after the call has taken it in
  heard(pcm) { }                        // the caller's sound, 16 kHz
  spoke(id, pcm, rate) { }              // the other side's sound, before it is played
  ended(recording, why) { }

  async open(withMic, start = {}) {
    if (withMic) try { await this.mic.open(); } catch (e) { this.deaf(e); }
    const ws = this.ws = socket('ws/call');
    ws.onopen = () => this.send('call.start', start);
    ws.onmessage = m => typeof m.data === 'string' ? this.take(JSON.parse(m.data)) : this.sound(new Uint8Array(m.data));
    ws.onclose = () => this.finish(this.why || (this.ending ? 'Call ended' : 'The connection dropped'));
    this.reports = setInterval(() => { this.speaker.advance(e => this.keep(e)); this.tell(); }, 100);
  }
  send(type, fields = {}) { if (this.ws?.readyState === 1) this.ws.send(JSON.stringify({ type, ...fields })); }
  hangUp() { this.ending = true; this.send('session.end'); setTimeout(() => this.finish('Call ended'), 400); }

  keep(e) { this.log.push(e); this.call.apply(e); if (e.type !== 'play') this.event(e); }
  take(e) {
    e.server_t = e.t; e.t = this.clock();
    if (e.type === 'session.started') this.speaker.tone.set(e.assistant?.c);
    if (e.type === 'agent.hold') this.speaker.hold();
    if (e.type === 'agent.release') this.speaker.release();
    if (e.type === 'agent.cancel') { this.speaker.advance(x => this.keep(x)); this.speaker.cancel(); }
    if (e.type === 'caller.speaking' || e.type === 'caller.final') this.call.problem = '';
    if (e.type === 'session.ended') { this.why = e.reason; return; }             // kept once, when the sound has stopped too
    this.keep(e);
  }
  sound(b) {
    const { id, rate, pcm } = unpack(b), c = this.call.clauses.get(id); if (!c) return;
    this.speaker.push(id, c.turn, pcm, rate); this.call.sound(id, levels(pcm, rate)); this.call.version++; this.spoke(id, pcm, rate);
  }
  tell() { const r = this.speaker.report; if (r && (r.turn_id !== this.told?.turn_id || r.played_ms !== this.told.played_ms)) { this.told = r; this.send('playback', r); } }
  tick() { this.speaker.advance(e => this.keep(e)); }
  finish(why) {
    if (this.over) return; this.over = true; clearInterval(this.reports); this.speaker.advance(e => this.keep(e)); this.mic.close(); this.ws?.close();
    this.keep({ type: 'session.ended', t: this.clock(), reason: why }); this.call.state = why;
    const rec = Recording.fromLive(this.log, this.mic, this.speaker); this.speaker.close(); this.ended(rec, why);
  }
}
