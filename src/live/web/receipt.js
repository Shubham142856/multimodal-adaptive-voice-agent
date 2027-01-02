/* What a caller can hold on to after the call. The server makes it from the record of the call and reads the state of a refund
   each time somebody looks, so the page stays true. The key stands behind the #, where browsers do not send it along. */

const make = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const STATE = {
  waiting: ['Waiting', 'A colleague still has to approve this refund. This page shows their decision as soon as it is made.'],
  approved: ['Approved', 'The refund is approved and on its way through the payment system.'], executing: ['Being checked', 'We are checking whether the money has gone out.'],
  unknown: ['Being checked', 'We are checking whether the money has gone out.'], succeeded: ['Paid back', 'The money has been sent back the way you paid.'],
  refused: ['Declined', 'A colleague has declined this refund.'], failed: ['Not paid', 'The refund did not go through. Please contact us again.'],
};
const low = s => s.slice(0, 1).toLowerCase() + s.slice(1);

export async function load(key) { const r = await fetch('api/receipts/' + encodeURIComponent(key)); return r.ok ? r.json() : null; }
export const address = key => new URL('receipt.html#' + key, location.href).href;

export function rows(r) {
  const out = r.refunds.map(x => { const [word, text] = STATE[x.state] || STATE.unknown; return make('li', { className: 'money ' + x.state }, make('b', { className: 'state', textContent: word }), make('div', {}, make('p', { textContent: `Refund of ${x.amount} for ${x.item ? `your ${low(x.item)}` : `order ${x.order}`}` }), make('p', { className: 'soft', textContent: text }), make('p', { className: 'small', textContent: `Order ${x.order}, record ${x.proof}` }))); });
  for (const t of r.told) out.push(make('li', {}, make('b', { className: 'state', textContent: 'You were told' }), make('div', {}, make('p', { textContent: t.item ? `${t.item}, order ${t.order}` : `Order ${t.order}` }), make('dl', { className: 'facts' }, ...t.says.map(([k, v]) => make('div', {}, make('dt', { textContent: k }), make('dd', { textContent: v })))))));
  if (r.photos) out.push(make('li', {}, make('b', { className: 'state', textContent: 'You sent' }), make('div', {}, make('p', { textContent: r.photos === 1 ? 'One photo' : `${r.photos} photos` }), make('p', { className: 'soft', textContent: 'The place where a photo was taken is removed before it is stored.' }))));
  if (r.person) out.push(make('li', {}, make('b', { className: 'state', textContent: 'You asked for' }), make('div', {}, make('p', { textContent: 'A colleague' }), make('p', { className: 'soft', textContent: 'They know that you would like to talk to a person.' }))));
  return out;
}

/* the page of its own */
const list = document.getElementById('receipt-page');
if (list) {
  const say = (title, text) => { document.getElementById('title').textContent = title; document.getElementById('sub').textContent = text; };
  const show = async () => {
    const r = await load(location.hash.slice(1)).catch(() => null);
    if (!r) { list.replaceChildren(); return say('This receipt is not here', 'The address may be incomplete, or the receipt has been deleted. Receipts are kept for a limited time.'); }
    const on = new Date(r.at * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
    document.title = 'Your call with ' + r.assistant.name; say(`Your call with ${r.assistant.name}`, `${on}. Everything here comes from the records of ${r.assistant.business}.`); list.replaceChildren(...rows(r));
  };
  document.documentElement.dataset.theme = localStorage.getItem('bmv.theme') || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
  addEventListener('hashchange', show); show(); setInterval(() => { if (!document.hidden) show(); }, 20000);
}
