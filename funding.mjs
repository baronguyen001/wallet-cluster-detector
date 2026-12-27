// The funding check from src/clusterdetect/audit (funding.py and independence.py), in the browser.
// Read-only JSON-RPC calls. No page access here, so Node can import and test it.

export const SYSTEM_PROGRAM = '11111111111111111111111111111111';
export const MIN_FUNDING_LAMPORTS = 1_000_000; // below 0.001 SOL is dust or spam, not funding

const BASE58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
const ADDRESS = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;
const SIGNATURE = /^[1-9A-HJ-NP-Za-km-z]{64,90}$/;

export const isAddress = (s) => typeof s === 'string' && ADDRESS.test(s);
export const isSignature = (s) => typeof s === 'string' && SIGNATURE.test(s);

export function extractAddresses(text) {
  // Whole runs of letters and digits only, so a piece of a longer string is never taken.
  return [...new Set((String(text).match(/[A-Za-z0-9]+/g) ?? []).filter(isAddress))];
}

// An address is 32 bytes. One string that is not would make the RPC refuse the whole batch.
function isPublicKey(s) {
  if (!isAddress(s)) return false;
  let n = 0n;
  for (const c of s) n = n * 58n + BigInt(BASE58.indexOf(c));
  let bytes = s.length - s.replace(/^1+/, '').length;
  for (; n > 0n; n >>= 8n) bytes += 1;
  return bytes === 32;
}

export class RpcError extends Error {
  constructor(message, { code = null, status = null } = {}) {
    super(message);
    this.name = 'RpcError';
    this.code = code;
    this.status = status;
  }
}

const delay = (ms, signal) => new Promise((resolve, reject) => {
  if (signal?.aborted) { reject(signal.reason); return; }
  const stop = () => { clearTimeout(timer); reject(signal.reason); };
  const timer = setTimeout(() => { signal?.removeEventListener('abort', stop); resolve(); }, ms);
  signal?.addEventListener('abort', stop, { once: true });
});

export function createRpc(url, { fetch: send = globalThis.fetch, minIntervalMs = 250, signal, sleep = delay, timeoutMs = 30_000 } = {}) {
  const queues = new Map();
  const next = new Map();

  async function call(method, params) {
    let last = new RpcError(`${method} kept failing`);
    for (let attempt = 0; attempt < 5; attempt += 1) {
      if (attempt) await sleep(1000 * attempt, signal);
      const wait = (next.get(method) ?? 0) - Date.now();
      if (wait > 0) await sleep(wait, signal);
      signal?.throwIfAborted();
      next.set(method, Date.now() + minIntervalMs);
      let response;
      let body = null;
      try {
        const limit = AbortSignal.timeout(timeoutMs);
        response = await send(url, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }),
          signal: signal ? AbortSignal.any([signal, limit]) : limit,
        });
        if (response.status !== 429 && response.status < 500) {
          const text = await response.text();
          try { body = JSON.parse(text); } catch { body = null; }
        }
      } catch {
        signal?.throwIfAborted();
        last = new RpcError(`${method}: network error`);
        continue;
      }
      const { status } = response;
      if (status === 429 || status >= 500) {
        last = new RpcError(`${method} failed with HTTP ${status}`, { status });
        continue;
      }
      if (body?.error) throw new RpcError(`${method} failed`, { code: body.error.code ?? null, status });
      if (status !== 200 || !body) throw new RpcError(`${method} failed with HTTP ${status}`, { status });
      return body.result;
    }
    throw last;
  }

  // One request at a time for each method.
  return (method, params) => {
    const run = (queues.get(method) ?? Promise.resolve()).then(() => call(method, params));
    queues.set(method, run.catch(() => {}));
    return run;
  };
}

export async function splitWallets(rpc, addresses) {
  const valid = addresses.filter(isPublicKey);
  const accounts = new Map();
  if (valid.length) {
    const result = await rpc('getMultipleAccounts', [valid, { encoding: 'base64', dataSlice: { offset: 0, length: 0 } }]);
    if (!Array.isArray(result?.value) || result.value.length !== valid.length) throw new RpcError('getMultipleAccounts gave no accounts');
    valid.forEach((a, i) => accounts.set(a, result.value[i]));
  }
  const wallets = [];
  const skipped = [];
  for (const address of addresses) {
    const account = accounts.get(address);
    const isWallet = accounts.has(address) && (account === null || account.owner === SYSTEM_PROGRAM);
    (isWallet ? wallets : skipped).push(address);
  }
  return { wallets, skipped };
}

export function findSolSender(tx, wallet) {
  if (!tx || tx.meta?.err) return null;
  const instructions = [...(tx.transaction?.message?.instructions ?? [])];
  for (const inner of tx.meta?.innerInstructions ?? []) instructions.push(...(inner.instructions ?? []));
  let best = null;
  for (const ix of instructions) {
    if (ix.programId !== SYSTEM_PROGRAM || !ix.parsed || typeof ix.parsed !== 'object') continue;
    const info = ix.parsed.info ?? {};
    const target = info.destination || info.newAccount;
    const sender = info.source;
    const lamports = Number(info.lamports ?? 0);
    if (target !== wallet || !isAddress(sender) || sender === wallet || lamports < MIN_FUNDING_LAMPORTS) continue;
    if (!best || lamports > best.lamports) best = { sender, lamports };
  }
  return best;
}

const record = (wallet, status, found = null, signature = null, timestamp = null) => ({
  wallet,
  status,
  funder: found?.sender ?? null,
  signature: isSignature(signature) ? signature : null,
  timestamp: timestamp ?? null,
  lamports: found?.lamports ?? null,
});

const PAGE_SIZE = 1000;

