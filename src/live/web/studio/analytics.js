/* Analytics: how many calls there were, how many needed a person, how long callers wait and why, when they call, and what was
   done for them. All numbers come from /api/numbers, which counts finished calls. Nothing here is estimated.

   Every chart can be read in three ways: by looking, by pointing at it or moving with the arrow keys, and as a table. */

import { ico } from './lights.js';

const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag), { data, style, ...rest } = props; for (const k in rest) k in e ? e[k] = rest[k] : e.setAttribute(k, rest[k]); Object.assign(e.dataset, data); if (style) for (const k in style) e.style.setProperty(k, style[k]); e.append(...kids.flat().filter(x => x != null)); return e; };
const sign = (n, text) => { const t = document.createElement('template'); t.innerHTML = ico(n); return [t.content, text]; };
const SPANS = [[7, '7 days', 'the last 7 days'], [30, '30 days', 'the last 30 days'], [91, '3 months', 'the last 3 months'], [364, '12 months', 'the last 12 months']], DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const n0 = v => v.toLocaleString('en-US'), secs = ms => (ms / 1000).toFixed(1) + '\u00a0s', pct = (a, b) => Math.round(100 * a / b) + '%', many = (n, one, more = one + 's') => `${n0(n)} ${n === 1 ? one : more}`;
const long = s => s >= 60 ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}\u00a0min` : `${Math.round(s)}\u00a0s`, usd = v => '$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = (v, o = { day: 'numeric', month: 'short' }) => new Date(v + 'T12:00').toLocaleDateString('en-GB', o), clock = h => `${h}:00`;
const PARTS = { noticing: 'Noticing that the caller has finished', writing: 'Writing down the words', thinking: 'Finding and checking the answer', voice: 'Making the voice' };

/* round numbers for an axis, four at most */
function ticks(max) { const raw = Math.max(1, max) / 4, p = 10 ** Math.floor(Math.log10(raw)), step = Math.max(1, [1, 2, 5, 10].map(k => k * p).find(k => k >= raw)), out = []; for (let v = 0; v < max + step; v += step) out.push(v); return out; }

export class Analytics {
  days = 30; who = ''; minutes = 5; times = 1; example = false; tables = false; data = null; turn = 0;
  constructor(host) { this.host = host; addEventListener('resize', () => { clearTimeout(this.soon); this.soon = setTimeout(() => this.box?.isConnected && this.data && this.paint(), 150); }); }

  open(box) { this.box = box; this.fresh = true; if (this.data) this.paint(); this.load(); }
  query() { return `days=${this.days}&assistant=${encodeURIComponent(this.who)}${this.example ? '&example=1' : ''}&minutes=${this.minutes}&times=${this.times}`; }
  async load() {
    if (!this.box?.isConnected) return; const my = ++this.turn; this.box.classList.add('old');
    try { const d = await (await this.host.api('numbers?' + this.query())).json(); if (my !== this.turn) return; const same = JSON.stringify(d) === JSON.stringify(this.data); this.data = d; if (!same || !this.box.childElementCount) this.paint(); }
    catch (e) { if (my === this.turn) this.box.replaceChildren(el('div', { className: 'quiet' }, el('h1', { tabIndex: -1, textContent: 'The numbers could not be loaded' }), el('p', { className: 'soft', textContent: e.message }), el('button', { className: 'btn main', type: 'button', onclick: () => this.load() }, 'Try again'))); }
    this.box.classList.remove('old');
  }
  choose(change) { Object.assign(this, change); this.load(); }

  /* ── the screen ── */
  paint() {
    const d = this.data, focus = document.activeElement?.dataset?.key, h = el('h1', { tabIndex: -1 }), first = this.fresh; this.fresh = false; this.box.classList.toggle('first', first);
    if (!d.calls && !this.example && !this.who && !d.assistants.length && !this.seen) {
      h.textContent = d.keeps ? 'Nothing to count yet' : 'Numbers are not kept';
      this.box.replaceChildren(el('div', { className: 'quiet' }, h, el('p', { className: 'soft', textContent: d.keeps ? 'Every finished call is counted here: how long the caller waited, whether a person was needed, and what was done. Only times and counts are kept, never what was said.' : 'The server was started with LIVE_KEEP_NUMBERS=0.' }),
        el('div', { className: 'chips mid' }, el('a', { className: 'btn main', href: this.host.ring() }, ...sign('phone', 'Try a call')), el('button', { className: 'btn', type: 'button', onclick: () => this.choose({ example: true }) }, ...sign('chart', 'See it with example numbers')))));
      if (first) h.focus({ preventScroll: true }); return;
    }
    this.seen = !this.example || this.seen; const span = SPANS.find(s => s[0] === this.days), name = d.assistants.find(a => a.id === this.who)?.name || this.host.men().find(a => a.id === this.who)?.name, b = d.before;
    const who = name || (d.assistants.length === 1 ? d.assistants[0].name : 'the assistants');
    h.textContent = !d.calls ? `No calls in ${span[2]}` : d.settled === d.calls ? `${d.calls === 1 ? 'One call, and it' : `${n0(d.calls)} calls, and all of them`} stayed with ${who}` : `${n0(d.settled)} of ${many(d.calls, 'call')} stayed with ${who}`;
    const lead = el('div', { className: 'lead' }, this.example ? el('p', { className: 'note' }, el('b', { textContent: 'These are example numbers, not your calls. ' }), el('button', { className: 'link', type: 'button', onclick: () => { this.seen = false; history.replaceState(null, '', '#analytics'); this.choose({ example: false, who: '' }); } }, 'Show my calls')) : null, h,
      d.calls ? el('p', { textContent: `${d.settled === d.calls ? `No call needed a person in ${span[2]}.` : `That is ${pct(d.settled, d.calls)} in ${span[2]}. ${d.calls - d.settled === 1 ? 'The other one' : 'The others'} needed a person.`}${b?.calls ? ` In the ${span[1]} before, it was ${pct(b.settled, b.calls)} of ${n0(b.calls)}.` : ''}` }) : el('p', { textContent: 'Choose a longer period, or try a call.' }));
    this.box.replaceChildren(lead, this.filters(d), ...(d.calls ? [this.figures(d), this.charts(d)] : []));
    if (focus) this.box.querySelector(`[data-key="${focus}"]`)?.focus({ preventScroll: true }); else if (first) h.focus({ preventScroll: true });
  }
  filters(d) {
    const chip = (key, text, on, change) => el('button', { className: 'chip', type: 'button', ariaPressed: String(on), data: { key }, onclick: () => this.choose(change) }, text), all = [...d.assistants]; if (this.who && !all.some(a => a.id === this.who)) { const m = this.host.men().find(a => a.id === this.who); if (m) all.push(m); }
    const pick = all.length > 1 ? el('select', { data: { key: 'who' }, ariaLabel: 'Assistant', onchange: e => this.choose({ who: e.target.value }) }, el('option', { value: '', textContent: 'All assistants' }), ...all.map(a => el('option', { value: a.id, textContent: a.name }))) : null; if (pick) pick.value = this.who;
    return el('div', { className: 'tools2' }, el('div', { className: 'chips', role: 'group', ariaLabel: 'Period' }, ...SPANS.map(s => chip('d' + s[0], s[1], s[0] === this.days, { days: s[0] })), pick),
      d.calls ? el('div', { className: 'chips' }, el('button', { className: 'chip', type: 'button', ariaPressed: String(this.tables), data: { key: 'tables' }, onclick: () => { this.tables = !this.tables; this.paint(); } }, ...sign('table', 'As tables')), el('a', { className: 'chip', href: new URL('../api/numbers.csv?' + this.query(), import.meta.url).href, download: '' }, ...sign('down', 'Spreadsheet'))) : null);
  }
  figures(d) {
    const w = d.wait, r = d.refunds, b = d.before, one = (value, name, more) => el('div', {}, el('dd', { textContent: value }), el('dt', { textContent: name }), el('p', { textContent: more }));
    return el('dl', { className: 'figs' },
      one(w.median == null ? 'None' : secs(w.median), 'usual wait for an answer', w.median == null ? 'No answer was timed.' : [w.most ? `9 of 10 within ${secs(w.most)}.` : `From ${many(w.answers, 'answer')}.`, b?.median ? `Before: ${secs(b.median)}.` : ''].filter(Boolean).join(' ')),
      one(long(d.seconds), 'usual length of a call', b?.seconds ? `Before: ${long(b.seconds)}.` : d.calls < 3 ? `From ${many(d.calls, 'call')}.` : 'Half of the calls were shorter.'),
      one(usd(r.amount), 'paid back to callers', r.asked ? `${many(r.asked, 'refund')} asked for, decided by a colleague: ${[`${r.paid} paid`, r.declined && `${r.declined} declined`, r.waiting && `${r.waiting} waiting`].filter(Boolean).join(', ')}.` : 'Nobody asked for a refund.'),
      one(n0(d.held), d.held === 1 ? 'sentence held back' : 'sentences held back', d.held ? 'Nothing on record proved them, so callers never heard them.' : 'Every answer was proven by a record.'));
  }
  charts(d) {
    const w = d.wait, out = el('div', { className: 'charts' }), add = (title, sub, chart, table, wide, key) => out.append(el('section', { className: 'chart' + (wide ? ' wide' : '') }, el('h2', { textContent: title }), el('p', { className: 'small', textContent: sub }), key || null, this.tables ? table() : chart()));
    const when = c => c.from === c.to ? day(c.from, { weekday: 'long', day: 'numeric', month: 'long' }) : `${day(c.from)} to ${day(c.to)}`;
    add(d.step === 1 ? 'Calls each day' : 'Calls each week', (o => `${day(d.from, o)} to ${day(d.to, o)}`)({ day: 'numeric', month: 'long', ...(d.from.slice(0, 4) !== d.to.slice(0, 4) && { year: 'numeric' }) }),
      () => columns(d.columns.map(c => ({ parts: [['a', c.calls - c.person], ['b', c.person]], tip: [many(c.calls, 'call'), when(c), c.calls ? c.person ? `${c.person} needed a person` : 'None needed a person' : ''] })), { names: d.columns.map(c => day(c.from)), dots: Math.max(...d.columns.map(c => c.calls)) <= 9 && d.columns.length <= 31, say: 'Calls over time. Use the arrow keys to read each column.' }),
      () => grid(['Date', 'Calls', 'Needed a person'], d.columns.filter(c => c.calls).map(c => [when(c), c.calls, c.person])), true,
      this.tables ? null : el('p', { className: 'legend' }, el('span', {}, el('i', { className: 'a' }), 'Stayed with the assistant'), el('span', {}, el('i', { className: 'b' }), 'Needed a person')));
    if (w.answers) {
      const lastly = Math.max(w.steps.findLastIndex(s => s.answers), 9), steps = w.steps.slice(0, lastly + 1), range = s => s.to ? `${s.from / 1000} to ${s.to / 1000} s` : `${s.from / 1000} s or longer`;
      add('How long callers wait', `${pct(w.within, w.answers)} of ${many(w.answers, 'answer')} began within ${w.goal / 1000} seconds, which is the goal`,
        () => columns(steps.map(s => ({ parts: [[s.from < w.goal ? 'a' : 'rest', s.answers]], tip: [many(s.answers, 'answer'), 'after ' + range(s)] })), { names: steps.map(s => s.from % 500 ? '' : s.to ? s.from / 1000 + ' s' : s.from / 1000 + ' s+'), edge: true, line: [w.goal / 250, `Goal ${w.goal / 1000} s`], say: 'How many answers began after how many seconds. Use the arrow keys to read each column.' }),
        () => grid(['Wait', 'Answers'], steps.filter(s => s.answers).map(s => [range(s), s.answers])));
      const p = Object.entries(w.parts), most = Math.max(...p.map(x => x[1]));
      add('Where the wait goes', `An average answer takes ${secs(w.mean)}. Most of it is ${PARTS[p.find(x => x[1] === most)[0]].toLowerCase()}.`,
        () => bars(p.map(([k, v]) => [PARTS[k], v, v < 950 ? `${v} ms` : secs(v), v === most])), () => grid(['Part', 'Average'], p.map(([k, v]) => [PARTS[k], `${v} ms`])));
    }
    const most = Math.max(...d.week.flat()), sum = r => r.reduce((a, b) => a + b, 0), top = r => r.indexOf(Math.max(...r)), hours = d.week[0].map((_, h) => sum(d.week.map(r => r[h])));
    add('When people call', d.calls >= 20 ? `Most calls come on ${DAYS[top(d.week.map(sum))]}s. The busiest hour is ${clock(top(hours))} to ${clock(top(hours) + 1)}.` : 'Each field is one hour of the week', () => week(d.week, most), () => grid(['Day', 'Hour', 'Calls'], d.week.flatMap((r, i) => r.map((v, h) => v ? [DAYS[i], `${clock(h)} to ${clock(h + 1)}`, v] : null)).filter(Boolean)));
    if (d.calls >= 20) {
      const s = d.staff, top3 = s.hours[s.peak], per = v => v < 10 ? (Math.round(v * 10) / 10).toLocaleString('en-US') : n0(Math.round(v)), team = n => many(n, 'colleague'), rate = top3.person < .95 ? 'less than one caller an hour needs' : `${per(top3.person)} callers an hour need`;
      const pick = (key, text, all, on, name) => el('div', { className: 'chips', role: 'group', ariaLabel: text }, el('span', { className: 'small', textContent: text }), ...all.map(([v, t]) => el('button', { className: 'chip', type: 'button', ariaPressed: String(v === on), data: { key: key + v }, onclick: () => this.choose({ [name]: v }) }, t)));
      add('How many colleagues you need', top3.people ? `At the busiest time, ${clock(s.peak)} on a weekday, ${rate} a person. ${team(top3.people)} ${top3.people === 1 ? 'helps' : 'help'} 8 of 10 of them within 20 seconds.` : 'Nobody needed a person on a weekday.',
        () => columns(s.hours.map((h, i) => ({ parts: [['b', h.people]], tip: [team(h.people), `${clock(i)} to ${clock(i + 1)}`, h.calls ? `${per(h.calls)} calls an hour, ${per(h.person)} need a person` : 'No calls'] })), { names: s.hours.map((_, i) => i % 3 ? '' : clock(i)), edge: true, say: 'Colleagues needed in each hour of a weekday. Use the arrow keys to read each column.' }),
        () => grid(['Hour', 'Calls an hour', 'Need a person', 'Colleagues'], s.hours.map((h, i) => h.calls ? [`${clock(i)} to ${clock(i + 1)}`, per(h.calls), per(h.person), h.people] : null).filter(Boolean)), true,
        el('div', { className: 'need' }, el('div', {}, pick('m', 'One call keeps a colleague busy for', [3, 5, 10, 15].map(m => [m, m + ' min']), s.minutes, 'minutes'), pick('t', 'Calls', [[1, 'as now'], [10, '10 times'], [50, '50 times']], s.times, 'times')),
          el('p', { className: 'small', textContent: `The assistants need ${many(s.lines, 'line')} for this, so that at most 1 caller in 100 finds all of them busy.` })));
    }
    const acts = [['Orders looked up', d.lookups], ['Interruptions by callers', d.interrupted], ['Calls that needed a person', d.calls - d.settled], ['Refunds asked for', d.refunds.asked], ['Sentences held back', d.held]].sort((a, b) => b[1] - a[1]);
    add('What happened in the calls', 'How often, in all calls of this period', () => bars(acts.map(([k, v]) => [k, v, n0(v)])), () => grid(['What', 'Times'], acts));
    if (d.assistants.length > 1 && !this.who) {
      const live = new Map(this.host.men().map(m => [m.id, m]));
      out.append(el('section', { className: 'chart wide' }, el('h2', { textContent: 'Each assistant' }), el('p', { className: 'small', textContent: 'Choose one to see only its calls' }), el('div', { className: 'team' }, el('div', { className: 'hd2', ariaHidden: 'true' }, ...['', 'Calls', 'Stayed', 'Usual wait', 'Usual length'].map(t => el('span', { textContent: t }))),
        ...d.assistants.map(a => el('button', { type: 'button', data: { key: 'one' + a.id }, onclick: () => { this.choose({ who: a.id }); scrollTo({ top: 0, behavior: 'smooth' }); } }, el('span', { className: 'nm' }, el('i', { className: 'slot', data: live.has(a.id) ? { core: a.id, k: .42 } : {} }), el('b', { textContent: a.name })),
          el('span', { className: 'num', data: { say: 'Calls' }, textContent: n0(a.calls) }), el('span', { className: 'num', data: { say: 'Stayed' }, textContent: pct(a.settled, a.calls) }), el('span', { className: 'num', data: { say: 'Usual wait' }, textContent: a.wait == null ? 'None' : secs(a.wait) }), el('span', { className: 'num', data: { say: 'Usual length' }, textContent: long(a.seconds) }))))));
    }
    return out;
  }
}

/* ── the kinds of chart ── */

const grid = (head, rows) => el('div', { className: 'tbl' }, el('table', {}, el('thead', {}, el('tr', {}, ...head.map(h => el('th', { scope: 'col', textContent: h })))), el('tbody', {}, ...rows.map(r => el('tr', {}, ...r.map(v => el('td', { className: typeof v === 'number' ? 'num' : '', textContent: typeof v === 'number' ? n0(v) : v })))))));

/* One small label for all charts. It follows the pointer and the arrow keys, and is never the only place a number stands. */
let tip; function show(mark, lines) { tip ??= document.body.appendChild(el('div', { id: 'tip', role: 'status' })); tip.replaceChildren(el('b', { textContent: lines[0] }), ...lines.slice(1).filter(Boolean).map(t => el('span', { textContent: t }))); const r = mark.getBoundingClientRect(), b = tip.getBoundingClientRect(); tip.style.left = Math.min(innerWidth - b.width - 8, Math.max(8, r.left + r.width / 2 - b.width / 2)) + 'px'; tip.style.top = (r.top - b.height - 8 < 64 ? r.bottom + 8 : r.top - b.height - 8) + 'px'; tip.classList.add('on'); }
function hide() { tip?.classList.remove('on'); } addEventListener('scroll', hide, { passive: true }); addEventListener('hashchange', hide);
function readable(box, marks, per = 1) {
  let at = -1; const go = (i, by) => { if (at >= 0) marks[at][0].classList.remove('at'); at = i; if (i < 0) return hide(); marks[i][0].classList.add('at'); show(marks[i][2] || marks[i][0], marks[i][1]); };
  marks.forEach(([m], i) => { m.onpointerenter = m.onpointerdown = () => go(i); }); box.onpointerleave = () => go(-1); box.onblur = () => go(-1);
  box.onkeydown = e => { const k = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: per > 1 ? per : 0, ArrowUp: per > 1 ? -per : 0 }[e.key]; if (k) { e.preventDefault(); go(at < 0 ? (k < 0 ? marks.length - 1 : 0) : Math.min(marks.length - 1, Math.max(0, at + k))); } if (e.key === 'Escape') go(-1); }; return box;
}
/* Columns. With few calls each call is a dot of its own; with many they become bars with an axis. */
function columns(list, { names, dots, edge, line, say }) {
  const sum = c => c.parts.reduce((s, p) => s + p[1], 0), t = ticks(Math.max(...list.map(sum))), top = t.at(-1), marks = [], cols = list.map((c, i) => {
    const stack = el('div', { className: 'stack', style: dots ? {} : { height: 100 * sum(c) / top + '%', '--i': i } }, ...c.parts.flatMap(([cls, v]) => dots ? Array.from({ length: v }, (_, j) => el('i', { className: cls, style: { '--i': i + j } })) : v ? el('i', { className: cls, style: { flex: v } }) : [])), m = el('div', { className: 'col' }, stack); marks.push([m, c.tip, stack]); return m; });
  const every = Math.ceil(list.length / (innerWidth < 560 ? 4 : 9)), ends = names.map((n, i) => edge ? n : (list.length - 1 - i) % every ? '' : n);
  return readable(el('div', { className: 'plot' + (dots ? ' dots' : '') + (line ? ' aim' : ''), tabIndex: 0, role: 'group', ariaLabel: say }, dots ? null : el('div', { className: 'lines', ariaHidden: 'true' }, ...t.map(v => el('span', { style: { bottom: 100 * v / top + '%' }, textContent: n0(v) }))), el('div', { className: 'colrow' }, ...cols, line ? el('div', { className: 'goal', style: { left: 100 * line[0] / list.length + '%' } }, el('span', { textContent: line[1] })) : null), el('div', { className: 'names2' + (edge ? ' edge' : ''), ariaHidden: 'true' }, ...ends.map(n => el('span', {}, el('b', { textContent: n }))))), marks);
}
function bars(rows) { const top = Math.max(1, ...rows.map(r => r[1])), some = rows.some(r => r[3]); return el('div', { className: 'hbars' }, ...rows.map(([name, v, text, on], i) => el('div', {}, el('span', { textContent: name }), el('div', {}, v ? el('i', { className: some && !on ? 'rest' : 'a', style: { width: `calc((100% - 74px) * ${v / top})`, '--i': i } }) : null, el('b', { className: 'num', textContent: text }))))); }
function week(rows, most) {
  const cells = [], marks = [], of = v => most ? Math.ceil(5 * v / most) : 0; rows.forEach((r, i) => { cells.push(el('span', { textContent: DAYS[i].slice(0, 3), ariaHidden: 'true' })); r.forEach((v, h) => { const c = el('i', { data: { v: of(v) } }); marks.push([c, [many(v, 'call'), `${DAYS[i]}, ${clock(h)} to ${clock(h + 1)}`]]); cells.push(c); }); });
  return el('div', {}, readable(el('div', { className: 'week', tabIndex: 0, role: 'group', ariaLabel: 'Calls by day of the week and hour. Use the arrow keys to read each field.' }, ...cells, el('span'), ...Array.from({ length: 8 }, (_, i) => el('span', { className: 'hr', ariaHidden: 'true', textContent: clock(i * 3) }))), marks, 24), el('p', { className: 'legend' }, el('span', {}, 'None', el('em', { className: 'ramp', ariaHidden: 'true' }, ...[0, 1, 2, 3, 4, 5].map(v => el('i', { data: { v } }))), `${most} in one hour`)));
}
