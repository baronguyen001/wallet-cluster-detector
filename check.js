import {
  createRpc, extractAddresses, fundingLinks, groupsOf, isAddress, isSignature, splitWallets, trace, uncheckedWallets,
} from './funding.mjs';

const REPO = 'https://github.com/baronguyen001/wallet-cluster-detector';
const TELEGRAM = 'https://t.me/baronguyen001';
const MAX_WALLETS = 12;
const MAX_ADDRESSES = 100; // the most one getMultipleAccounts call takes
const COLORS = ['var(--g1)', 'var(--g2)', 'var(--g3)'];

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
};
const short = (a) => `${a.slice(0, 4)}…${a.slice(-4)}`;
const day = (s) => (Number.isFinite(s) ? new Date(s * 1000).toISOString().slice(0, 10) : '');
const outside = (href, text, className = '') => el('a', { href, textContent: text, className, target: '_blank', rel: 'noopener' });
const account = (a) => (isAddress(a)
  ? Object.assign(outside(`https://solscan.io/account/${a}`, short(a), 'addr'), { title: a })
  : el('span', { textContent: 'an unreadable address' }));
const signature = (s, n) => (isSignature(s)
  ? outside(`https://solscan.io/tx/${s}`, `transaction ${n}`)
  : el('span', { textContent: `transaction ${n} (no signature)` }));
const issueUrl = (addresses) => `${REPO}/issues/new?title=${encodeURIComponent('Check this alert')}&body=${encodeURIComponent(addresses.join('\n'))}`;
const sendLinks = (addresses) => [
  outside(issueUrl(addresses), 'open a GitHub issue with the addresses (public)'),
  ' or ',
  outside(TELEGRAM, 'message me on Telegram'),
];

let running = null;

function countAddresses() {
  const n = extractAddresses($('alert').value).length;
  const found = `${n} address${n === 1 ? '' : 'es'} found.`;
  $('found').textContent = n < 2 ? `${found} Paste at least two wallet addresses.` : found;
  $('go').disabled = n < 2 || running !== null;
}

function rpcUrl() {
  const value = $('rpc').value.trim() || String(window.WCD_RPC_URL ?? '').trim();
  if (!value) return { url: null };
  try {
    const url = new URL(value);
    if (url.protocol === 'https:' || (url.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(url.hostname))) return { url: url.href };
  } catch {
    // not a URL at all: same message as a wrong scheme
  }
  return { error: 'The RPC URL must start with https:// (http://127.0.0.1 and http://localhost work for local testing).' };
}

function show(...nodes) {
  $('result').hidden = false;
  $('result').replaceChildren(...nodes);
}

function noSource(addresses) {
  show(
    el('p', { className: 'answer', textContent: 'This page has no data source right now.' }),
    el('p', { textContent: 'These are the addresses it found in your paste:' }),
    el('ul', {}, ...addresses.map((a) => el('li', {}, account(a)))),
    el('p', {}, 'To have them checked, ', ...sendLinks(addresses), '.'),
  );
}

function drawWallets(groups, unchecked) {
  const box = el('div', { className: 'wallets' });
  groups.forEach((group, n) => {
    const div = el('div', { className: 'group' });
    if (group.length > 1) {
      div.classList.add('multi');
      div.style.setProperty('--c', COLORS[n % COLORS.length]);
      div.dataset.label = `Group ${n + 1}`;
    }
    for (const wallet of group) {
      const a = account(wallet);
      a.className = 'w';
      a.replaceChildren(el('i', { ariaHidden: 'true' }), el('span', { className: 'addr', textContent: short(wallet) }));
      if (unchecked.includes(wallet)) a.classList.add('un');
      div.append(a);
    }
    box.append(div);
  });
  return box;
}

function proof(link, color) {
  const dot = el('span', { className: 'dot' });
  dot.style.background = color;
  const line = el('p', { className: 'proof' }, dot, el('strong', {}, link.kind === 'direct_funding' ? 'One funded the other: ' : 'Same funder: '));
  if (link.kind === 'direct_funding') line.append(account(link.a), ' sent ', account(link.b), ' its first SOL.');
  else line.append('the first SOL of ', account(link.a), ' and ', account(link.b), ' leads back to ', account(link.via), '.');
  line.append(' Proof: ');
  [...new Set(link.signatures)].forEach((s, i) => line.append(i ? ', ' : '', signature(s, i + 1)));
  return line;
}

function resultText(r, failed) {
  if (r.funder) return ['funded by ', account(r.funder), r.status === 'busy' ? ' (this wallet is very active)' : ''];
  if (r.status === 'busy') return ['too busy to walk (may be an exchange or bot)'];
  return [failed ? 'not checked (the lookup failed)' : 'not found'];
}