// Returns { full, oldest }: full means the history is longer than maxPages pages.
async function walkSignatures(rpc, wallet, maxPages, inspect) {
  let before = null;
  let oldest = [];
  for (let i = 0; i < maxPages; i += 1) {
    const options = { limit: PAGE_SIZE };
    if (before) options.before = before;
    const page = (await rpc('getSignaturesForAddress', [wallet, options])) ?? [];
    if (page.length) {
      oldest = page.slice(-inspect);
      before = page[page.length - 1].signature;
    }
    if (page.length < PAGE_SIZE) return { full: false, oldest };
  }
  return { full: true, oldest };
}

async function genericLookup(rpc, wallet) {
  const { full, oldest } = await walkSignatures(rpc, wallet, 2, 3);
  if (full) return record(wallet, 'busy');
  for (const item of oldest.reverse()) {
    if (item.err) continue;
    const tx = await rpc('getTransaction', [item.signature, { maxSupportedTransactionVersion: 1, encoding: 'jsonParsed' }]);
    const found = findSolSender(tx, wallet);
    if (found) return record(wallet, 'funded', found, item.signature, item.blockTime);
  }
  return record(wallet, 'unknown');
}

async function heliusLookup(rpc, wallet) {
  const options = { transactionDetails: 'full', sortOrder: 'asc', limit: 25, encoding: 'jsonParsed', maxSupportedTransactionVersion: 1 };
  const result = await rpc('getTransactionsForAddress', [wallet, options]);
  for (const tx of result?.data ?? []) {
    const found = findSolSender(tx, wallet);
    if (!found) continue;
    const { full } = await walkSignatures(rpc, wallet, 5, 1);
    return record(wallet, full ? 'busy' : 'funded', found, tx.transaction?.signatures?.[0], tx.blockTime);
  }
  return record(wallet, 'unknown');
}

// Endpoints that answered that they do not have getTransactionsForAddress.
const generic = new WeakSet();
const noSuchMethod = (e) => e?.code === -32601 || e?.status === 404 || e?.status === 405;

export async function lookupFunding(rpc, wallet, { signal, onError } = {}) {
  try {
    if (!generic.has(rpc)) {
      try {
        return await heliusLookup(rpc, wallet);
      } catch (e) {
        // Only the Helius method itself may switch this endpoint to the generic path.
        if (!noSuchMethod(e) || !e.message.startsWith('getTransactionsForAddress')) throw e;
        generic.add(rpc);
      }
    }
    return await genericLookup(rpc, wallet);
  } catch (e) {
    signal?.throwIfAborted();
    onError?.(wallet, e);
    return record(wallet, 'unknown');
  }
}

export async function trace(rpc, wallets, { hops = 2, onProgress, onError, signal } = {}) {
  const seen = {};
  let level = [...new Set(wallets)];
  // One level past hops is only needed to learn whether the last funder is busy.
  for (let step = 0; step <= hops && level.length; step += 1) {
    const total = level.length;
    let done = 0;
    onProgress?.({ step, done, total });
    const results = await Promise.all(level.map(async (wallet) => {
      const result = await lookupFunding(rpc, wallet, { signal, onError });
      done += 1;
      onProgress?.({ step, done, total });
      return result;
    }));
    for (const r of results) seen[r.wallet] = r;
    // Nothing above a busy funder can link wallets, so stop there.
    const up = results.filter((r) => r.funder && (step === 0 || r.status === 'funded')).map((r) => r.funder);
    level = [...new Set(up)].filter((w) => !seen[w]);
  }
  return seen;
}

// Funders above a wallet, nearest first, mapped to the transactions that prove the path.
// Stops at busy and unchecked funders: either could be an exchange.
export function ancestors(wallet, funding, hops = 2) {
  const found = new Map();
  let current = wallet;
  let proof = [];
  for (let i = 0; i < hops; i += 1) {
    const r = funding[current];
    if (!r || !r.funder || r.funder === wallet || found.has(r.funder)) break;
    if (funding[r.funder]?.status !== 'funded') break;
    proof = [...proof, r.signature ?? ''];
    found.set(r.funder, proof);
    current = r.funder;
  }
  return found;
}

// For direct_funding, a is always the sender and b the wallet that got the SOL.
export function fundingLinks(wallets, funding, hops = 2) {
  const above = new Map(wallets.map((w) => [w, ancestors(w, funding, hops)]));
  const links = [];
  for (let i = 0; i < wallets.length; i += 1) {
    for (let j = i + 1; j < wallets.length; j += 1) {
      const [a, b] = [wallets[i], wallets[j]];
      const child = funding[a]?.funder === b ? a : funding[b]?.funder === a ? b : null;
      if (child) {
        links.push({ a: funding[child].funder, b: child, kind: 'direct_funding', via: null, signatures: [funding[child].signature ?? ''] });
        continue;
      }
      const shared = [...above.get(a).keys()].find((x) => above.get(b).has(x));
      if (shared) links.push({ a, b, kind: 'shared_funder', via: shared, signatures: [...above.get(a).get(shared), ...above.get(b).get(shared)] });
    }
  }
  return links;
}

export function groupsOf(wallets, links) {
  const parent = new Map(wallets.map((w) => [w, w]));
  const root = (w) => (parent.get(w) === w ? w : root(parent.get(w)));
  for (const l of links) parent.set(root(l.a), root(l.b));
  const groups = new Map();
  for (const w of parent.keys()) groups.set(root(w), [...(groups.get(root(w)) ?? []), w]);
  return [...groups.values()].sort((a, b) => b.length - a.length);
}

// Wallets with no link and no funder that could be compared.
export function uncheckedWallets(wallets, funding, links, hops = 2) {
  const linked = new Set(links.flatMap((l) => [l.a, l.b]));
  return wallets.filter((w) => !linked.has(w) && !ancestors(w, funding, hops).size);
}
