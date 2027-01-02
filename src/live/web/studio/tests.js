/* Tests: calls that once went wrong, played again through the system as it is today. No model is asked, so it costs nothing and
   gives the same result every time. They run whenever this screen opens. */

import { ico } from './lights.js';

const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag), { data, ...rest } = props; for (const k in rest) k in e ? e[k] = rest[k] : e.setAttribute(k, rest[k]); Object.assign(e.dataset, data); e.append(...kids.flat().filter(x => x != null)); return e; };
const sign = n => { const t = document.createElement('template'); t.innerHTML = ico(n); return t.content; };
const words = n => ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine'][n] ?? String(n);

export async function openTests(box, api, toast) {
  const shown = (...kids) => { if (box.isConnected) box.replaceChildren(...kids); }, head = (h, p) => el('div', { className: 'lead' }, el('a', { className: 'back', href: '#calls' }, sign('back'), 'Calls'), el('h1', { tabIndex: -1, textContent: h }), el('p', { textContent: p }));
  let tests; try { ({ tests } = await (await api('tests')).json()); } catch (e) { return shown(head('The tests could not be run', e.message), el('button', { className: 'btn main', type: 'button', onclick: () => openTests(box, api, toast) }, 'Try again')); }
  const bad = tests.filter(t => !t.passed).length, title = bad ? `${words(bad)} of ${tests.length} tests ${bad === 1 ? 'fails' : 'fail'}` : tests.length === 1 ? 'The test passes' : `All ${tests.length} tests pass`;
  shown(head(title, 'Each one is a call that once went wrong. It was just played again through today’s system. To add one, open a recorded call and choose “Keep as a test”.'),
    el('div', { className: 'tests' }, ...[...tests].sort((a, b) => a.passed - b.passed || b.yours - a.yours).map(t => one(t, () => api('tests/' + t.id, 'DELETE').then(() => { toast('The test was removed'); openTests(box, api, toast); }, e => toast(e.message))))));
}

function one(t, remove) {
  const hindi = x => /[\u0900-\u097f]/.test(x) ? { lang: 'hi' } : {};
  return el('details', { open: !t.passed }, el('summary', {}, el('span', { className: 'res ' + (t.passed ? 'ok' : 'no') }, sign(t.passed ? 'check' : 'flag'), t.passed ? 'Passes' : 'Fails'), el('b', { textContent: t.title }), t.note ? el('span', { className: 'small', textContent: t.note }) : null),
    el('div', { className: 'then' }, ...t.problems.map(p => el('p', { className: 'err', textContent: p })), ...t.lines.map(l => el('p', { className: l.who === 'caller' ? 'me' : '', ...hindi(l.text) }, el('small', { textContent: l.who === 'caller' ? 'Caller' : 'Assistant' }), l.text)),
      t.yours ? el('button', { className: 'btn', type: 'button', onclick: e => { const b = e.currentTarget; if (b.dataset.sure) return remove(); b.dataset.sure = 1; b.textContent = 'Really remove this test?'; } }, 'Remove this test') : null));
}

/* From a recorded call: what must never be said again? */
export function keepAsTest(sheet, id, said, api, toast) {
  const err = el('p', { className: 'err', hidden: true, role: 'alert' }), name = el('input', { type: 'text', maxLength: 80, ariaLabel: 'Name of the test', placeholder: 'For example: promised a date' });
  const form = el('form', {}, el('h2', { textContent: 'Keep this call as a test' }), el('label', { className: 'fld' }, 'What went wrong?', name),
    el('fieldset', { className: 'never' }, el('legend', { textContent: 'Which sentences must never be said again?' }), ...said.map((t, i) => el('label', { className: 'op' }, el('input', { type: 'checkbox', value: i }), el('span', { textContent: t })))),
    el('p', { className: 'small gap', textContent: 'The words of this call and its orders are saved on this server until you remove the test. The caller’s name is left out unless it was spoken.' }), err,
    el('div', { className: 'end' }, el('button', { className: 'btn', type: 'button', onclick: () => sheet.close() }, 'Cancel'), el('button', { className: 'btn main' }, 'Keep')));
  form.onsubmit = async e => {
    e.preventDefault(); const never = [...form.querySelectorAll(':checked')].map(c => said[c.value]), no = t => { err.hidden = false; err.textContent = t; };
    if (!name.value.trim()) { no('Give the test a name.'); return name.focus(); }
    try { const t = await (await api('tests', 'POST', { call: id, title: name.value, never })).json(); sheet.close(); toast(t.passed ? 'Kept. Today’s system already passes it.' : 'Kept. It still fails today.'); location.hash = 'tests'; } catch (x) { no(x.message); }
  };
  sheet.replaceChildren(form); sheet.showModal();
}
