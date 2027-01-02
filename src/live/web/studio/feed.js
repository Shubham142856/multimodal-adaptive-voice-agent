/* A call that the studio shows while it happens. There are two kinds, and the screens do not tell them apart:
   Mine    a call made from this page, with this microphone
   Watch   somebody else's call, as the server passes it on */

import { Line, levels, socket, unpack } from '../line.js';
import { Call } from '../call.js';
import { Mic, Tone } from '../audio.js';
import { Picture } from './picture.js';
import { money } from './facts.js';

const STATE = { succeeded: 'The refund was paid', refused: 'The refund was declined', failed: 'The payment provider refused the refund' };

/* What a call did, in words, next to the answer it belongs to. */
export function deed(e, call) {
  const order = e.facts?.[0]?.subject?.replace('order:', '');
  if (e.type === 'tool.finished' && e.tool === 'get_order') return e.ok ? ['search', `Looked up order ${order}`] : ['search', 'Found no such order'];
  if (e.type === 'tool.finished' && e.tool === 'request_refund' && !e.ok) return ['search', 'The rules do not allow this refund'];
  if (e.type === 'approval.requested') return ['person', `Asked a colleague to approve a refund of ${money(e.args.amount, call.facts.get('currency')?.value)}`];
  if (e.type === 'action.state') return [e.state === 'succeeded' ? 'check' : 'shield', STATE[e.state] || 'The refund is not confirmed yet'];
  if (e.type === 'person.joined') return ['person', 'A colleague has taken the call'];
  if (e.type === 'person.left') return ['person', 'The colleague has left'];
  return null;
}

export const Feed = Base => class extends Base {
  acts = []; clips = new Map(); callerPic = new Picture(16000); tmp = new Float32Array(14);

  note(e) {
    const d = deed(e, this.call); if (d) this.acts.push({ turn: e.turn_id || this.call.latest?.id, icon: d[0], text: d[1] });
    if (e.type === 'session.started') { this.id = e.call_id; this.assistant = e.assistant; }
  }
  picture(id, pcm, rate) { if (!this.clips.has(id)) this.clips.set(id, new Picture(rate)); this.clips.get(id).push(pcm); }
  /* loudness and bands of one side, now */
  feel(side, out) {
    const T = this.clock(); if (side === 'caller') return this.callerPic.at(T - this.callerPic.from - 40, out);
    const p = this.playing(T); if (p) return this.clips.get(p.clause_id)?.at(p.off + T - p.t, out) || 0; out?.fill(0); return 0;
  }
  playing(T) { const p = this.call.plays.at(-1); return p && T >= p.t && T < p.t + p.ms + 60 ? p : null; }
  /* which of the four rings the sound is in: 0 hears, 1 understands, 2 checks, 3 speaks */
  ring() {
    const c = this.call, t = c.latest, T = this.clock(); if (this.over) return -1; const p = this.playing(T); if (p && (!p.clause_id.startsWith('person') || this.feel('agent') > .12)) return 3;
    if (t?.wait && t.wait.b === null && t.cut > T) return [...c.clauses.values()].some(x => x.turn === t.id) ? 2 : 1;
    return c.floor === 'caller' || this.feel('caller') > .12 ? 0 : -1;
  }
  get turnState() { return this.call.state; }
};

export class Mine extends Feed(Line) {
  mine = true;
  constructor(hooks) { super(); this.hooks = hooks; }
  event(e) { this.note(e); this.hooks.event?.(this, e); }
  heard(pcm) { this.callerPic.push(pcm, this.clock()); }
  spoke(id, pcm, rate) { this.picture(id, pcm, rate); }
  deaf(error) { this.noMic = error.name === 'NotAllowedError' ? 'The browser blocked the microphone. Type instead.' : 'No microphone was found. Type instead.'; this.hooks.event?.(this, { type: 'deaf' }); }
  ended(rec, why) { this.why = why; this.hooks.ended?.(this, why); }
}

/* The caller's page decides when a sentence is heard. This follows the same rules with the same messages, on its own clock,
   so it runs without a loudspeaker; "Listen in" only makes audible what is already under way. */
