/* The studio: assistants and their voices, calls while they happen, and calls that are over.

   The look, the light forms and the screens come from "Blue Moon Voice". What was sample data there is the
   real engine here: a change to an assistant changes its next call, and everything that moves is moved by sound
   that is being spoken. stage.js and people.js draw the forms and are used as they were. */

import { Call, timing, waited } from '../call.js';
import { Recording, Tone } from '../audio.js';
import { levels, socket } from '../line.js';
import { Mine, Watch, deed } from './feed.js';
import { Picture } from './picture.js';
import { COL, Lights, PLAIN, ico, isDark, moment, printOf, room, shape, still } from './lights.js';
import { Facts, money } from './facts.js';
import { Analytics } from './analytics.js';
import { keepAsTest, openTests } from './tests.js';

const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)], root = document.documentElement, did = d => `<div class="did">${ico(d[0])}<span>${esc(d[1])}</span></div>`, view = $('#view');
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`), mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const day = v => new Date(v + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'long' }), listed = l => l.length > 1 ? l.slice(0, -1).join(', ') + ' and ' + l.at(-1) : l[0] || '';
/* ── what the server knows ── */
let W = { assistants: [], voices: [], orders: [], hears: [], thinks: [], speaks: [], customer: '' }, desk = { calls: [], waiting: [], decided: [] }, calls = [], keeps = 12, online = false;
const api = async (path, way = 'GET', body) => {
  let r; try { r = await fetch(new URL('../api/' + path, import.meta.url), { method: way, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body && JSON.stringify(body) }); } catch { throw Error('The server does not answer. Is it still running?'); }
  if (!r.ok) throw Error((await r.json().catch(() => ({}))).detail || 'That did not work. Try again.'); return r;
};
const men = () => W.assistants, man = id => id === 'draft' ? draft : men().find(m => m.id === id), voice = id => W.voices.find(v => v.id === id) || W.voices[0];
async function save(m, change) { const now = await (await api('assistants/' + m.id, 'PUT', { ...m, ...change })).json(); Object.assign(m, now); return m; }
async function loadCalls() { try { ({ calls, keeps } = await (await api('calls')).json()); } catch { return; } if (route === 'calls') go(true); if (route === 'analytics') analytics.load(); if (route === 'assistants') paintHead(); if (route === 'live' && feed?.over) paintLive(true); }

function staff() {
  const ws = socket('ws/staff');
  ws.onopen = () => { if (!online && W.assistants.length) loadCalls(); online = true; };
  ws.onmessage = m => { const then = desk.calls.length; desk = JSON.parse(m.data); paintOdd(); if (then > desk.calls.length) loadCalls(); pickUp(); paintHead(); paintLive(); };
  ws.onclose = () => { online = false; setTimeout(staff, 1500); }; decide = (id, yes) => ws.send(JSON.stringify({ type: 'approval.decide', action_id: id, approve: yes }));
}
let decide = () => { };

/* ── the call on the screen ── */
let feed = null, draft = null; const analytics = new Analytics({ api, men: () => W.assistants, ring: () => `#${men()[0]?.id || 'assistants'}-try` });
const hooks = {
  event(f, e) { if (f !== feed) return; if (e.type === 'agent.done' && f.ask) { f.send('caller.typed', { text: f.ask }); f.ask = ''; } paintLive(['session.started', 'watch.start', 'deaf', 'person.joined', 'person.left'].includes(e.type)); if (e.type === 'session.started' || e.type === 'watch.start') paintHead(); },
  ended(f) { if (f !== feed) return; f.seconds = f.clock() / 1000; paintLive(true); paintHead(); },
};
const onCall = () => feed && !feed.over && feed.assistant ? feed : null;
function pickUp() { if (feed && !feed.over) return; const next = desk.calls.find(c => c.id !== feed?.id); if (next) follow(next.id); }
function follow(id) { if (feed?.id === id && !feed.over) return; feed?.close?.(); feed = new Watch(id, hooks); paintLive(true); }
async function ring(m, mic, ask) { hush(); feed?.close?.(); feed = new Mine(hooks); feed.ask = ask; feed.name = W.customer; location.hash = 'live'; paintLive(true); await feed.open(mic && !W.typing_only, { assistant: m.id }); }

const lights = new Lights({ man: id => man(id), v: m => voice(m.base).v, call: () => onCall(), hear: (id, B) => solo.id === id && solo.src ? solo.pic.at((solo.ac.currentTime - solo.t0) * 1000, B) : undefined }), cores = lights.cores;

/* ── a voice outside a call: "Hear" ── */
const solo = { id: null, tmp: new Float32Array(14), had: new Map() };
function hush() { solo.turn = (solo.turn || 0) + 1; try { solo.src?.stop(); } catch { } solo.src = solo.id = null; solo.wait = false; paintPlay(); }
async function hear(m) {
  hush(); const my = solo.turn, key = JSON.stringify([m.base, m.greet, m.here, m.c.pitch, m.c.pace]); const ac = solo.ac ??= new AudioContext(); ac.resume(); solo.id = m.id; solo.wait = true; paintPlay();
  let pcm = solo.had.get(key); if (!pcm) try { pcm = new Int16Array(await (await api('hear', 'POST', m === draft ? { ...m, name: m.name.trim() || voice(m.base).name, business: m.business.trim() || 'your business' } : m)).arrayBuffer()); solo.had.set(key, pcm); } catch (e) { if (solo.turn === my) { hush(); toast(e.message); } return; }
  if (solo.turn !== my) return; const t = solo.tone = new Tone(ac, ac.destination), b = ac.createBuffer(1, pcm.length, 24000), ch = b.getChannelData(0), s = ac.createBufferSource(); t.set(m.c); for (let i = 0; i < ch.length; i++) ch[i] = pcm[i] / 32768; t.breathe(ch);
  s.buffer = b; s.connect(t.input); s.start(solo.t0 = ac.currentTime + .03); s.onended = () => { if (solo.turn === my) hush(); }; solo.src = s; solo.pic = Picture.of(pcm, 24000); solo.wait = false; paintPlay();
}
function paintPlay() { $$('[data-hear]').forEach(b => { const on = solo.id === b.dataset.hear, say = on ? solo.wait ? 'One moment' : 'Stop' : b.dataset.say; if (b.dataset.now === say) return; b.dataset.now = say; b.innerHTML = ico(on ? 'stop' : 'play') + esc(say); }); }

