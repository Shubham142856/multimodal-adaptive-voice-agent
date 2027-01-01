/* The console is a player for the session's event log (blueprint/reference/voicecore/protocol.py).
   Everything on the tape is a function of one number, the time T, so play, pause and seek share
   one code path. A live call can feed the same model: append events, and let T follow the clock. */
{
const $ = id => document.getElementById(id);
const D = window.DEMO, STEP = D.stepMs;
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const ease = x => 1 - (1 - clamp(x, 0, 1)) ** 3;
const POSTER = 13250;                 // the frame shown before anyone presses play
const INK = '#1a0f0c', PAPER = '#ffffff';
const LABEL = { order_id: 'Order', total: 'Paid', payment: 'Payment', order_payment_flag: 'Order says', refund: 'Refund' };
const SHOWN = { total: v => '$' + v, refund: v => ({ waiting: 'waiting for approval', succeeded: 'paid back', refused: 'declined' })[v] || v };

/* ── from events to a model that can be drawn at any T ─────────────────── */

const smooth = e => e.map((v, i) => ((e[i - 1] ?? 0) + 2 * v + (e[i + 1] ?? 0)) / 4);
const weight = w => w[0] === '$' ? 40 : /\d/.test(w) ? 13 : w.length + 1.5 + (/[.,?!]$/.test(w) ? 3 : 0);

/* When is each word said? Spread over the voiced part of the clip by spoken length. */
function words(text, clip) {
  const env = clip.env, first = env.findIndex(v => v > 8), last = env.length - [...env].reverse().findIndex(v => v > 8);
  const list = text.split(' '), sum = list.reduce((s, w) => s + weight(w), 0);
  let at = first * STEP, pos = 0;
  return list.map(w => {
    const o = { w, off: at, ch: pos };
    at += (last - first) * STEP * weight(w) / sum; pos += w.length + 1;
    return o;
  });
}

function build(branch) {
  const ev = branch.events, m = { ev, clauses: [], segs: [], notes: [], waits: [], facts: [], end: 0, hold: [] };
  const byId = {}, turns = {};
  let held = false, cur = 0, queue = [];
  const advance = to => {                       // the same rules the caller's player follows
    while (cur < to) {
      const c = queue[0];
      if (held || !c) { cur = to; break; }
      const run = Math.min(to - cur, c.ms - c.done), s = m.segs[m.segs.length - 1];
      if (s && s.c === c && Math.abs(s.t + s.ms - cur) < 1) s.ms += run;
      else m.segs.push({ c, off: c.done, t: cur, ms: run });
      c.done += run; cur += run;
      if (c.done >= c.ms) queue.shift();
    }
  };
  for (const e of ev) {
    advance(e.t);
    if (e.type === 'clause.held') byId[e.clause_id] = { id: e.clause_id, turn: e.turn_id, held: e.t, claims: [], done: 0, cut: Infinity };
    if (e.type === 'clause.cleared') Object.assign(byId[e.clause_id], { ok: e.t, text: e.text, claims: e.claims });
    if (e.type === 'clause.replaced') {
      const proof = m.facts.filter(f => f.field === 'refund').at(-1);      // the replacement is rendered from this fact
      Object.assign(byId[e.clause_id], { ok: e.t, text: e.text, claims: proof ? [{ start: 4, end: 9, fact: proof.id }] : [] });
      m.notes.push({ t: e.t, text: e.draft, lane: 'struck' });
    }
    if (e.type === 'agent.audio') {
      const c = byId[e.clause_id], clip = D.clips[D.agentClip[e.text]];
      const q0 = (turns[c.turn] ??= 0); turns[c.turn] += e.duration_ms;
      Object.assign(c, { ms: e.duration_ms, clip, env: smooth(clip.env), clipId: D.agentClip[e.text], q0, words: words(c.text, clip) });
      queue.push(c); m.clauses.push(c);
    }
    if (e.type === 'agent.hold') { held = true; m.hold.push({ t: e.t, end: Infinity }); m.notes.push({ t: e.t, text: 'holds', lane: 'agent' }); }
    if (e.type === 'agent.release') { held = false; m.hold.at(-1).end = e.t; m.notes.push({ t: e.t, text: 'carries on', lane: 'agent' }); }
    if (e.type === 'agent.cancel') {
      held = false; m.hold.at(-1).end = e.t; m.notes.at(-1).text = 'stops';
      for (const c of queue) c.cut = e.t;
      queue = [];
    }
    if (e.type === 'caller.resumed' && m.pause) { m.notes.push({ t: m.pause, text: 'pause, still listening', lane: 'caller', w: e.t - m.pause }); m.pause = 0; }
    if (e.type === 'caller.paused') m.pause = e.t;
    if (e.type === 'caller.final') m.pause = 0;
    if (e.type === 'tool.started') m.notes.push({ t: e.t, text: e.tool === 'get_order' ? 'looks up the order' : 'asks for approval', lane: 'agent' });
    if (e.type === 'tool.finished') for (const f of e.facts) if (LABEL[f.field]) m.facts.push({ t: e.t, ...f });
    if (e.type === 'action.state') m.facts.push({ t: e.t, id: 'state', field: 'refund', value: e.state });
    if (e.type === 'turn.trace') m.waits.push({ a: e.t - e.wait_ms, b: e.t, ms: e.wait_ms });
    if (e.type === 'approval.requested') m.ask = e.t;
    if (e.type === 'approval.decided') m.gate = e.t;
    m.end = Math.max(m.end, e.t);
  }
  advance(m.end + 4000);
  m.notes = m.notes.filter(n => n.lane !== 'caller' || n.w > 300);
  m.caller = branch.caller.map(c => ({ ...c, clipData: D.clips[c.clip], env: smooth(D.clips[c.clip].env), words: words(c.text, D.clips[c.clip]) }));
  m.end += 600;
  return m;
}

const played = (m, turn, T) => m.segs.reduce((s, g) => g.c.turn === turn ? s + clamp(T - g.t, 0, g.ms) : s, 0);
/* Where a moment inside a clause sits in time: when it was said, or when it will be if nothing happens. */
function when(m, c, off, T, done) {
  for (const g of m.segs) if (g.c === c && off >= g.off && off < g.off + g.ms && g.t + off - g.off <= T) return g.t + off - g.off;
  return T + Math.max(0, c.q0 + off - done);
}

/* ── drawing ───────────────────────────────────────────────────────────── */

const FONT = '"Schibsted Grotesk",system-ui,sans-serif';
function hill(g, pts, base, dir, fill) {
  if (pts.length < 2) return;
  g.beginPath(); g.moveTo(pts[0][0], base);
  for (let i = 0; i < pts.length - 1; i++) {
    const [x, h] = pts[i], [X, H] = pts[i + 1];
    g.quadraticCurveTo(x, base + dir * h, (x + X) / 2, base + dir * (h + H) / 2);
  }
  g.lineTo(pts.at(-1)[0], base); g.closePath();
  if (fill) g.fill(); else g.stroke();
}

function draw(g, w, h, m, T, o = {}) {
  const small = w < 560, pps = o.pps || clamp(w / 8.5, 128, 168) / 1000, now = w * (o.now || (small ? .56 : .6));
  const axis = h * (o.axis || .47), top = o.hill || clamp(h * .17, 50, 112), size = o.size || (small ? 17 : 21);
  const X = t => now + (t - T) * pps, H = v => v / 99 * top;
  g.clearRect(0, 0, w, h); g.lineJoin = 'round'; g.textBaseline = 'alphabetic';
  const visible = (a, b) => b > -40 && a < w + 40;
  const text = (s, x, y, color, weightOf = 700, px = size) => { g.font = `${weightOf} ${px}px ${FONT}`; g.fillStyle = color; g.fillText(s, x, y); return g.measureText(s).width; };

  // caller, above the line: known only up to now
  g.fillStyle = INK;
  for (const c of m.caller) {
    if (c.t > T || !visible(X(c.t), X(c.t + c.ms))) continue;
    const pts = []; c.env.forEach((v, i) => { const t = c.t + i * STEP; if (t <= T) pts.push([X(t), H(v)]); });
    hill(g, pts, axis, -1, true);
    let edge = -1e9;
    for (const k of c.words || []) {
      if (c.t + k.off > T) break;
      const x = Math.max(X(c.t + k.off), edge);
      edge = x + text(k.w, x, axis - top - 16, INK) + size * .28;
    }
  }

  // agent, below the line: said on the left, written but unsaid on the right
  const spots = [];
  for (const c of m.clauses) {
    if (c.held > T) continue;
    const done = played(m, c.turn, Math.min(T, c.cut)), cutFor = T - c.cut;
    if (cutFor > 700 && done <= c.q0) continue;
    const drop = ease(cutFor / 520), check = calm ? 1 : ease((T - c.ok - 90) / 320);
    let run = [], last = null;
    const flush = solid => { g.fillStyle = PAPER; g.strokeStyle = PAPER; g.lineWidth = 1.5; hill(g, run, axis, 1, solid); run = []; };
    c.env.forEach((v, i) => {
      const off = i * STEP, t = when(m, c, off, T, done), said = c.q0 + off < done;
      if (!said && cutFor > 0) { if (last === true) flush(true); last = null; return; }
      const solid = said || i / c.env.length < check;
      if (last !== null && (last !== solid || (run.length && X(t) - run.at(-1)[0] > pps * STEP * 3))) flush(last);
      if (t - T < 9000) run.push([X(t), H(v)]);
      last = solid;
    });
    if (last !== null) flush(last);
    let edge = -1e9;
    for (const k of c.words) {
      const said = c.q0 + k.off < done;
      if (!said && cutFor > 0 && drop >= 1) continue;
      const x = Math.max(X(when(m, c, k.off, T, done)), edge), y = axis + top + 16 + size * .8 + (!said && cutFor > 0 ? drop * 60 : 0);
      if (x > w + 40) break;
      g.globalAlpha = !said && cutFor > 0 ? 1 - drop : said ? 1 : .55 + .45 * check;
      const ww = text(k.w, x, y, PAPER); g.globalAlpha = 1; edge = x + ww + size * .28;
      for (const a of c.claims) if (k.ch >= a.start - 1 && k.ch < a.end && !spots.some(s => s.a === a)) spots.push({ a, c, x: x + ww / 2, y: y + 6, said, done });
    }
  }

  // the wait is the gap on the tape, so it is measured there
  g.lineWidth = 2; g.strokeStyle = INK;
  for (const q of m.waits) if (q.b <= T && visible(X(q.a), X(q.b))) {
    const a = X(q.a), b = X(q.b), y = axis - 16;
    g.beginPath(); g.moveTo(a, y - 6); g.lineTo(a, y + 6); g.moveTo(a, y); g.lineTo(b, y); g.moveTo(b, y - 6); g.lineTo(b, y + 6); g.stroke();
    const s = (q.ms / 1000).toFixed(1) + ' s'; g.font = `700 ${size * .86}px ${FONT}`;
    text(s, (a + b) / 2 - g.measureText(s).width / 2, y - 10, INK, 700, size * .86);
  }
  for (const n of m.notes) {
    if (n.t > T || (o.plain && /^(asks|looks)/.test(n.text) && n.t > 20000)) continue;
    const px = size * .78, x = X(n.t);
    if (!visible(x, x + 420)) continue;
    if (n.lane === 'struck') {
      const y = axis + top + 16 + size * (o.plain ? 2.3 : 3.5), ww = text(n.text, x, y, PAPER, 500, size), k = calm ? 1 : ease((T - n.t - 250) / 500);
      g.strokeStyle = INK; g.lineWidth = 2; g.beginPath(); g.moveTo(x - 4, y - size * .32); g.lineTo(x - 4 + (ww + 8) * k, y - size * .32); g.stroke();
      text('not said, nothing proves it', x, y + size * 1.15, PAPER, 500, px);
    } else text(n.text, x, n.lane === 'caller' ? axis - 12 : axis + top + 16 + size * 2.2, PAPER, 500, px);
  }

  // threads from a claim to the fact that supports it
  if (o.anchor) for (const s of spots) {
    const end = s.c.q0 + s.c.ms, on = s.done < end && s.done > s.c.q0 - 900;
    const p = on && s.x > 0 && s.x < w ? o.anchor(s.a.fact) : null;
    if (!p) continue;
    g.strokeStyle = PAPER; g.lineWidth = 2; g.globalAlpha = .9;
    g.beginPath(); g.moveTo(s.x, s.y); g.bezierCurveTo(s.x, s.y + 60, p.x, p.y - 70, p.x, p.y); g.stroke();
    g.beginPath(); g.arc(p.x, p.y, 4, 0, 7); g.fillStyle = PAPER; g.fill(); g.globalAlpha = 1;
  }

  // now: a string that the sound itself moves
  const level = (list, at) => { for (const c of list) { const i = Math.floor((at - c.t) / STEP); if (i >= 0 && i < c.env.length) return c.env[i] / 99; } return 0; };
  const mine = at => { for (const s of m.segs) if (at >= s.t && at < s.t + s.ms) return s.c.env[Math.floor((s.off + at - s.t) / STEP)] / 99 || 0; return 0; };
  const y0 = axis - top - size * 2.4, y1 = axis + top + size * 2.4, up = [0, 70, 140].map(d => level(m.caller, T - d)), down = [0, 70, 140].map(d => mine(T - d));
  const held = m.hold.some(k => T >= k.t && T < k.end), ph = (o.clock || 0) / 1000;
  for (let line = 0; line < 3; line++) {
    g.beginPath(); g.globalAlpha = [1, .5, .28][line]; g.lineWidth = line ? 1.5 : 3.5; g.strokeStyle = INK;
    for (let i = 0; i <= 48; i++) {
      const u = i / 48, y = y0 + (y1 - y0) * u, above = u < .5, lv = above ? up : down, v = above ? u * 2 : (u - .5) * 2;
      let dx = 0;
      if (!calm) {
        [1, 2, 3].forEach((n, k) => dx += lv[k] * Math.sin(Math.PI * n * v) * Math.sin(ph * (13 + 9 * n) + line * .9) * [20, 11, 6][k]);
        if (!lv[0] && !held) dx += Math.sin(Math.PI * u) * Math.sin(ph * 1.5 + line) * 2.5;
        if (held && !above) dx = 0;
      }
      i ? g.lineTo(now + dx, y) : g.moveTo(now + dx, y);
    }
    g.stroke();
  }
  g.globalAlpha = 1;
}

/* ── sound ─────────────────────────────────────────────────────────────── */

let ac = null, live = [], buffers = {};
async function sound(ids) {
  ac ??= new (window.AudioContext || window.webkitAudioContext)();
  await ac.resume();
  await Promise.all(ids.filter(i => !buffers[i]).map(async i => {
    const bytes = Uint8Array.from(atob(D.clips[i].mp3), c => c.charCodeAt(0));
    buffers[i] = await ac.decodeAudioData(bytes.buffer);
  }));
}
function hush() { for (const s of live) { s.onended = null; try { s.stop(); } catch { } } live = []; }
function emit(id, at, off, ms) {
  const s = ac.createBufferSource(); s.buffer = buffers[id]; s.connect(ac.destination);
  s.start(at, off / 1000, ms / 1000); live.push(s); return s;
}

/* ── the player ────────────────────────────────────────────────────────── */

const models = { approved: build(D.approved), declined: build(D.declined) };
let M = models.approved, T = POSTER, playing = false, choice = null, base = null, mic = null, frameNo = 0;
const tape = $('tape'), stage = $('stage'), g = tape.getContext('2d');
let W = 0, Hh = 0;
function fit(c, ctx) {
  const r = c.getBoundingClientRect(), d = Math.min(devicePixelRatio || 1, 2);
  if (c.width !== Math.round(r.width * d) || c.height !== Math.round(r.height * d)) { c.width = Math.round(r.width * d); c.height = Math.round(r.height * d); }
  ctx.setTransform(d, 0, 0, d, 0, 0); return [r.width, r.height];
}

const factBox = {};
for (const f of Object.keys(LABEL)) {
  const box = document.createElement('div'), dt = document.createElement('dt'), dd = document.createElement('dd');
  dt.textContent = LABEL[f]; dd.textContent = '\u00a0'; box.append(dt, dd); $('facts').append(box); factBox[f] = { box, dd };
}
const factField = {}; for (const m of Object.values(models)) for (const f of m.facts) factField[f.id] = f.field;
const anchor = id => {
  const b = factBox[factField[id]]?.box; if (!b?.classList.contains('on')) return null;
  const r = b.getBoundingClientRect(), s = stage.getBoundingClientRect();
  return { x: r.left - s.left + 10, y: r.top - s.top - 8 };
};

function stateAt(t) {
  if (mic) return mic.state;
  let s = 'Connecting';
  for (const e of M.ev) {
    if (e.t > t) break;
    s = { 'caller.speaking': 'Listening', 'caller.paused': 'Drafting, in private', 'caller.resumed': 'Listening', 'caller.final': 'Thinking', 'tool.started': 'Looking it up',
      'agent.audio': 'Speaking', 'agent.hold': 'Holding', 'agent.release': 'Speaking', 'agent.cancel': 'Listening', 'agent.done': 'Listening' }[e.type] || s;
  }
  return t >= M.end - 400 ? 'Call ended' : s;
}
const stamp = t => `${Math.floor(t / 60000)}:${String(Math.floor(t / 1000) % 60).padStart(2, '0')}`;
const set = (el, v) => { if (el.textContent !== v) el.textContent = v; };

function interfaceAt(t) {
  const asking = !mic && t >= M.ask + 400 && t <= M.gate && !choice;
  set($('state'), asking && t >= M.gate ? 'Waiting for you' : playing || mic || t !== POSTER ? stateAt(t) : 'Recorded call');
  const latest = {}; if (!mic) for (const f of M.facts) if (f.t <= t) latest[f.field] = f;
  for (const [f, { box, dd }] of Object.entries(factBox)) {
    box.classList.toggle('on', !!latest[f]);
    if (latest[f]) set(dd, String((SHOWN[f] || String)(latest[f].value)));
  }
  $('decide').classList.toggle('off', !asking); $('controls').classList.toggle('off', asking);
  $('seek').value = t; $('seek').style.setProperty('--p', 100 * t / M.end + '%'); set($('clock'), stamp(t));
  set($('play'), playing ? 'Pause' : t >= M.end ? 'Play again' : t === POSTER || !t ? 'Play the call' : 'Continue');
}

function schedule() {
  hush();
  const limit = choice ? Infinity : M.gate;
  const put = (id, t, off, ms) => { if (t + ms <= T || t >= limit) return; const late = Math.max(0, T - t); emit(id, base.ac + Math.max(0, t - T) / 1000, off + late, ms - late); };
  for (const c of M.caller) put(c.clip, c.t, 0, c.ms);
  for (const s of M.segs) put(s.c.clipId, s.t, s.off, s.ms);
}
async function play(from) {
  stopMic(); voiceOff();
  if (from !== undefined) { T = from; if (T < M.ask) choice = null, M = models.approved; }
  if (T >= M.end) { T = 0; choice = null; M = models.approved; }
  try { await sound([...new Set([...Object.values(D.agentClip), ...models.approved.caller.map(c => c.clip), ...models.declined.caller.map(c => c.clip)])]); } catch { ac = null; }
  base = { T, ac: ac ? ac.currentTime + .06 : 0, pf: performance.now() };
  playing = true; if (ac) schedule();
}
function pause() { playing = false; hush(); }
function decide(yes) {
  choice = yes ? 'approved' : 'declined'; M = models[choice];
  if (T >= M.gate || !playing) play(); else if (ac) { base = { T, ac: ac.currentTime + .02, pf: performance.now() }; schedule(); }
}

function frame(ts) {
  requestAnimationFrame(frame);
  if (document.hidden) return;
  if (playing) {
    T = base.T + (ac ? (ac.currentTime - base.ac) * 1000 : performance.now() - base.pf);
    T = Math.max(base.T, T);
    if (!choice && T >= M.gate) { T = M.gate; playing = false; hush(); }
    if (T >= M.end) { T = M.end; pause(); }
  }
  if (mic) mic.tick();
  if (stage.getBoundingClientRect().bottom < 0) return;
  [W, Hh] = fit(tape, g);
  draw(g, W, Hh, mic ? mic.model : M, mic ? mic.T : T, { clock: ts, anchor: mic ? null : anchor });
  if (frameNo++ % 3 === 0) interfaceAt(T);
}

$('play').onclick = () => playing ? pause() : play(T === POSTER ? 0 : undefined);
$('seek').max = M.end;
$('seek').oninput = e => { const on = playing; pause(); stopMic(); T = +e.target.value; if (T < M.ask) { choice = null; M = models.approved; } else if (!choice && T > M.gate) choice = 'approved'; if (on) play(); };
$('yes').onclick = () => decide(true); $('no').onclick = () => decide(false);

/* ── microphone: the caller's half, live, with the simplest possible turn rule ── */

async function startMic() {
  pause();
  try {
    const media = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    ac ??= new AudioContext(); await ac.resume();
    const an = ac.createAnalyser(), buf = new Float32Array(1024); an.fftSize = 1024; ac.createMediaStreamSource(media).connect(an);
    const line = { t: 0, ms: 1e9, env: [], words: [] }, t0 = performance.now();
    const s = mic = { media, T: 0, state: 'Listening', quiet: 0, loud: 0, floor: .01, model: { ...build({ events: [], caller: [] }), caller: [line], pause: 0 } };
    s.tick = () => {
      s.T = performance.now() - t0; an.getFloatTimeDomainData(buf);
      const rms = Math.hypot(...buf) / 32;
      while (line.env.length * STEP < s.T) {
        const on = rms > Math.max(.012, s.floor * 3); if (!on) s.floor = s.floor * .97 + rms * .03;
        line.env.push(clamp(rms * 620, 0, 99));
        if (on) { s.loud += STEP; s.quiet = 0; if (s.loud > 90) s.state = 'Listening'; } else s.quiet += STEP;
        if (s.loud > 90 && s.quiet >= 700) { s.model.notes.push({ t: s.T, text: 'your turn ended', lane: 'agent' }); s.state = 'Would answer now'; s.loud = 0; }
      }
    };
    set($('mic'), 'Stop microphone'); set($('note'), 'Your voice is drawn here and goes nowhere else. This preview waits for 0.7 seconds of silence; the full design also asks a turn model whether the sentence sounded finished.');
  } catch { set($('note'), 'The microphone is not available here. Open this page from your own machine (see blueprint/README.md) and allow access.'); }
}
function stopMic() { if (!mic) return; mic.media.getTracks().forEach(t => t.stop()); mic = null; set($('mic'), 'Try your microphone'); }
$('mic').onclick = () => mic ? stopMic() : startMic();

/* ── four moments, drawn by the same function ──────────────────────────── */

const at = (type, n = 0) => models.approved.ev.filter(e => e.type === type)[n].t;
const MOMENTS = [
  { from: at('caller.speaking') - 300, show: at('caller.resumed', 1) + 250, title: 'It works while you pause', text: 'The caller stops for breath. The order is looked up in that gap, and nothing is said until the sentence is finished.' },
  { from: at('agent.hold') - 1500, show: at('agent.release') + 700, title: '“Okay” does not cut it off', text: 'The agent holds its place for a moment, hears a nod and carries on from the same word.' },
  { from: at('agent.hold', 1) - 1800, show: at('agent.cancel') + 1100, title: '“No” does', text: 'It stops, drops the rest, and remembers only the words that were heard.' },
  { from: at('caller.final', 1) - 1900, show: at('clause.replaced') + 1700, title: 'It may not claim a refund', text: 'The model wrote that the money was sent. Nothing proves it, so the caller hears the recorded state instead.' },
];
$('moments').innerHTML = MOMENTS.map((_, i) => `<li><button data-i="${i}"><canvas aria-hidden="true"></canvas><h3></h3><p></p><span>Play from here</span></button></li>`).join('');
[...$('moments').children].forEach((li, i) => {
  li.querySelector('h3').textContent = MOMENTS[i].title; li.querySelector('p').textContent = MOMENTS[i].text;
  li.querySelector('button').onclick = () => { scrollTo({ top: 0 }); pause(); play(MOMENTS[i].from); };
});
function crops() {
  document.querySelectorAll('#moments canvas').forEach((c, i) => {
    const x = c.getContext('2d'), [w, h] = fit(c, x);
    draw(x, w, h, models.approved, MOMENTS[i].show, { pps: .122, now: .8, axis: i === 3 ? .34 : .5, hill: 40, size: 15, plain: true });
  });
}

/* ── sentences ─────────────────────────────────────────────────────────── */

const FIELD = { total: 'the amount on the order', payment: 'the payment record', order_id: 'the order number', return_window: 'the return window', refund: 'the refund record' };
function explain(s) {
  if (s.speak && !s.claims.length) return ['Spoken', 'It is a question or an offer. It states nothing that could be false.'];
  if (s.speak) return ['Spoken', 'Matches ' + s.claims.map(c => c.fact ? `${FIELD[c.fact[0]] || c.fact[0]} (${c.fact[1]})` : 'the record').join(' and ') + '.'];
  const bad = s.claims.find(c => c.support !== 'supported');
  const why = bad?.support === 'contradicted' ? `The record says ${bad.fact[1]}.` : bad ? 'No refund is on record.' : 'It states something, and no fact on record covers it.';
  return ['Not spoken', `${why} The caller hears: “${s.instead}”`];
}
function show(i) {
  const s = D.sentences[i], p = document.createElement('p'), [v, why] = explain(s);
  p.className = 'say' + (s.speak ? '' : ' no');
  let at = 0;
  for (const c of [...s.claims].sort((a, b) => a.start - b.start)) {
    if (c.start < at) continue;
    const k = document.createElement('mark'); k.textContent = s.text.slice(c.start, c.end); if (c.support !== 'supported') k.className = 'bad';
    p.append(s.text.slice(at, c.start), k); at = c.end;
  }
  p.append(s.text.slice(at));
  const a = document.createElement('p'), b = document.createElement('p'); a.className = 'verdict'; a.textContent = v; b.textContent = why;
  $('result').replaceChildren(p, a, b);
  if (!calm) p.animate([{ opacity: 0, transform: 'translateY(14px)' }, { opacity: 1, transform: 'none' }], { duration: 280, easing: 'cubic-bezier(.22,.8,.25,1)' });
  [...$('list-s').children].forEach((x, j) => x.setAttribute('aria-pressed', i === j));
}
D.sentences.forEach((s, i) => { const b = document.createElement('button'); b.textContent = s.text; b.onclick = () => show(i); $('list-s').append(b); });
show(1);

/* ── voices ────────────────────────────────────────────────────────────── */

/* medians over six support sentences on two CPU cores; see docs/blueprint/03-research-and-model-choices.md */
const MEASURED = { af_heart: ['American, female', '1.3%', '0.41'], am_michael: ['American, male', '1.3%', '0.42'], bf_emma: ['British, female', '6.3%', '0.42'] };
let talking = null;
function voiceOff() { if (talking) { hush(); talking.setAttribute('aria-pressed', false); talking = null; } }
const shape = env => { const e = smooth(env), n = e.length; return `M0 72${e.map((v, i) => `L${(i / (n - 1) * 1000).toFixed(1)} ${(72 - v / 99 * 70).toFixed(1)}`).join('')}L1000 72Z`; };
for (const v of D.voices) {
  const b = document.createElement('button'), [who, err, speed] = MEASURED[v.id], clip = D.clips[v.clip]; b.className = 'voice'; b.setAttribute('aria-pressed', false);
  b.innerHTML = `<span><b></b><i>${who}</i></span><svg viewBox="0 0 1000 72" preserveAspectRatio="none" aria-hidden="true"><path d="${shape(clip.env)}"/></svg><span class="hide"><span class="big">${err}</span><i>of words misheard</i></span><span><span class="big">${speed} s</span><i>to make 1 s of speech</i></span>`;
  b.querySelector('b').textContent = v.name; b.setAttribute('aria-label', `Play the voice ${v.name}`);
  b.onclick = async () => {
    const same = talking === b; pause(); voiceOff(); if (same) return;
    await sound([v.clip]); talking = b; b.setAttribute('aria-pressed', true);
    emit(v.clip, ac.currentTime, 0, clip.ms).onended = voiceOff;
  };
  $('list').append(b);
}

/* ── the call as text ──────────────────────────────────────────────────── */

const heard = {}; for (const e of M.ev) if (e.type === 'agent.cancel') heard[e.turn_id] = e.heard;
const lines = []; for (const e of M.ev) {
  if (e.type === 'caller.final') lines.push(['Caller', e.text]);
  if (e.type === 'clause.replaced') lines.push(['Not said', e.draft]);
  if (e.type === 'agent.audio' && !heard[e.turn_id]) lines.push(['Agent', e.text]);
  if (e.type === 'agent.cancel') lines.push(['Agent', e.heard + ' (interrupted)']);
  if (e.type === 'approval.decided') lines.push(['Staff', 'Approves the refund.']);
}
for (const [who, what] of lines) { const li = document.createElement('li'), b = document.createElement('b'); b.textContent = who; li.append(b, ' ' + what); $('text').append(li); }

const onSize = new ResizeObserver(crops); onSize.observe($('moments'));
document.fonts?.ready.then(crops);
requestAnimationFrame(frame);
window.console_ = { seek: t => { pause(); T = t; }, get T() { return T; }, get choice() { return choice; } };   // for tests
}