class Follower {
  constructor(id, hooks) {
    this.hooks = hooks; this.id = id; this.t0 = performance.now(); this.clock = () => performance.now() - this.t0; this.call = new Call(); this.pieces = []; this.edge = 0; this.held = null;
    const ws = this.ws = socket('ws/watch/' + encodeURIComponent(id));
    ws.onmessage = m => typeof m.data === 'string' ? this.take(JSON.parse(m.data)) : this.bytes(new Uint8Array(m.data));
    ws.onclose = () => this.finish(this.why || 'The call has ended');
  }
  send(type, fields = {}) { if (this.ws.readyState === 1) this.ws.send(JSON.stringify({ type, ...fields })); }
  take(e) {
    if (e.type === 'watch.start') {
      this.t0 = performance.now() - e.now; this.assistant = e.assistant; this.name = e.name;
      for (const x of e.log) { this.call.apply(x); if (x.type !== 'play') this.note(x); } this.past = new Set(this.call.clauses.keys()); this.ready = true; return this.hooks.event?.(this, e);
    }
    e.t = this.clock(); if (e.type === 'session.ended') { this.why = e.reason; return; }
    if (e.type === 'agent.hold' && this.held === null) { this.held = e.t; this.sound(); }
    if (e.type === 'agent.release' && this.held !== null) { const more = e.t - this.held; for (const p of this.pieces) p.at += more; this.edge += more; this.held = null; this.sound(); }
    if (e.type === 'agent.cancel') { this.tick(); this.pieces = []; this.edge = 0; this.held = null; this.sound(); }
    if (e.type === 'person.joined' && this.person) this.person = e.clause_id;
    this.call.apply(e); this.note(e); this.hooks.event?.(this, e);
  }
  bytes(b) {
    if (b[0] === 1) { const pcm = new Int16Array(b.slice(1).buffer); this.callerPic.push(pcm, this.clock()); if (this.aloud) this.say(pcm, 16000, this.ears); return; }
    const { id, rate, pcm } = unpack(b.subarray(1)), c = this.call.clauses.get(id); if (!c) return;
    const before = this.clips.get(id)?.played || 0, at = Math.max(this.clock() + 40, this.edge), ms = pcm.length / rate * 1000, p = { id, off: before, at, ms, done: 0, pcm, rate };
    this.picture(id, pcm, rate); this.clips.get(id).played = before + ms; this.pieces.push(p); this.edge = at + ms; this.call.sound(id, levels(pcm, rate)); this.call.version++; if (this.aloud && this.held === null) this.play(p);
  }
  tick() {
    const T = this.held ?? this.clock();
    for (const p of this.pieces) {
      const done = Math.min(p.ms, Math.max(0, T - p.at)), more = done - p.done; if (more <= 0) continue; const l = this.last, start = T - more;
      if (l && l.clause_id === p.id && Math.abs(l.t + l.ms - start) < 70) l.ms += more; else this.call.apply(this.last = { type: 'play', clause_id: p.id, off: p.off + p.done, t: start, ms: more });
      p.done = done;
    }
    this.pieces = this.pieces.filter(p => p.done < p.ms);
  }

  /* ── listening in ── */
  listen(on) {
    this.aloud = on; if (on && !this.ac) { this.ac = new AudioContext(); this.out = this.ac.createGain(); this.out.connect(this.ac.destination); this.tone = new Tone(this.ac, this.out); this.tone.set(this.assistant?.c); this.ears = { edge: 0 }; }
    if (this.ac) { this.out.gain.value = on ? 1 : 0; on ? this.ac.resume() : this.ac.suspend(); this.sound(); }
  }
  sound() { for (const s of this.playingNow || []) try { s.stop(); } catch { } this.playingNow = []; if (this.aloud && this.held === null) for (const p of this.pieces) this.play(p); }
  play(p) { const late = Math.max(0, this.clock() - p.at); if (late >= p.ms) return; const b = this.ac.createBuffer(1, p.pcm.length, p.rate), ch = b.getChannelData(0), s = this.ac.createBufferSource(); for (let i = 0; i < ch.length; i++) ch[i] = p.pcm[i] / 32768; this.tone.breathe(ch); s.buffer = b; s.connect(this.tone.input); s.start(this.ac.currentTime + Math.max(0, p.at - this.clock()) / 1000, late / 1000); (this.playingNow ??= []).push(s); }
  say(pcm, rate, lane) { const b = this.ac.createBuffer(1, pcm.length, rate), ch = b.getChannelData(0), s = this.ac.createBufferSource(); for (let i = 0; i < ch.length; i++) ch[i] = pcm[i] / 32768; s.buffer = b; s.connect(this.out); const now = this.ac.currentTime, at = lane.edge > now + .01 ? lane.edge : now + .1; s.start(at); lane.edge = at + b.duration; }

  /* ── taking over: the microphone first, so that nobody is put through to silence ── */
  async takeCall() {
    const mic = new Mic(this.clock, pcm => this.talk(pcm)); await mic.open(); if (this.over) return mic.close(); this.mic = mic; this.person = 'soon'; this.listen(true); this.send('call.take');
  }
  talk(pcm) {
    const c = this.call.clauses.get(this.person); if (this.ws.readyState !== 1 || !c) return; this.ws.send(pcm.buffer); const ms = pcm.length / 16, t = this.clock() - ms, off = this.clips.get(c.id)?.ms || 0;
    this.picture(c.id, pcm, 16000); this.call.sound(c.id, levels(pcm, 16000)); this.call.plays.push({ type: 'play', clause_id: c.id, off, t, ms });
  }
  giveBack() { this.send('call.return'); this.mic?.close(); this.mic = null; this.person = ''; }

  finish(why) { if (this.over) return; this.over = true; this.tick(); this.mic?.close(); this.mic = null; this.aloud = false; this.ac?.close().catch(() => { }); this.call.state = why; this.hooks.ended?.(this, why); }
  close() { this.hooks = {}; this.ws.close(); this.finish('closed'); }
}
export class Watch extends Feed(Follower) { }
