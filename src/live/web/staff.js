/* The staff desk. The server sends the whole situation each time something changes; this draws it. */

const $ = id => document.getElementById(id);
const make = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const set = (e, v) => { if (e.textContent !== v) e.textContent = v; };
const day = v => new Date(v + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'long' });
const money = v => '$' + Number(v).toFixed(2);
const DONE = { succeeded: 'paid back', rejected: 'declined', refused: 'refused by the rules', failed: 'the payment provider refused it', unknown: 'not confirmed by the payment provider yet', executing: 'being paid back', approved: 'approved' };

let ws, now = { calls: [], waiting: [], decided: [] }, skew = 0, retry = 500;

/* Keeps what is already on the page, so a button never disappears under the mouse. */
function keep(list, rows, id, build, update) {
  const old = new Map([...list.children].map(e => [e.dataset.id, e]));
  rows.forEach((r, i) => {
    let e = old.get(r[id]); old.delete(r[id]);
    if (!e) { e = build(r); e.dataset.id = r[id]; e.classList.add('in'); }
    update?.(e, r); if (list.children[i] !== e) list.insertBefore(e, list.children[i] || null);
  });
  for (const e of old.values()) e.remove();
}

function request(r) {
  const o = r.order || {}, thing = (o.item || 'order ' + r.order_id).toLowerCase(), why = make('p', { className: 'why' });
  if (r.asked) why.append(`${r.name} said `, make('q', { textContent: r.asked }), ' ');
  why.append([`Order ${r.order_id}`, o.payment === 'captured' && 'payment received', o.delivered_on && `delivered on ${day(o.delivered_on)}`, o.return_window && `return window ${o.return_window}`].filter(Boolean).join(', ') + '.');
  const yes = make('button', { className: 'yes', textContent: `Pay back ${money(r.amount)}` }), no = make('button', { className: 'plain', textContent: 'Decline' });
  const decide = approve => () => { yes.disabled = no.disabled = true; ws.send(JSON.stringify({ type: 'approval.decide', action_id: r.action_id, approve })); };
  yes.onclick = decide(true); no.onclick = decide(false);
  return make('li', {}, make('p', { className: 'ask', textContent: `${r.name} wants ${money(r.amount)} back for the ${thing}.` }), make('span'), why, make('div', { className: 'act' }, yes, no));
}

function draw() {
  const n = now.waiting.length, on = now.calls.length;
  set($('waiting-title'), n ? '' : 'Nothing needs a decision'); $('waiting-title').hidden = $('nothing').hidden = n > 0;
  document.querySelector('.waiting').classList.toggle('none', !n);
  document.title = n ? `(${n}) Mava, staff` : 'Mava, staff';
  keep($('waiting'), now.waiting, 'action_id', request);
  set($('calls-title'), on === 0 ? 'Nobody is on the line' : on === 1 ? 'One caller is on the line' : `${on} callers are on the line`);
  keep($('calls'), now.calls, 'id', c => make('li', {}, make('div', {}, make('b', { textContent: c.name }), make('span', { className: 'time' }), make('p', { className: 'wants' })), make('div', { className: 'words' })), (e, c) => {
    set(e.querySelector('.wants'), c.wants_person ? 'Wants to talk to a person' : '');
    e.querySelector('.words').replaceChildren(...c.lines.map(l => make('p', { className: l.who, textContent: (l.who === 'agent' ? 'Mava: ' : `${c.name}: `) + l.text })));
  });
  $('decided-part').hidden = !now.decided.length;
  keep($('decided'), now.decided, 'action_id', () => make('li', {}, make('time'), make('span')), (e, d) => {
    set(e.children[0], new Date(d.since * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }));
    set(e.children[1], `${d.name}, ${money(d.amount)} for order ${d.order_id}: ${DONE[d.state] || d.state}.`);
  });
  clock();
}
function clock() {
  [...$('calls').children].forEach((e, i) => { const c = now.calls[i], s = Math.max(0, Math.round(Date.now() / 1000 + skew - c.since)); set(e.querySelector('.time'), `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} on the line`); });
}

function connect() {
  ws = new WebSocket(new URL('ws/staff', location.href.replace(/^http/, 'ws')));
  ws.onopen = () => { retry = 500; set($('state'), 'Connected'); };
  ws.onmessage = m => { now = JSON.parse(m.data); skew = now.now - Date.now() / 1000; draw(); };
  ws.onclose = () => { set($('state'), 'Connection lost. Trying again'); document.querySelectorAll('#waiting button').forEach(b => b.disabled = true); setTimeout(connect, retry = Math.min(8000, retry * 1.7)); };
}
connect(); setInterval(clock, 1000);
