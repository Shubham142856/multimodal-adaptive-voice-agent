/* One call, as far as it is known: the log of events turned into something that can be drawn.

   Live, events are applied as they arrive. In a replay the same log is applied again up to the
   moment being looked at. There is no second code path, so a replay shows what really happened.

   All times are milliseconds on this computer's clock since the call began. */

export const STEP = 32;                       // one level per 32 ms of sound
export const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

/* Loudness from 0 to 1. Decibels, because ears and waveforms disagree about what "half as loud" is. */
export function loudness(pcm, from, to) {
  let sum = 0;
  for (let i = from; i < to; i++) sum += pcm[i] * pcm[i];
  const db = 10 * Math.log10(sum / Math.max(1, to - from) / 32768 ** 2 + 1e-10);
  return clamp((db + 47) / 33, 0, 1) ** 1.5;
}
export function envelope(pcm, rate) {
  const n = Math.round(rate * STEP / 1000), out = [];
  for (let i = 0; i < pcm.length; i += n) out.push(loudness(pcm, i, Math.min(pcm.length, i + n)));
  return out;
}

/* When is each word said? Spread over the voiced part of a clip by how long it takes to say. */
const spoken = w => (/^[$₹€£]/.test(w) ? 34 : /\d/.test(w) ? 13 : w.length + 1.5) + (/[.,?!]$/.test(w) ? 3 : 0);
export function timing(text, env, ms) {
  const voiced = env.findIndex(v => v > .08), first = Math.max(0, voiced) * STEP;
  let last = env.length - 1; while (last > 0 && env[last] <= .08) last--;
  const end = last > voiced ? Math.max(ms * .6, last * STEP) : ms, list = text.split(' ');
  const sum = list.reduce((s, w) => s + spoken(w), 0);
  let at = first, ch = 0;
  return list.map(w => { const o = { w, at, ch }; at += (end - first) * spoken(w) / sum; ch += w.length + 1; return o; });
}

const STATE = {
  'session.started': 'Connected', 'caller.speaking': 'Listening', 'caller.resumed': 'Listening', 'turn.ended': 'Thinking',
  'tool.started': 'Looking it up', 'agent.hold': 'Letting you speak', 'agent.release': 'Speaking', 'agent.cancel': 'Listening',
  'agent.done': 'Your turn', 'person.joined': 'You are talking to a colleague', 'degraded': 'Trouble on our side', 'session.ended': 'Call ended',
};

export class Call {
  constructor(mic = { from: 0, env: [] }) {
    this.mic = mic;                           // the caller's loudness, one value per step
    this.state = 'Connecting';
    this.floor = 'nobody';                    // who gets the space: nobody | caller | agent
    this.turns = [];                          // {id, text, clauses, wait, trace}
    this.clauses = new Map();
    this.plays = [];                          // {clause_id, off, t, ms}: what left the loudspeaker, and when
    this.facts = new Map();
    this.notes = [];
    this.partial = '';
    this.held = false;
    this.version = 0;                         // changes whenever the words on screen have to change
  }

  turn(id) {
    let t = this.turns.find(x => x.id === id);
    if (!t) this.turns.push(t = { id, text: '', clauses: [], wait: null, trace: null, cut: Infinity });
    return t;
  }

