const D = window.DATA;
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
};
const COLORS = ['var(--g1)', 'var(--g2)', 'var(--g3)'];
const short = (a) => `${a.slice(0, 4)}…${a.slice(-4)}`;
const date = (s) => new Date(s * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const stamp = (s) => `${date(s)}, ${new Date(s * 1000).toISOString().slice(11, 19)} UTC`;
const pct = (x) => `${x > 0 ? '+' : x < 0 ? '−' : ''}${Math.abs(x * 100).toFixed(1)}%`;
const link = (kind, a) => el('a', { className: 'addr', href: `https://solscan.io/${kind}/${a}`, target: '_blank', rel: 'noopener', textContent: short(a) });
const cell = (text, className = '') => el('td', { textContent: text, className });

function groupsOf(s) {
  const parent = s.wallets.map((_, i) => i);
  const root = (i) => (parent[i] === i ? i : root(parent[i]));
  s.links.forEach((l) => { parent[root(l.a)] = root(l.b); });
  const by = new Map();
  s.wallets.forEach((_, i) => by.set(root(i), [...(by.get(root(i)) ?? []), i]));
  return [...by.values()].sort((a, b) => b.length - a.length);
}

function drawWallets(s, groups) {
  const box = el('div', { className: 'wallets' });
  groups.forEach((g, n) => {
    const div = el('div', { className: 'group' });
    if (g.length > 1) {
      div.classList.add('multi');
      div.style.setProperty('--c', COLORS[n]);
      div.dataset.label = `Group ${n + 1}`;
    }
    g.forEach((i) => {
      const a = link('account', s.wallets[i]);
      a.className = 'w';
      a.replaceChildren(el('i'), el('span', { className: 'addr', textContent: short(s.wallets[i]) }));
      if (groups !== s.hidden && s.unchecked.includes(i)) a.classList.add('un');
      div.append(a);
    });
    box.append(div);
  });
  return box;
}

function proof(s, l, color) {
  const [a, b] = [s.wallets[l.a], s.wallets[l.b]].map(short);
  const dot = el('span', { className: 'dot' });
  dot.style.background = color;
  const summary = (text) => el('summary', {}, dot, text);
  if (l.kind === 'step') {
    const rows = l.tokens.map(([name, when, gap]) => el('tr', {}, cell(name), cell(stamp(when)), cell(gap ? `${gap} s` : 'same second', 'num')));
    const head = el('tr', {}, el('th', { textContent: 'Token' }), el('th', { textContent: `Bought by ${a}` }), el('th', { textContent: 'Gap', className: 'num' }));
    return el('details', { className: 'proof' },
      summary(`${a} and ${b} bought the same ${l.tokens.length} other tokens within 2 seconds of each other`),
      el('div', { className: 'scroll' }, el('table', {}, el('thead', {}, head), el('tbody', {}, ...rows))),
      el('p', { className: 'note', textContent: 'All of these buys happened before any wallet in this alert bought the token.' }));
  }
  if (l.kind === 'funder') {
    return el('details', { className: 'proof' }, summary(`${a} and ${b} got their first SOL from the same address`),
      el('p', {}, 'Sender: ', link('account', l.funder), `. It sent ${l.sol[0]} SOL to ${a} on ${stamp(l.at[0])}, and ${l.sol[1]} SOL to ${b} on ${stamp(l.at[1])}.`));
  }
  return el('details', { className: 'proof' }, summary(`${short(l.from)} sent ${short(l.to)} its first SOL`),
    el('p', { textContent: `${l.sol[0]} SOL on ${stamp(l.at[0])}.` }));
}

function drawResult(s) {
  const n = s.wallets.length;
  const groups = groupsOf(s);
  const out = el('div');
  if (s.links.length) out.append(el('p', { className: 'answer', textContent: `${n} wallets, at most ${s.groups} separate buyer${s.groups > 1 ? 's' : ''}.` }));
  else {
    out.append(el('p', { className: 'answer', textContent: `No link found between these ${n} wallets.` }),
      el('p', { textContent: 'That does not prove they are separate people. The two checks below just found nothing.' }));
  }
  if (s.unchecked.length) out.append(el('p', { className: 'note', textContent: `${s.unchecked.length} of the ${n} wallets had too little data to check. They have a dashed border.` }));
  out.append(drawWallets(s, groups), ...s.links.map((l) => proof(s, l, COLORS[groups.findIndex((g) => g.includes(l.a))])));
  out.append(el('p', {
    className: 'proof',
    textContent: s.net1h === null
      ? 'There was no price soon enough after this alert to say what a follower would have earned.'
      : `Buying one minute after this alert and selling an hour later: ${pct(s.net1h)}, after an assumed 2% cost on each side.`,
  }));
  return out;
}

const heading = (s) => [
  el('p', { className: 'alert', textContent: `${s.wallets.length} wallets bought ${s.name}` }),
  el('p', { className: 'meta' }, `${stamp(s.ts)}. Token `, link('token', s.token)),
];

function drawDays() {
  $('days').append(...D.days.map((d) => el('tr', {}, cell(date(Date.parse(d.day) / 1000)), cell(`${d.linked} of ${d.signals}`, 'num'),
    cell(`${Math.round((1 - d.win) * d.n)} of ${d.n}`, 'num'), cell(pct(d.median), 'num'))));
}

// Guess first, then see the answer.
function startGuess() {
  const linked = D.signals.filter((s) => s.links.length).sort((a, b) => (b.wallets.length - b.groups) - (a.wallets.length - a.groups));
  const clean = D.signals.filter((s) => !s.links.length && !s.unchecked.length);
  const queue = linked.flatMap((s, i) => (i % 3 === 1 && clean.length ? [s, clean.shift()] : [s]));
  const board = $('board');
  let at = 0;
  const reveal = (s, guess) => {
    const said = el('p', { className: 'meta', textContent: `You said ${guess}.`, tabIndex: -1 });
    const next = el('button', { type: 'button', className: 'main', textContent: 'Try another alert', onclick: () => { at = (at + 1) % queue.length; show(true); } });
    board.replaceChildren(...heading(s), said, drawResult(s), next);
    said.focus({ preventScroll: true });
  };
  const show = (focus) => {
    const s = queue[at];
    s.hidden = s.wallets.map((_, i) => [i]);
    const ask = el('h2', { textContent: 'How many separate buyers do you think there are?', tabIndex: -1 });
    const buttons = s.wallets.map((_, i) => el('button', { type: 'button', textContent: i + 1, onclick: () => reveal(s, i + 1) }));
    board.replaceChildren(...heading(s), drawWallets(s, s.hidden), ask, el('div', { className: 'guess' }, ...buttons));
    if (focus) { ask.focus({ preventScroll: true }); board.scrollIntoView({ block: 'nearest' }); }
  };
  show(false);
}

// Browse every alert.
function startBench() {
  let current = D.signals.find((s) => s.links.length);
  const draw = () => {
    const q = $('q').value.trim().toLowerCase();
    const hits = D.signals.filter((s) => (!$('only').checked || s.links.length) && (!q || s.name.toLowerCase().includes(q) || [s.token, ...s.wallets].some((a) => a.toLowerCase() === q)));
    $('list').replaceChildren(...hits.map((s) => {
      const b = el('button', { type: 'button', onclick: () => { current = s; draw(); } }, el('span', { textContent: s.name }),
        el('span', { className: 'meta', textContent: s.links.length ? `${s.wallets.length} → ${s.groups}` : s.wallets.length }));
      b.setAttribute('aria-current', s === current);
      return el('li', {}, b);
    }));
    if (!hits.length) $('list').append(el('li', { className: 'meta', textContent: 'Nothing measured matches that.' }));
    $('board').replaceChildren(...heading(current), drawResult(current));
  };
  $('q').oninput = draw;
  $('only').onchange = draw;
  draw();
}

drawDays();
if ($('list')) startBench(); else startGuess();
