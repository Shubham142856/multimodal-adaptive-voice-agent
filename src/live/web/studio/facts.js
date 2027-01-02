/* What is on record about the order a call is about, next to the words. While the assistant says a fact, that fact lights up:
   so anyone can see that a claim comes from a record. Used by the customers' page and by the studio. */

const day = v => /^\d{4}-\d\d-\d\d/.test(v) ? new Date(v.slice(0, 10) + 'T12:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'long' }) : v;
const SIGNS = { USD: '$', INR: '₹', EUR: '€', GBP: '£' };
export const money = (v, currency = 'USD') => (SIGNS[currency] ?? currency + ' ') + Number(v).toLocaleString('en', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const SAYS = { waiting: 'waiting for approval', succeeded: 'paid back', refused: 'declined', unknown: 'checking', executing: 'checking' };
const FACTS = {
  order_id: ['Order'], item: ['Item'], total: ['Price', (v, call) => money(v, call.facts.get('currency')?.value)], payment: ['Payment', v => ({ captured: 'received' })[v] || v],
  order_payment_flag: ['The order says'], status: ['Delivery', v => v.replace('_', ' ')], delivered_on: ['Delivered', day], arrives_on: ['Arrives', day], refund: ['Refund', v => SAYS[v] || v],
};
/* "delivered" and "delivered on 26 December" are one fact to a reader */
const spare = call => call.facts.has('delivered_on') ? 'status' : '';

export class Facts {
  constructor(el) { this.el = el; this.boxes = new Map(); el.replaceChildren(); }
  show(call, most = 8) {
    const want = Object.keys(FACTS).filter(f => call.facts.has(f) && f !== spare(call)).slice(0, most);
    for (const [f, b] of this.boxes) if (!want.includes(f)) { b.box.remove(); this.boxes.delete(f); }
    want.forEach((f, i) => {
      let b = this.boxes.get(f); const v = call.facts.get(f), text = String((FACTS[f][1] || String)(v.value, call));
      if (!b) { const box = document.createElement('div'), dt = document.createElement('dt'), dd = document.createElement('dd'); dt.textContent = FACTS[f][0]; box.append(dt, dd); this.boxes.set(f, b = { box, dd }); }
      b.id = v.id; if (b.dd.textContent !== text) b.dd.textContent = text; if (this.el.children[i] !== b.box) this.el.insertBefore(b.box, this.el.children[i] || null);
    });
    this.el.hidden = !want.length;
  }
  /* which of them are being said at the moment T */
  light(call, T) {
    const now = new Set(), t = call.turns.findLast(t => t.clauses.length), twin = call.facts.get('status')?.id;
    for (const c of t?.clauses || []) { if (!c.claims?.length) continue; const at = call.played(c, T); for (const a of c.claims) { const w = a.fact && c.words.find(w => w.ch + w.w.length > a.start && w.ch < a.end); if (w && at > w.at && at < w.at + 1900) now.add(a.fact === twin && spare(call) ? call.facts.get('delivered_on').id : a.fact); } }
    for (const b of this.boxes.values()) b.box.classList.toggle('hit', now.has(b.id));
  }
}