  apply(e) {
    const c = e.clause_id && this.clauses.get(e.clause_id);
    if (STATE[e.type]) this.state = STATE[e.type];
    switch (e.type) {
      case 'caller.speaking': this.floor = 'caller'; this.partial = ''; break;
      case 'caller.partial': this.partial = e.text; break;
      case 'turn.ended': this.turn(e.turn_id).wait = { a: e.t - e.silence_ms, b: null }; break;
      case 'caller.final': this.turn(e.turn_id).text = e.text; this.partial = ''; this.floor = 'caller'; break;
      case 'clause.held': this.clauses.set(e.clause_id, { id: e.clause_id, turn: e.turn_id, text: e.text, claims: [], env: [], ms: 0, words: [] }); break;
      case 'clause.cleared': Object.assign(c, { text: e.text, claims: e.claims }); break;
      case 'clause.dropped': Object.assign(c, { text: '', draft: e.draft, reason: e.reason, heard: 0 }); this.turn(e.turn_id).clauses.push(c); break;
      case 'clause.replaced': Object.assign(c, { text: e.text, draft: e.draft, reason: e.reason, claims: e.claims || [] }); break;
      case 'agent.audio': Object.assign(c, { ms: e.duration_ms, heard: 0 }); this.turn(e.turn_id).clauses.push(c); this.retime(c); break;
      case 'agent.audio_end': c.ms = e.duration_ms; c.complete = true; this.retime(c); break;
      case 'agent.hold': this.held = true; break;
      case 'agent.release': this.held = false; break;
      case 'agent.cancel': this.held = false; this.turn(e.turn_id).cut = e.t; this.floor = 'caller'; break;
      case 'tool.started': this.notes.push({ t: e.t, text: { get_order: 'looks up the order', list_orders: 'looks up the orders', request_refund: 'asks for approval' }[e.tool] || e.tool }); break;
      case 'tool.finished': this.learn(e); break;
      case 'action.state': this.learn({ t: e.t, facts: [{ id: 'state', subject: this.about, field: 'refund', value: e.state }] }); break;
      case 'approval.requested': this.waitingFor = e.action_id; break;
      case 'approval.decided': this.waitingFor = null; break;
      case 'person.joined': {            // their sound carries this id; there are no words, because nobody writes them down
        const p = { id: e.clause_id, turn: e.clause_id, person: true, text: '', claims: [], env: [], ms: 0, words: [], heard: 0 };
        this.clauses.set(p.id, p); this.turn(p.turn).clauses.push(p); this.held = false; break;
      }
      case 'session.ended': this.state = e.reason || 'Call ended'; break;
      case 'turn.trace': Object.assign(this.turn(e.turn_id), { trace: e }); break;
      case 'play': this.play(e); return;
    }
    this.version++;
  }

  /* A lookup about another order clears the table. Values from two orders side by side invite mistakes. */
  learn({ t, facts }) {
    for (const f of facts) {
      if (!f.trusted && f.trusted !== undefined) continue;
      if (f.subject !== this.about && f.subject) { if (f.field === 'refund' || facts.length > 2) this.facts.clear(); this.about = f.subject; }
      this.facts.set(f.field, { ...f, t });
    }
  }

  play(p) {
    this.plays.push(p);
    const c = this.clauses.get(p.clause_id), turn = c && this.turn(c.turn);
    if (!c) return;
    if (turn.wait && turn.wait.b === null) turn.wait.b = p.t;
    if (!this.held && !c.person) this.state = 'Speaking';
    if (this.floor !== 'agent') { this.floor = 'agent'; this.version++; }
  }

  sound(id, env) { const c = this.clauses.get(id); if (c) { c.env.push(...env); this.retime(c); } }
  retime(c) { c.words = c.text ? timing(c.text, c.env, c.ms) : []; }

  /* Milliseconds of a clause that had been played at time T. */
  played(c, T) { let s = 0; for (const p of this.plays) if (p.clause_id === c.id) s += clamp(T - p.t, 0, p.ms); return s; }
  get latest() { return this.turns.at(-1); }
}

/* ── waiting ── */

const PARTS = [['noticing that the caller had finished', ['turn_ended']], ['writing down the words', ['stt_final']], ['finding and checking the answer', ['llm_first_token', 'clause_ready', 'gate_passed']], ['making the voice', ['tts_first_audio', 'playback_started']]];
/* What a wait consisted of. Work that ran while another part was still going cost nobody time, so it counts as zero. numbers.py does the same. */
export function waitParts(stages) {
  let at = 0, reached = 0;
  return PARTS.map(([name, marks]) => { let cost = 0; for (const m of marks) if (m in stages) { at += stages[m]; cost += Math.max(0, at - reached); reached = Math.max(reached, at); } return [name, cost]; });
}
/* "after 1.4 s, most of it making the voice" */
export function waited(trace) { const p = waitParts(trace.stages).sort((a, b) => b[1] - a[1])[0]; return `after ${(trace.wait_ms / 1000).toFixed(1)}\u00a0s, most of it ${p[0]}`; }