function table(wallets, funding, failed) {
  const head = el('tr', {}, ...['Wallet', 'Result', 'First funding (UTC)'].map((t) => el('th', { textContent: t })));
  const rows = wallets.map((w) => el('tr', {},
    el('td', {}, account(w)),
    el('td', {}, ...resultText(funding[w], failed.has(w))),
    el('td', { textContent: day(funding[w].timestamp) })));
  return el('div', { className: 'scroll', tabIndex: 0 }, el('table', {}, el('thead', {}, head), el('tbody', {}, ...rows)));
}

function drawResult({ addresses, wallets, skipped, left, funding, failed }) {
  const n = wallets.length;
  const links = fundingLinks(wallets, funding);
  const groups = groupsOf(wallets, links);
  const unchecked = uncheckedWallets(wallets, funding, links);
  let headline = `${n} wallets. No shared funding found.`;
  if (links.length) headline = `${n} wallets, at most ${groups.length} separate buyer${groups.length > 1 ? 's' : ''}.`;
  else if (wallets.every((w) => !funding[w].funder)) headline = 'Could not check any of these wallets.';
  const nodes = [el('p', { className: 'answer', textContent: headline, tabIndex: -1 })];
  if (left) nodes.push(el('p', { textContent: `Only the first ${MAX_WALLETS} wallets were checked. ${left} more were left unchecked.` }));
  if (unchecked.length) nodes.push(el('p', { className: 'note', textContent: `${unchecked.length} of the ${n} wallets had no funder that could be compared. They have a dashed border.` }));
  if (failed.size) nodes.push(el('p', { className: 'note', textContent: 'Some lookups failed, so links may be missing. You can try again.' }));
  nodes.push(drawWallets(groups, unchecked), ...links.map((l) => proof(l, COLORS[groups.findIndex((g) => g.includes(l.a)) % COLORS.length])));
  nodes.push(el('h2', { textContent: 'What was found for each wallet' }), table(wallets, funding, failed));
  if (skipped.length) {
    const line = el('p', {}, 'Not wallets, left out: ');
    skipped.forEach((a, i) => line.append(i ? ', ' : '', account(a)));
    nodes.push(line);
  }
  nodes.push(
    el('p', { className: 'note', textContent: 'This page checks funding only. It does not check whether wallets buy in step; that needs trade history. Wallets with no link found may still belong to one person. A link shows wallets that act together, not who owns them.' }),
    el('p', {}, outside(`${REPO}#install`, 'Install the tool'), '. Or send me the alert: ', ...sendLinks(addresses), '.'),
  );
  show(...nodes);
  nodes[0].focus({ preventScroll: true });
}

async function check() {
  const addresses = extractAddresses($('alert').value);
  const { url, error } = rpcUrl();
  $('result').hidden = true;
  $('status').textContent = error ?? '';
  if (error) return;
  if (!url) { noSource(addresses); return; }

  running = new AbortController();
  const { signal } = running;
  const say = (text) => { if (!signal.aborted) $('status').textContent = text; };
  $('go').disabled = true;
  $('stop').hidden = false;
  try {
    const rpc = createRpc(url, { signal });
    say('Finding which addresses are wallets.');
    const split = await splitWallets(rpc, addresses.slice(0, MAX_ADDRESSES));
    const extra = addresses.length > MAX_ADDRESSES ? ` Only the first ${MAX_ADDRESSES} addresses were read.` : '';
    if (split.wallets.length < 2) {
      say(`Fewer than two of these addresses are wallets, so there is nothing to compare.${extra}`);
      return;
    }
    const wallets = split.wallets.slice(0, MAX_WALLETS);
    const failed = new Set();
    const funding = await trace(rpc, wallets, {
      signal,
      onError: (wallet) => failed.add(wallet),
      onProgress: ({ step, done, total }) => say(step === 0
        ? `Checked ${done} of ${total} wallets`
        : `Checking where the funders got their SOL (step ${step}): ${done} of ${total}`),
    });
    if (wallets.every((w) => failed.has(w))) {
      noSource(addresses);
      say('');
      return;
    }
    drawResult({ addresses, wallets, skipped: split.skipped, left: split.wallets.length - wallets.length, funding, failed });
    say(`Done. Checked ${wallets.length} wallets.${extra}`);
  } catch {
    if (signal.aborted) $('status').textContent = 'Stopped.';
    else {
      // The error is not printed: it must never carry the RPC URL onto the page.
      noSource(addresses);
      say('');
    }
  } finally {
    running = null;
    $('stop').hidden = true;
    countAddresses();
  }
}

$('alert').addEventListener('input', countAddresses);
$('go').addEventListener('click', check);
$('stop').addEventListener('click', () => { running?.abort(); $('go').focus(); });
countAddresses();