/* ── screens ── */
const GATES = ['Hears', 'Understands', 'Checks', 'Speaks'], hearBtn = (id, say, cls = '') => `<button class="btn ${cls}" type="button" data-hear="${id}" data-say="${esc(say)}">${ico('play')}${esc(say)}</button>`;
const JOBS = [['Answers questions about the business', { orders: false, refunds: false }, 'only answers questions about the business'], ['Looks up orders', { orders: true, refunds: false }, 'looks up orders'], ['Looks up orders and asks for refunds', { orders: true, refunds: true }, 'looks up orders and asks a colleague to approve refunds']], jobOf = m => JOBS[m.orders ? m.refunds ? 2 : 1 : 0];
const speaks = m => W.voices.filter(b => m.lang !== 'hi' || b.hindi), withLang = (m, lang) => lang === 'hi' && !voice(m.base).hindi ? { lang, base: W.voices.find(b => b.hindi).id } : { lang };
const voices = m => speaks(m).map(b => `<button type="button" class="chip" data-base="${b.id}" aria-pressed="${b.id === m.base}"><span><b>${esc(b.name)}</b><small>${esc(m.lang === 'hi' ? 'Hindi' : b.speaks)}</small></span></button>`).join(''), swatches = cur => Object.keys(COL).map(k => `<button type="button" data-col="${k}" aria-pressed="${k === cur}" aria-label="${k}" style="--c:${COL[k][isDark() ? 0 : 1]}"></button>`).join('');
const PAGES = {
  assistants() {
    return `<section class="home"><div class="lead">${headHTML()}</div><div class="row" id="row">${men().map((m, i) => `<article class="who"><a href="#${m.id}" aria-label="Open ${esc(m.name)}"><span class="slot" data-core="${m.id}" data-i="${i}"></span><b>${esc(m.name)}</b><span class="small">${esc(m.business[0].toUpperCase() + m.business.slice(1))}</span></a>${hearBtn(m.id, 'Hear')}</article>`).join('')}<article class="who add"><a href="#new"><span class="slot"><span>${ico('plus')}</span></span><b>New assistant</b><span class="small">Pick a voice and a job</span></a></article></div><div class="pager" aria-hidden="true">${men().map((_, i) => `<i${i ? '' : ' class="on"'}></i>`).join('')}<i></i></div></section>`;
  },
  one(m, tab) {
    const c = m.c, sl = (k, n, lo, hi, a, b, st) => `<label class="sl"><span>${n}<output id="o-${k}"></output></span><input type="range" id="s-${k}" data-c="${k}" min="${lo}" max="${hi}" step="${st}" value="${c[k]}"><span><em>${a}</em><em>${b}</em></span></label>`, ed = (k, t) => `<span role="button" tabindex="0" data-ed="${k}">${esc(t)}</span>`, part = (k, id) => W[k].find(o => o.id === id && o.ready) || W[k].find(o => o.id === W.defaults[k]), facts = m.knows.split(/\n+|(?<=[.!?])\s+/).filter(Boolean).length, hindi = m.lang === 'hi', local = W.speaks.find(s => s.id === 'kokoro');
    const P = {
      voice: () => `${sl('pitch', 'Pitch', -4, 4, 'Lower', 'Higher', .5)}${sl('pace', 'Pace', .8, 1.25, 'Slower', 'Quicker', .01)}${sl('warm', 'Warmth', -1, 1, 'Crisp', 'Warm', .05)}${sl('breath', 'Breath', 0, 1, 'Clear', 'Breathy', .05)}<div class="part"><h2>Base voice</h2><div class="vo">${voices(m)}</div></div><div class="part"><h2>Colour</h2><div class="sw">${swatches(m.col)}</div></div>${local?.ready && m.base !== 'abby' && !hindi ? `<div class="part"><label class="op"><input type="checkbox" id="here"${m.here ? ' checked' : ''}><span>Make this voice on this computer<small>Slower to start, but the words stay here.</small></span></label></div>` : ''}<div class="part"><button class="btn" type="button" data-do="reset">Reset the sliders</button></div>`,
      job: () => `<div class="job"><p>${ed('name', m.name)} answers calls for ${ed('business', m.business)}, and opens with ${ed('greet', `“${m.greet}”`)}</p><p>${esc(m.name)} ${ed('can', jobOf(m)[2])}, and knows ${ed('knows', facts ? `${facts} ${facts > 1 ? 'things' : 'thing'} about the business` : 'nothing else about the business yet')}.</p><p>${esc(m.name)} ${hindi ? `speaks ${ed('lang', 'Hindi')} and also understands English. It hears with Whisper large v3 turbo on Groq` : `speaks ${ed('lang', 'English')}, hears with ${ed('hears', part('hears', m.hears).label)}`} and thinks with ${ed('thinks', part('thinks', m.thinks).label)}.</p></div><p class="small below">Tap anything underlined to change it. The next call follows it.</p><p class="small below">An amount, a date or a promise is only spoken if a record or your own notes prove it. Callers can always ask for a person.</p>${m.id === 'mava' ? '' : `<div class="part"><button class="btn" type="button" data-do="remove">Remove ${esc(m.name)}</button></div>`}`,
      try: () => `<h2>Call ${esc(m.name)}</h2><p class="soft gap">${m.orders ? W.customer ? `You are ${esc(W.customer)}, a customer with these orders.` : 'You call as somebody who is not signed in. Orders open with a customer\'s own link or a code.' : `You are ${esc(W.customer)}, a customer.`}</p>${m.orders ? `<ul class="orders">${W.orders.map(o => `<li><b>${esc(o.order_id)}</b>${esc(o.note)}</li>`).join('')}</ul>` : ''}<div class="two"><button class="btn main" type="button" data-do="ring"${W.cannot ? ' disabled' : ''}>${ico('phone')}${W.typing_only ? 'Call and type' : 'Call with the microphone'}</button>${W.typing_only ? '' : `<button class="btn" type="button" data-do="type"${W.cannot ? ' disabled' : ''}>Call and type</button>`}</div>${W.cannot ? `<p class="err">${esc(W.cannot)}</p>` : ''}${W.cannot ? '' : `<div class="part"><h2>Or ask something right away</h2><div class="chips">${questions(m).map(q => `<button class="chip" type="button" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div></div>`}<p class="small below">Your customers call ${esc(m.name)} on <a href="../${m.id === 'mava' ? '' : '?to=' + m.id}" target="mava-call">this page</a>.</p>` };
    return `<section class="one"><div class="left"><div class="hd"><h1 tabindex="-1">${esc(m.name)}</h1><p class="soft">${esc(m.business[0].toUpperCase() + m.business.slice(1))}</p></div><div class="slot" id="big" data-core="${m.id}" data-k=".33"></div><div class="ctl">${hearBtn(m.id, 'Hear the voice', 'main')}</div><p class="odd mid" id="odd"></p></div>
    <div class="panel"><nav class="tabs" aria-label="${esc(m.name)}">${[['voice', 'Voice', ''], ['job', 'Job', '-job'], ['try', 'Try a call', '-try']].map(t => `<a href="#${m.id}${t[2]}"${t[0] === tab ? ' aria-current="page"' : ''}>${t[1]}</a>`).join('')}</nav>${P[tab]()}</div></section>`;
  },
  live: () => '<section class="live" id="live"></section>',
  calls() {
    const p = calls.filter(c => c.person).length; if (!calls.length) return `<section class="calls"><div class="quiet"><h1 tabindex="-1">${keeps ? 'No calls yet' : 'Calls are not kept'}</h1><p class="soft">${keeps ? 'A finished call appears here, with both voices, until the server stops.' : 'The server was started with LIVE_KEEP_CALLS=0.'}</p><a class="btn main" href="#${men()[0]?.id || 'assistants'}-try">${ico('phone')}Try a call</a><a class="btn" href="#call-sample">${ico('play')}Hear a recorded call</a><a class="btn" href="#tests">${ico('shield')}Tests</a></div></section>`;
    return `<section class="calls"><div class="lead"><h1 tabindex="-1">${calls.length === 1 ? 'One recent call' : `${calls.length} recent calls`}</h1><p>${p ? `${p === 1 ? 'One' : p} needed a person. ` : ''}The last ${keeps} stay here until the server stops.</p></div><div class="tools2"><a class="chip" href="#tests">${ico('shield')}Tests</a><div class="chips" role="group" aria-label="Show">${['All', 'Settled', 'Needed a person'].map((t, i) => `<button class="chip" type="button" data-f="${i}" aria-pressed="${i === filter}">${t}</button>`).join('')}</div></div><div class="list" id="list"></div></section>`;
  },
  analytics: () => '<section class="nums" id="nums"></section>',
  tests: () => '<section class="calls" id="tests"><p class="soft">Running the tests</p></section>',
  call: () => '<section class="call" id="call"><p class="soft">Opening the recording</p></section>',
  new() {
    draft ||= { id: 'draft', name: '', business: '', base: 'joan', col: 'gold', c: { ...PLAIN }, orders: false, refunds: false, knows: '', lang: 'en', knows_hi: '', here: false, hears: '', thinks: '' }; draft.greet = greeting(draft);
    return `<section class="one"><div class="left"><div class="hd"><h1 tabindex="-1">New assistant</h1><p class="soft">Choose how it sounds and what it does.</p></div><div class="slot" id="big" data-core="draft" data-k=".33"></div><div class="ctl">${hearBtn('draft', 'Hear the voice')}</div></div><form class="panel" id="make"><h2>Language</h2><div class="chips gap">${LANGS.map(([id, label]) => `<button type="button" class="chip" data-lang="${id}" aria-pressed="${id === draft.lang}"${id === 'hi' && W.hindi ? ` disabled title="${esc(W.hindi)}"` : ''}>${label}</button>`).join('')}</div><div class="part"><h2>Voice</h2><div class="vo">${voices(draft)}</div></div><div class="part"><h2>Colour</h2><div class="sw">${swatches(draft.col)}</div></div><label class="fld">Name<input id="n-name" autocomplete="off" maxlength="24" value="${esc(draft.name)}" placeholder="Asha"></label><label class="fld">Business<input id="n-business" autocomplete="off" maxlength="40" value="${esc(draft.business)}" placeholder="Asha Dental"></label><div class="part"><h2>Job</h2><div class="chips">${JOBS.map((j, i) => `<button type="button" class="chip" data-job="${i}" aria-pressed="${j === jobOf(draft)}">${j[0]}</button>`).join('')}</div></div><label class="fld">What it should know<textarea id="n-knows" rows="5" maxlength="1500" placeholder="We are open Monday to Saturday, 9 am to 7 pm. A check-up costs $40.">${esc(draft.knows)}</textarea></label>${draft.lang === 'hi' ? `<label class="fld">The same in Hindi<textarea id="n-knows_hi" rows="4" maxlength="3000" lang="hi" placeholder="हम सोमवार से शनिवार, सुबह 9 से शाम 7 बजे तक खुले हैं।">${esc(draft.knows_hi)}</textarea></label>` : ''}<p class="small">One fact per sentence${draft.lang === 'hi' ? ', and in Hindi one on each line' : ''}. The assistant repeats them in your words and adds nothing.</p><p class="err" id="n-err" role="alert" hidden></p><div class="part"><button class="btn main" type="submit">Create assistant</button></div></form></section>`;
  },
};
const greeting = d => `Hello, ${d.business.trim() || 'your business'}. This is ${d.name.trim() || voice(d.base)?.name || 'Asha'}, an automated assistant. How can I help?`;
function questions(m) { const q = []; if (m.lang === 'hi') return [...(m.orders ? ['मेरा डेस्क लैंप कहाँ है?', m.refunds ? 'हेडफ़ोन के पैसे वापस चाहिए।' : 'हेडफ़ोन का पेमेंट हुआ या नहीं?'] : []), 'किसी इंसान से बात करनी है।']; if (m.orders) q.push('Where is my desk lamp?', m.refunds ? 'I want my money back for the headphones.' : 'Did my payment for the headphones go through?'); if (/\bopen\b/i.test(m.knows)) q.push('When are you open?'); if (/[$₹€£]\s?\d/.test(m.knows)) q.push('What does it cost?'); return [...q, 'Can I talk to a person?']; }
function headHTML() { const f = onCall(), free = men().filter(m => m.id !== f?.assistant.id).map(m => m.name), n = calls.length, p = calls.filter(c => c.person).length, w = desk.waiting.length; return `<h1 tabindex="-1" id="hl">${f ? `${esc(f.assistant.name)} is on a call.` : free.length > 1 ? 'Everyone is ready for the next call.' : `${esc(free[0] || '')} is ready for the next call.`}</h1><p id="hs">${w ? `${w === 1 ? 'A refund waits' : `${w} refunds wait`} for your decision. <a href="#live">Decide</a>` : f ? `<a href="#live">${f.mine ? 'Back to the call' : 'Watch the call'}</a>` : n ? `${n === 1 ? 'One recent call' : `${n} recent calls`}${p ? n === 1 ? ', and it needed a person' : `, ${p === 1 ? 'one' : p} needed a person` : ''}.` : 'Open an assistant to change its voice or to try a call.'}</p>${desk.trouble ? `<p class="odd">${esc(desk.trouble)}</p>` : ''}`; }

/* ── going from screen to screen ── */
let route = '', P = {}, filter = 0;
function go(same) {
  const h = decodeURIComponent(location.hash.slice(1)) || 'assistants', [id, tab] = h.split('-'), m = id !== 'draft' && man(id), prev = route; route = h; const sameMan = m && P.m === m; same = same === true; P = { m, tab: m ? (tab === 'job' || tab === 'try' ? tab : 'voice') : '' }; if (!sameMan && !same) hush(); if (!same || id !== 'call') pauseRec(); 
  const page = m ? 'one' : id === 'call' ? 'call' : PAGES[id] && id !== 'one' ? id : 'assistants'; if (page === 'assistants' || page === 'analytics') route = page; view.innerHTML = PAGES[page](m, P.tab); paintNav(); if (!same) { if (!(sameMan && innerWidth <= 820)) scrollTo({ top: 0, behavior: 'instant' }); if (prev) view.querySelector('h1')?.focus({ preventScroll: true }); }
  paintOdd(); if (m && P.tab === 'voice') outs(); if (page === 'live') paintLive(true); if (page === 'calls') paintList(); if (page === 'call') openCall(tab); if (page === 'tests') openTests($('#tests'), api, toast); if (page === 'analytics') { if (tab === 'example') analytics.example = true; analytics.open($('#nums')); } paintPlay();
  const row = $('#row'); if (row) row.onscroll = () => { const i = Math.round(row.scrollLeft / (row.scrollWidth - row.clientWidth) * men().length); $$('.pager i').forEach((d, j) => d.classList.toggle('on', i === j)); }; spinBig();
}
function paintNav() { const key = P.m ? 'assistants' : route.startsWith('call') || route === 'tests' ? 'calls' : PAGES[route] ? route : 'assistants'; $$('#nav a').forEach(a => a.dataset.n === key ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')); const l = $('#nav [data-n=live]'), on = !!onCall() || desk.calls.length > 0, want = desk.waiting.length > 0 || desk.calls.some(c => c.wants_person); l.innerHTML = 'Live' + (on || want ? `<i class="dot${want ? ' want' : ''}"></i>` : ''); mark(); }
function paintOdd() { const o = $('#odd'); if (o) o.textContent = desk.trouble || ''; }
function mark() { const a = $('#nav [aria-current]'), k = $('#mark'); if (!a) return; k.style.width = a.offsetWidth + 'px'; k.style.transform = `translateX(${a.offsetLeft}px)`; }
function paintHead() { const l = $('.home .lead'); if (l) { const now = headHTML(); if (l.dataset.now !== now) { l.dataset.now = now; l.innerHTML = now; } } paintNav(); }
function outs() { const c = P.m.c, pc = v => Math.round(Math.abs(v) * 100) + '%', say = { pitch: c.pitch ? `${c.pitch > 0 ? '+' : '−'}${Math.abs(c.pitch)} semitones` : 'Unchanged', pace: Math.abs(c.pace - 1) > .005 ? pc(c.pace) : 'Unchanged', warm: c.warm ? (c.warm > 0 ? '+' : '−') + pc(c.warm) : 'Unchanged', breath: c.breath ? pc(c.breath) : 'None' }; for (const k in say) { const i = $('#s-' + k), z = { pitch: 50, pace: (1 - .8) / .45 * 100, warm: 50, breath: 0 }[k]; i.value = c[k]; $('#o-' + k).textContent = say[k]; i.style.setProperty('--p', (c[k] - i.min) / (i.max - i.min) * 100 + '%'); i.style.setProperty('--z', z + '%'); i.setAttribute('aria-valuetext', say[k]); } }

/* ── live ── */
function wish(r) { const o = r.order || {}; return `<div class="wish" data-a="${r.action_id}"><div><p>${esc(r.name)} wants ${money(r.amount, o.currency)} back for the ${esc((o.item || 'order ' + r.order_id).toLowerCase())}.</p><p class="small">${[`Order ${esc(r.order_id)}`, o.payment === 'captured' && 'payment received', o.delivered_on && `delivered on ${day(o.delivered_on)}`, o.return_window && `return window ${esc(o.return_window)}`].filter(Boolean).join(', ')}</p></div>${(r.photos || []).length ? `<div class="seen">${r.photos.map((p, i) => `<a href="../api/photos/${p}" target="_blank" rel="noopener"><img src="../api/photos/${p}" alt="Photo ${i + 1} from ${esc(r.name)}"></a>`).join('')}</div>` : ''}<button class="btn main" type="button" data-yes="${r.action_id}">${r.by_hand ? 'I have paid back' : 'Pay back'} ${money(r.amount, o.currency)}</button><button class="btn" type="button" data-no="${r.action_id}">Decline</button></div>`; }
function paintLive(all) {
  const s = $('#live'); if (!s) return; const f = feed, others = desk.calls.filter(c => c.id !== f?.id), state = !f ? 'quiet' : f.over ? 'over' : f.assistant ? 'on' : 'wait', open = desk.waiting, key = [state, f?.id, state === 'on' ? '' : JSON.stringify([open, desk.trouble, calls.some(c => c.id === f?.id)])].join('|');
  if (state !== 'on') {
    if (s.dataset.key === key && !all) return; s.dataset.key = key;
    if (state === 'wait') s.innerHTML = '<div class="quiet"><h1 tabindex="-1">Connecting</h1></div>';
    else if (state === 'quiet') s.innerHTML = `<div class="quiet"><h1 tabindex="-1">${open.length ? 'Nobody is calling, but a decision is waiting' : 'Nobody is calling'}</h1>${open.length && desk.trouble ? `<p class="odd">${esc(desk.trouble)}</p>` : ''}${open.map(wish).join('') || '<p class="soft">The next call shows up here by itself.</p>'}<div class="chips mid">${men().slice(0, 4).map(m => `<a class="btn${open.length ? '' : ' main'}" href="#${m.id}-try">${ico('phone')}Call ${esc(m.name)}</a>`).join('')}</div></div>`;
    else { const kept = calls.some(c => c.id === f.id); s.innerHTML = `<div class="quiet"><h1 tabindex="-1">${esc(f.why || 'The call has ended')}</h1><p class="soft">${f.assistant ? `${esc(f.assistant.name)} and ${esc(f.name)} talked for ${mmss(f.seconds || 0)}.` : 'The line never opened.'}</p>${f.acts?.length ? `<div class="sum">${f.acts.map(a => did([a.icon, a.text])).join('')}</div>` : ''}${open.map(wish).join('')}<div class="chips mid">${kept ? `<a class="btn main" href="#call-${f.id}">${ico('play')}Open the recording</a>` : ''}${f.assistant ? `<a class="btn" href="#${f.assistant.id}-try">${ico('phone')}Call ${esc(f.assistant.name)}</a>` : ''}</div></div>`; }
    return;
  }
  if (s.dataset.key !== key) {
    s.dataset.key = key; rowsOf.clear(); lights.wire.ring = -2; 
    s.innerHTML = `<div class="hd"><h1 tabindex="-1">${f.mine ? `You are talking to ${esc(f.assistant.name)}` : `${esc(f.name)} is talking to ${esc(f.assistant.name)}`}</h1><span class="time num" id="lt"></span></div><div class="wire"><i data-head></i><div class="str" data-stream>${GATES.map(g => `<span class="gate">${g}</span>`).join('')}</div><i data-core="${f.assistant.id}" data-k=".34"></i></div><div class="names"><div><b>${f.mine ? 'You' : esc(f.name)}</b>${f.mine ? `as ${esc(f.name)}` : 'Caller'}</div><div id="other"></div></div><dl class="facts" id="facts" hidden></dl><div class="talk" id="talk" aria-live="off"></div><div id="wishes"></div><div class="bar" id="bar"></div>`; record = new Facts($('#facts')); paintBar();
  } else if (all) paintBar();
  const w = $('#wishes'), here = open.filter(r => r.call_id === f.id), ids = here.map(r => r.action_id + (r.photos || [])).join() + (here.length ? desk.trouble || '' : ''); if (w.dataset.ids !== ids) { w.dataset.ids = ids; const t = $('#talk'), low = t.scrollHeight - t.scrollTop - t.clientHeight < 90; w.innerHTML = (here.length && desk.trouble ? `<p class="odd">${esc(desk.trouble)}</p>` : '') + here.map(wish).join(''); if (low) t.scrollTop = 1e6; }
  const other = others.filter(c => !f.mine || c.id !== f.id).length, o = $('#bar [data-do=next]'); if (o) { o.hidden = !other || f.mine; o.textContent = other > 1 ? `${other} more calls` : 'Another call'; } paintTalk(f);
}
function paintBar() {
  const b = $('#bar'), f = onCall(); if (!b || !f) return; const guest = [...f.call.clauses.values()].some(c => c.person) && !f.acts.findLast(a => a.icon === 'person')?.text.endsWith('left'); $('#other').innerHTML = guest ? `<b>${f.person ? 'You' : 'A colleague'}</b>instead of ${esc(f.assistant.name)}` : `<b>${esc(f.assistant.name)}</b>${esc(f.assistant.business)}`; const box = (id, hint, label) => `<form class="ask" id="${id}"><input autocomplete="off" maxlength="200" placeholder="${esc(hint)}" aria-label="${esc(label)}"><button class="round" aria-label="Send">${ico('send')}</button></form>`, typed = b.querySelector('input')?.value || '', had = document.activeElement === b.querySelector('input');
  b.innerHTML = f.mine ? `${f.noMic || !f.mic.media ? '' : `<button class="btn" type="button" data-do="mute" aria-pressed="${f.mic.muted}">${ico(f.mic.muted ? 'off' : 'mic')}${f.mic.muted ? 'Unmute' : 'Mute'}</button>`}${box('say', f.noMic || 'You can also type', `Type to ${f.assistant.name}`)}<button class="btn main" type="button" data-do="end">End call</button>`
    : f.person ? `<button class="btn" type="button" data-do="mute" aria-pressed="${!!f.mic?.muted}">${ico(f.mic?.muted ? 'off' : 'mic')}${f.mic?.muted ? 'Unmute' : 'Mute'}</button><p class="soft grow">${f.call.clauses.has(f.person) ? `You are talking to ${esc(f.name)}.` : 'Putting you through.'}</p><button class="btn main" type="button" data-do="return">Give back to ${esc(f.assistant.name)}</button>`
      : `<button class="btn${f.aloud ? '' : ' main'}" type="button" data-do="listen" aria-pressed="${!!f.aloud}">${ico(f.aloud ? 'stop' : 'ear')}${f.aloud ? 'Stop listening' : 'Listen in'}</button>${box('whisper', `Whisper to ${f.assistant.name}`, `Whisper to ${f.assistant.name}. The caller does not hear it.`)}<button class="btn" type="button" data-do="take">${ico('person')}Take the call</button><button class="btn" type="button" data-do="next" hidden></button>`;
  const i = b.querySelector('input'); if (i) { i.value = typed; if (had) i.focus(); }
}
/* the words, each at the moment it is heard */
const rowsOf = new Map(); let waiting = [], record = null;
function script(call, acts, name, agent) {
  const out = []; for (const t of call.turns) {
    if (t.text) out.push({ k: 'c' + t.id, cls: 'c', name, text: t.text, turn: t });
    acts.forEach((a, i) => { if (a.turn === t.id) out.push({ k: 'x' + i, did: [a.icon, a.text] }); });
    for (const c of t.clauses) if (c.draft) out.push({ k: 'd' + c.id, did: ['shield', `Not said, because nothing proves it: “${c.draft}”`], held: true });
    const said = t.clauses.filter(c => c.text); if (said.length) out.push({ k: 's' + t.id, cls: 'a', name: agent, said, turn: t });
  } return out;
}
function paintTalk(f) {
  const t = $('#talk'); if (!t) return; record.show(f.call, innerWidth < 560 ? 3 : 7); const call = f.call, list = script(call, f.acts, f.mine ? 'You' : f.name, f.assistant.name); if (call.partial) list.push({ k: 'now', cls: 'c', name: f.mine ? 'You' : f.name, text: call.partial });
  const end = t.scrollHeight - t.scrollTop - t.clientHeight < 90; let last = null, fresh = false; const keep = new Set(list.map(r => r.k)); for (const [k, r] of rowsOf) if (!keep.has(k)) { r.el.remove(); rowsOf.delete(k); }
  for (const r of list) {
    const sig = r.did ? r.did[1] : r.text ?? r.said.map(c => c.id + c.text + (c.complete ? 1 : 0)).join('|'); let o = rowsOf.get(r.k);
    if (!o) { const el = document.createElement('div'); o = { el, sig: null }; rowsOf.set(r.k, o); fresh = true; } if (o.el.previousElementSibling !== last || !o.el.parentNode) last ? last.after(o.el) : t.prepend(o.el); last = o.el;
    if (o.sig === sig) continue; o.sig = sig; fresh = true;
    if (r.did) { o.el.className = 'did' + (r.held ? ' held' : ''); o.el.innerHTML = `${ico(r.did[0])}<span>${esc(r.did[1])}</span>`; }
    else { o.el.className = `ln ${r.cls}`; const old = new Set([...o.el.querySelectorAll('.w:not(.off)')].map(e => e.dataset.i)); o.el.innerHTML = `<small>${esc(r.name)}</small><p>${r.said ? r.said.map(c => c.words.map((w, i) => { const id = c.id + ':' + i, next = c.words[i + 1]?.at ?? c.ms, on = old.has(id) || f.past?.has(c.id); return w.w ? `<span class="w${on ? '' : ' off'}" data-i="${id}"${shape(f.clips.get(c.id), w.at, next, w.w)}>${esc(w.w)} </span>` : ''; }).join('')).join('') : esc(r.text)}</p>`; if (r.said) waiting.push(...[...o.el.querySelectorAll('.off')].map(el => ({ el, c: call.clauses.get(el.dataset.i.slice(0, el.dataset.i.lastIndexOf(':'))), i: +el.dataset.i.slice(el.dataset.i.lastIndexOf(':') + 1), turn: r.turn }))); }
  }
  if (fresh) { $$('#talk .ln').forEach((e, i, a) => e.classList.toggle('now', i >= a.length - 2)); if (end) t.scrollTo({ top: 1e6, behavior: still ? 'instant' : 'smooth' }); }
}
function stepWords(f) { const T = f.clock(), done = new Map(); waiting = waiting.filter(w => { if (!w.el.isConnected) return false; if (!done.has(w.c)) done.set(w.c, f.call.played(w.c, T)); if (done.get(w.c) > (w.c.words[w.i]?.at ?? 1e9)) { w.el.classList.remove('off'); return false; } if (T > w.turn.cut) { w.el.remove(); return false; } return true; }); }

/* ── calls that are over ── */
function small(b64) { const u = Uint8Array.from(atob(b64 || ''), c => c.charCodeAt(0)), n = u.length / 16, B = new Float32Array(14); return f => { const i = Math.min(n - 1, Math.floor(f * n)) * 16; if (!n) return [0, B]; for (let j = 0; j < 14; j++) B[j] = u[i + 2 + j] / 255; return [u[i], B]; }; }
function paintList() { const l = $('#list'); if (!l) return; const some = calls.filter(c => !filter || (filter === 2) === c.person); l.innerHTML = some.map(c => `<a href="#call-${c.id}"><span><b>${esc(c.name)}</b><span class="small">${esc(c.assistant.name)}, ${esc(c.assistant.business)}</span></span><span class="out">${esc(c.did.at(-1) || `“${c.last}”`)}</span><canvas data-p="${c.id}" aria-hidden="true"></canvas><span class="tm num">${new Date(c.since * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}<br><span class="small">${mmss(c.seconds)}</span></span></a>`).join('') || '<p class="soft">None of the recent calls.</p>'; $$('#list canvas').forEach(cv => { const c = calls.find(x => x.id === cv.dataset.p); printOf(cv, small(c.print), 1, 6, 4, c.assistant.col); }); }

const rec = { on: false, t: 0 };
async function openCall(id) {
  const box = $('#call'); let R; try { R = id === 'sample' ? await Recording.fromFile(new URL('../sample-call.json', import.meta.url)) : await Recording.from(await (await api('calls/' + id)).json()); } catch (e) { if ($('#call') === box) box.innerHTML = `<div class="quiet"><h1 tabindex="-1">This recording is not here any more</h1><p class="soft">Recordings stay until the server stops, and only the last ${keeps} are kept.</p><a class="btn main" href="#calls">See the calls</a></div>`; return; }
  if ($('#call') !== box) return; const about = R.about.assistant ? R.about : { name: 'Priya', assistant: { ...MAVA_THEN }, did: [], since: 0 }, m = about.assistant, call = new Call(), log = [...R.log].sort((a, b) => a.t - b.t), acts = []; Object.assign(rec, { R, m, t: 0, on: false, d: R.end, last: -1, hit: null });
  const speaking = []; for (const e of log) { call.apply(e); if (e.type === 'caller.speaking') speaking.push(e.t); const d = deed(e, call); if (d) acts.push({ turn: e.turn_id || call.latest?.id, icon: d[0], text: d[1] }); }
  rec.caller = Picture.of(R.caller.pcm, R.caller.rate, R.caller.from); rec.clips = new Map([...R.clips].map(([k, c]) => [k, Picture.of(c.pcm, c.rate)])); rec.plays = log.filter(e => e.type === 'play' && rec.clips.has(e.clause_id)); const waits = log.filter(e => e.type === 'turn.trace').map(e => e.wait_ms).sort((a, b) => a - b), mid = waits.length ? (waits[waits.length - 1 >> 1] + waits[waits.length >> 1]) / 2000 : 0;
  const html = script(call, acts, about.name, m.name).map(r => {
    if (r.did) return did(r.did).replace('class="did"', `class="did${r.held ? ' held' : ''}"`); let words;
    if (r.said) words = r.said.flatMap(c => c.words.map((w, i) => { const p = rec.plays.find(p => p.clause_id === c.id && w.at >= p.off - 40 && w.at < p.off + p.ms); return p && w.w ? [w.w, p.t + w.at - p.off, shape(rec.clips.get(c.id), w.at, c.words[i + 1]?.at ?? c.ms, w.w)] : null; })).filter(Boolean);
    else { const end = r.turn.wait?.a ?? 0, from = Math.max(R.caller.from, speaking.filter(t => t < end).at(-1) ?? end - 2000) - 250, sr = R.caller.rate, cut = R.caller.pcm.slice(Math.max(0, (from - R.caller.from) * sr / 1000), Math.max(0, (end - R.caller.from) * sr / 1000)), ms = Math.max(300, end - from); words = timing(r.text, cut.length ? levels(cut, sr) : [1], ms).map((w, i, a) => [w.w, from + w.at, cut.length ? shape(rec.caller, from + w.at - R.caller.from, from + (a[i + 1]?.at ?? ms) - R.caller.from, w.w) : '']); }
    return words.length ? `<div class="ln ${r.cls}"><small>${esc(r.name)}${r.said && r.turn.trace ? `<i>${esc(waited(r.turn.trace))}</i>` : ''}</small><p>${words.map(w => `<span class="w" data-t="${Math.round(w[1])}"${w[2]}>${esc(w[0])} </span>`).join('')}</p></div>` : '';
  }).join(''), held = [...call.clauses.values()].filter(c => c.draft).length, done = about.did.length ? about.did : acts.map(a => a.text);
  box.innerHTML = `<a class="back" href="#calls">${ico('back')}Calls</a><h1 tabindex="-1">${esc(about.name)}</h1><p class="soft">${esc(m.name)}, ${esc(m.business)}. ${about.since ? new Date(about.since * 1000).toLocaleString([], { weekday: 'long', hour: 'numeric', minute: '2-digit' }) + ', ' : ''}${mmss(rec.d / 1000)} long</p><div class="print" id="print" role="slider" tabindex="0" aria-label="Place in the call" aria-valuemin="0" aria-valuemax="${Math.round(rec.d / 1000)}" aria-valuenow="0"><canvas></canvas><i></i></div><div class="play"><button class="btn main" id="pp" type="button"></button><span class="num soft" id="clock"></span><span class="small cap">Each column is the real sound: low at the bottom, high at the top</span></div><div class="cols"><div class="tr" id="tr">${html}</div><aside class="side"><h2>What ${esc(m.name)} did</h2><ul>${[...new Set(done)].map(d => `<li>${ico('check')}<span>${esc(d)}</span></li>`).join('')}${held ? `<li>${ico('shield')}<span>Held back ${held === 1 ? 'one sentence' : `${held} sentences`} that nothing proves</span></li>` : ''}${mid ? `<li>${ico('clock')}<span>Answered after ${mid.toFixed(1)} seconds, usually</span></li>` : ''}</ul>${id === 'sample' ? '' : `<button class="btn gap" type="button" id="keep">${ico('shield')}Keep as a test</button><p class="small">So that a mistake in this call cannot come back.</p>`}</aside></div>`;
  const p = $('#print'), set = e => { const b = p.getBoundingClientRect(); seek(clamp((e.clientX - b.left) / b.width) * rec.d); }; p.onpointerdown = e => { p.setPointerCapture(e.pointerId); rec.drag = rec.on; pauseRec(); set(e); p.onpointermove = set; }; p.onpointerup = p.onpointercancel = () => { p.onpointermove = null; if (rec.drag) playRec(); rec.drag = false; };
  p.onkeydown = e => { const k = { ArrowRight: 2000, ArrowLeft: -2000 }[e.key]; if (k) { e.preventDefault(); const was = rec.on; pauseRec(); seek(clamp(rec.t + k, 0, rec.d)); if (was) playRec(); } }; const kp = $('#keep'); if (kp) kp.onclick = () => keepAsTest($('#sheet'), id, [...new Set(log.filter(e => e.type === 'agent.audio').slice(1).map(e => e.text))], api, toast); $('#pp').onclick = () => rec.on ? pauseRec() : playRec(); $('#tr').onclick = e => { const w = e.target.closest('.w'); if (w) { pauseRec(); seek(+w.dataset.t); playRec(); } }; paintRec(true);
}
const MAVA_THEN = { id: 'mava', name: 'Mava', business: 'the store', col: 'blue', base: 'abby', c: null };
function seek(t) { rec.t = t; paintRec(true); }
function playRec() { if (!rec.R) return; hush(); if (rec.t >= rec.d - 100) rec.t = 0; rec.on = true; rec.R.play(rec.t); paintRec(true); }
function pauseRec() { if (!rec.on) return; rec.on = false; rec.R.stop(); paintRec(true); }
function paintRec(all) { const p = $('#print'); if (!p) return; const k = rec.t / rec.d; p.querySelector('i').style.transform = `translateX(${k * p.clientWidth}px)`; $('#clock').textContent = `${mmss(rec.t / 1000)} of ${mmss(rec.d / 1000)}`; p.setAttribute('aria-valuenow', Math.round(rec.t / 1000)); p.setAttribute('aria-valuetext', mmss(rec.t / 1000)); if (all) $('#pp').innerHTML = ico(rec.on ? 'pause' : 'play') + (rec.on ? 'Pause' : 'Play'); const col = Math.round(k * p.clientWidth / 5); if (all || col !== rec.last) { rec.last = col; printOf(p.querySelector('canvas'), f => moment(rec, f, solo.tmp), k, 14, 5, rec.m.col); } let hit = null; for (const w of $$('#tr .w')) if (+w.dataset.t <= rec.t + 20 && rec.t > 0) hit = w; if (hit !== rec.hit) { rec.hit?.classList.remove('hit'); hit?.classList.add('hit'); rec.hit = hit; } }

/* ── changing an assistant ── */
const LANGS = [['en', 'English'], ['hi', 'Hindi and Hinglish']];
const ASKS = { name: 'What is it called?', business: 'Who does it answer for?', greet: 'How does a call open?', can: 'What may it do?', knows: 'What should it know?', lang: 'Which language does it speak?', hears: 'What does it hear with?', thinks: 'What does it think with?' };
function edit(k) {
  const m = P.m, sh = $('#sheet'), ops = k === 'can' ? JOBS.map((j, i) => ({ id: i, label: j[0], ready: true, on: j === jobOf(m) })) : k === 'hears' || k === 'thinks' ? W[k].map(o => ({ ...o, on: o.id === (W[k].some(x => x.id === m[k] && x.ready) ? m[k] : W.defaults[k]) })) : k === 'lang' ? LANGS.map(([id, label]) => ({ id, label, ready: id !== 'hi' || !W.hindi, missing: W.hindi, on: m.lang === id })) : null, twice = m.knows && (k === 'lang' || k === 'knows' && m.lang === 'hi'), hint = { greet: 'It has to say that this is an automated assistant.', knows: 'One fact per sentence, such as opening hours and prices. It repeats them in your words and adds nothing.', lang: 'In Hindi it builds every sentence from your records and your notes, so it sounds plain, and it cannot add anything.' }[k] || '';
  sh.innerHTML = `<form><h2>${ASKS[k]}</h2>${ops ? ops.map(o => `<label class="op"><input type="radio" name="o" value="${o.id}"${o.on ? ' checked' : ''}${o.ready ? '' : ' disabled'}><span>${esc(o.label)}${o.ready ? '' : `<small>${esc(o.missing)}</small>`}</span></label>`).join('') : k === 'greet' || k === 'knows' ? `<textarea id="ed" rows="${k === 'knows' ? 8 : 3}" maxlength="${k === 'knows' ? 1500 : 200}" aria-label="${ASKS[k]}">${esc(m[k])}</textarea>` : `<input type="text" id="ed" maxlength="${k === 'name' ? 24 : 40}" aria-label="${ASKS[k]}" value="${esc(m[k])}">`}${twice ? `<label class="fld">What it knows, in Hindi<textarea id="ed-hi" rows="5" maxlength="3000" lang="hi">${esc(m.knows_hi)}</textarea></label><p class="small">The same sentences in the same order, one on each line. Needed when it speaks Hindi.</p>` : ''}${hint ? `<p class="small gap">${hint}</p>` : ''}<p class="err" role="alert" hidden></p><div class="end"><button class="btn" type="button" data-do="shut">Cancel</button><button class="btn main">Save</button></div></form>`;
  sh.firstElementChild.onsubmit = async e => { e.preventDefault(); const v = ops ? sh.querySelector(':checked')?.value : $('#ed').value.trim(), change = { ...(k === 'can' ? JOBS[v][1] : k === 'lang' ? withLang(m, v) : { [k]: v }), ...($('#ed-hi') && { knows_hi: $('#ed-hi').value.trim() }) }; try { await save(m, change); sh.close(); go(true); $(`[data-ed=${k}]`)?.focus(); toast('Saved'); } catch (x) { const er = sh.querySelector('.err'); er.hidden = false; er.textContent = x.message; } }; sh.showModal();
}
let tt; function toast(s) { const t = $('#toast'); t.textContent = s; t.classList.add('on'); clearTimeout(tt); tt = setTimeout(() => t.classList.remove('on'), 3200); }
function spinBig() { const b = $('#big'); if (!b) return; let x = null; b.onpointerdown = e => { x = e.clientX; b.setPointerCapture(e.pointerId); }; b.onpointermove = e => { const o = cores[b.dataset.core]; if (x == null || !o) return; const d = (e.clientX - x) * .011; o.turn += d; o.kick = clamp(d * 22, -5, 5); x = e.clientX; }; b.onpointerup = b.onpointercancel = () => x = null; }

/* ── what a click does ── */
const setLight = () => { $('#light').innerHTML = ico(isDark() ? 'sun' : 'moon'); }, oops = e => toast(e.message);
const DO = {
  reset: m => save(m, { c: { ...PLAIN } }).then(() => { outs(); toast('Back to the plain voice'); }, oops), ring: m => ring(m, true), type: m => ring(m, false), shut: () => $('#sheet').close(),
  remove: async (m, t) => { if (!t.dataset.sure) { t.dataset.sure = 1; t.textContent = `Really remove ${m.name}?`; return; } try { await api('assistants/' + m.id, 'DELETE'); W.assistants = men().filter(x => x !== m); location.hash = 'assistants'; toast(`${m.name} was removed`); } catch (e) { oops(e); } },
  listen: () => { feed.listen(!feed.aloud); paintBar(); }, take: () => feed.takeCall().then(() => paintBar(), e => toast(e.name === 'NotAllowedError' ? 'Allow the microphone to talk to the caller.' : 'No microphone was found.')), return: () => { feed.giveBack(); paintBar(); },
  mute: () => { feed.mic.muted = !feed.mic.muted; paintBar(); }, end: () => feed.hangUp(), next: () => { const l = desk.calls, i = l.findIndex(c => c.id === feed.id); follow(l[(i + 1) % l.length].id); },
};
document.addEventListener('click', e => {
  const t = e.target.closest('button,[data-do],[data-ed]'); if (!t) return; const d = t.dataset, m = P.m, on = m || (route === 'new' ? draft : null);
  if (t.id === 'light') { room.turn(); setLight(); $$('.sw').forEach(s => s.innerHTML = swatches(on.col)); paintList(); paintRec(true); }
  else if (d.hear) { if (solo.id === d.hear) return hush(); hear(man(d.hear)); }
  else if (d.lang) { Object.assign(draft, withLang(draft, d.lang)); draft.greet = greeting(draft); go(true); $(`[data-lang=${d.lang}]`)?.focus(); }
  else if (d.base) { on.base = d.base; $$('[data-base]').forEach(b => b.setAttribute('aria-pressed', b === t)); if (on === draft) draft.greet = greeting(draft); (m ? save(m, {}) : Promise.resolve()).then(() => hear(on), oops); }
  else if (d.col) { on.col = d.col; $$('[data-col]').forEach(b => b.setAttribute('aria-pressed', b === t)); const o = cores[on.id]; if (o) o.kick = 3; if (m) save(m, {}).catch(oops); }
  else if (d.job) { Object.assign(draft, JOBS[d.job][1]); $$('[data-job]').forEach(b => b.setAttribute('aria-pressed', b === t)); }
  else if (d.ed) edit(d.ed); else if (d.q) ring(m, false, d.q); else if (d.f) { filter = +d.f; $$('[data-f]').forEach(b => b.setAttribute('aria-pressed', b === t)); paintList(); }
  else if (d.yes || d.no) { t.closest('.wish').querySelectorAll('button').forEach(b => b.disabled = true); decide(d.yes || d.no, !!d.yes); }
  else if (d.do) DO[d.do](m, t);
});
document.addEventListener('input', e => { const k = e.target.dataset?.c; if (k && P.m) { P.m.c[k] = +e.target.value; outs(); const o = cores[P.m.id]; if (k === 'pace' && o) o.kick = (P.m.c.pace - .9) * 4; if (solo.id === P.m.id) solo.tone?.set(P.m.c); } const f = /^n-(name|business|knows|knows_hi)$/.exec(e.target.id); if (f) { draft[f[1]] = e.target.value; draft.greet = greeting(draft); $('#n-err').hidden = true; } });
document.addEventListener('change', e => { if (!P.m) return; if (e.target.id === 'here') save(P.m, { here: e.target.checked }).catch(oops); const k = e.target.dataset?.c; if (k) save(P.m, {}).then(() => { if (solo.id === P.m?.id || k === 'pitch' || k === 'pace') hear(P.m); }, oops); });
document.addEventListener('submit', async e => {
  if (e.target.id === 'say' || e.target.id === 'whisper') { e.preventDefault(); const i = e.target.querySelector('input'), v = i.value.trim(); if (!v || !onCall()) return; i.value = ''; feed.send(e.target.id === 'say' ? 'caller.typed' : 'call.whisper', { text: v }); if (e.target.id === 'whisper') toast(`${feed.assistant.name} will take that into the next answer.`); }
  if (e.target.id === 'make') { e.preventDefault(); const er = $('#n-err'), n = draft.name.trim(), b = draft.business.trim(), bad = !n ? ['Give the assistant a name.', '#n-name'] : !b ? ['Add the name of the business.', '#n-business'] : null; if (bad) { er.hidden = false; er.textContent = bad[0]; $(bad[1]).focus(); return; } try { const { id: _, ...raw } = draft, m = await (await api('assistants', 'POST', raw)).json(); W.assistants.push(m); if (cores.draft) { cores[m.id] = cores.draft; delete cores.draft; } draft = null; location.hash = m.id + '-try'; toast(`${m.name} is ready`); } catch (x) { er.hidden = false; er.textContent = x.message; } }
});
document.addEventListener('keydown', e => { if (e.target.dataset?.ed && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); edit(e.target.dataset.ed); } });
addEventListener('hashchange', () => go()); addEventListener('resize', () => { lights.fit(); mark(); paintList(); paintRec(true); });

/* ── the clock of the page ── */
function frame(n) {
  requestAnimationFrame(frame); if (document.hidden) { lights.last = n; return; } const dt = lights.tick(n), f = onCall();
  if (f) { f.tick(); if ($('#talk')) { $('#lt').textContent = mmss(f.clock() / 1000); if (f.shown !== f.call.version) { f.shown = f.call.version; paintTalk(f); } stepWords(f); record.light(f.call, f.clock()); } }
  if (rec.on) { rec.t = rec.R.now(); if (rec.t >= rec.d) pauseRec(); else paintRec(); }
  lights.draw(dt);
}
setInterval(() => { if (document.hidden) onCall()?.tick(); }, 250);       // a hidden tab draws nothing, but a call in it goes on

room.start(); lights.start($('#stage')); setLight();
try { W = await (await api('studio')).json(); await loadCalls(); staff(); go(); } catch (e) { view.innerHTML = `<section class="calls"><div class="quiet"><h1>The studio needs its server</h1><p class="soft">${esc(e.message)}</p></div></section>`; }
document.fonts?.ready.then(mark); requestAnimationFrame(frame); window.studio = { get feed() { return feed; }, get desk() { return desk; }, get rec() { return rec; }, cores, solo };
