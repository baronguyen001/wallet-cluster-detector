import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  RpcError, SYSTEM_PROGRAM, ancestors, createRpc, extractAddresses, findSolSender, fundingLinks, groupsOf,
  lookupFunding, splitWallets, trace, uncheckedWallets,
} from './funding.mjs';

const A = 'A'.repeat(44);
const B = 'B'.repeat(44);
const C = 'C'.repeat(44);
const D = 'D'.repeat(44);
const F = 'F'.repeat(44);
const G = 'G'.repeat(44);
const sig = (c) => c.repeat(88);

const transfer = (source, destination, lamports) => ({ programId: SYSTEM_PROGRAM, parsed: { type: 'transfer', info: { source, destination, lamports } } });
const tx = (instructions, { err = null, inner = [], signature = sig('2'), blockTime = 100 } = {}) => ({
  blockTime,
  transaction: { signatures: [signature], message: { instructions } },
  meta: { err, innerInstructions: inner.length ? [{ instructions: inner }] : [] },
});
const page = (n) => Array.from({ length: n }, (_, i) => ({ signature: `s${i}`, err: null, blockTime: 1 }));

// An endpoint without the Helius method. funding: { wallet: [funder, signature] }.
function genericRpc(funding, { busy = [], broken = [] } = {}) {
  const calls = [];
  const rpc = async (method, params) => {
    calls.push(method);
    if (method === 'getTransactionsForAddress') throw new RpcError(`${method} failed`, { code: -32601 });
    if (method === 'getSignaturesForAddress') {
      const [wallet] = params;
      if (broken.includes(wallet)) throw new RpcError(`${method} failed`, { status: 403 });
      if (busy.includes(wallet)) return page(1000);
      return funding[wallet] ? [{ signature: funding[wallet][1], err: null, blockTime: 1700 }] : [];
    }
    const [wallet, [funder]] = Object.entries(funding).find(([, [, s]]) => s === params[0]);
    return tx([transfer(funder, wallet, 5_000_000)]);
  };
  rpc.calls = calls;
  return rpc;
}

test('extracts unique addresses from messy text and links, in order', () => {
  const text = `Token: ${D}!\n 1) ${A},${B}\nhttps://solscan.io/account/${C}?cluster=x
https://gmgn.ai/sol/address/ref123_${A} https://dexscreener.com/solana/${B} https://birdeye.so/token/${D}?chain=solana`;
  assert.deepEqual(extractAddresses(text), [D, A, B, C]);
});

test('ignores strings that are too short, too long or not base58', () => {
  assert.deepEqual(extractAddresses(`${'A'.repeat(31)} ${'A'.repeat(45)} ${sig('2')} 0${'0'.repeat(40)} hello`), []);
});

test('empty input gives empty results', () => {
  assert.deepEqual(extractAddresses(''), []);
  assert.deepEqual(fundingLinks([], {}), []);
  assert.deepEqual(groupsOf([], []), []);
});

test('findSolSender picks the largest transfer and ignores dust', () => {
  assert.deepEqual(findSolSender(tx([transfer(B, A, 2_000_000), transfer(C, A, 9_000_000)]), A), { sender: C, lamports: 9000000 });
  assert.equal(findSolSender(tx([transfer(B, A, 999_999)]), A), null);
  assert.deepEqual(findSolSender(tx([transfer(B, A, 1_000_000)]), A), { sender: B, lamports: 1000000 });
});

test('findSolSender ignores failed transactions', () => {
  assert.equal(findSolSender(tx([transfer(B, A, 5_000_000)], { err: { InstructionError: [] } }), A), null);
});

test('findSolSender reads inner instructions and newAccount', () => {
  const create = { programId: SYSTEM_PROGRAM, parsed: { type: 'createAccount', info: { source: B, newAccount: A, lamports: 3_000_000 } } };
  assert.deepEqual(findSolSender(tx([], { inner: [create] }), A), { sender: B, lamports: 3000000 });
});

test('generic lookup finds the funder', async () => {
  const rpc = genericRpc({ [A]: [F, sig('3')] });
  assert.deepEqual(await lookupFunding(rpc, A), { wallet: A, status: 'funded', funder: F, signature: sig('3'), timestamp: 1700, lamports: 5000000 });
});

test('generic lookup says busy after two full pages', async () => {
  const rpc = genericRpc({}, { busy: [A] });
  assert.deepEqual(await lookupFunding(rpc, A), { wallet: A, status: 'busy', funder: null, signature: null, timestamp: null, lamports: null });
  assert.equal(rpc.calls.filter((m) => m === 'getSignaturesForAddress').length, 2);
});

test('generic lookup says unknown when nothing is found or the lookup throws', async () => {
  const unknown = { wallet: A, status: 'unknown', funder: null, signature: null, timestamp: null, lamports: null };
  assert.deepEqual(await lookupFunding(genericRpc({}), A), unknown);
  const failed = [];
  assert.deepEqual(await lookupFunding(genericRpc({}, { broken: [A] }), A, { onError: (w) => failed.push(w) }), unknown);
  assert.deepEqual(failed, [A]);
});

function heliusRpc(signatures) {
  return async (method) => {
    if (method === 'getTransactionsForAddress') return { data: [tx([transfer(F, A, 7_000_000)], { signature: sig('4'), blockTime: 42 })] };
    if (method === 'getSignaturesForAddress') return page(signatures);
    throw new Error(`unexpected ${method}`);
  };
}

test('Helius lookup finds the funder', async () => {
  assert.deepEqual(await lookupFunding(heliusRpc(10), A), { wallet: A, status: 'funded', funder: F, signature: sig('4'), timestamp: 42, lamports: 7000000 });
});

test('Helius lookup keeps the funder of a busy wallet', async () => {
  const got = await lookupFunding(heliusRpc(1000), A);
  assert.equal(got.status, 'busy');
  assert.equal(got.funder, F);
});

test('falls back to the generic path once the Helius method is not found', async () => {
  const rpc = genericRpc({ [A]: [F, sig('3')], [B]: [F, sig('5')] });
  assert.equal((await lookupFunding(rpc, A)).funder, F);
  assert.equal((await lookupFunding(rpc, B)).funder, F);
  assert.equal(rpc.calls.filter((m) => m === 'getTransactionsForAddress').length, 1);
});

test('links a wallet to the wallet it funded', async () => {
  const funding = await trace(genericRpc({ [B]: [A, sig('6')] }), [A, B]);
  assert.deepEqual(fundingLinks([A, B], funding), [{ a: A, b: B, kind: 'direct_funding', via: null, signatures: [sig('6')] }]);
});

test('links two wallets through a shared funder one hop up', async () => {
  const rpc = genericRpc({ [A]: [F, sig('3')], [B]: [F, sig('4')], [F]: [G, sig('5')] });
  const funding = await trace(rpc, [A, B]);
  assert.deepEqual(fundingLinks([A, B], funding), [{ a: A, b: B, kind: 'shared_funder', via: F, signatures: [sig('3'), sig('4')] }]);
});

test('links two wallets through a shared funder two hops up', async () => {
  const rpc = genericRpc({ [A]: [C, sig('3')], [B]: [D, sig('4')], [C]: [F, sig('5')], [D]: [F, sig('6')], [F]: [G, sig('7')] });
  const funding = await trace(rpc, [A, B]);
  assert.deepEqual(fundingLinks([A, B], funding), [{ a: A, b: B, kind: 'shared_funder', via: F, signatures: [sig('3'), sig('5'), sig('4'), sig('6')] }]);
  assert.deepEqual([...ancestors(A, funding, 1).keys()], [C]);
});

test('a busy shared funder never links wallets', async () => {
  const funding = await trace(genericRpc({ [A]: [F, sig('3')], [B]: [F, sig('4')] }, { busy: [F] }), [A, B]);
  assert.deepEqual(fundingLinks([A, B], funding), []);
  assert.deepEqual(uncheckedWallets([A, B], funding, []), [A, B]);
});

test('an unknown shared funder never links wallets', async () => {
  const funding = await trace(genericRpc({ [A]: [F, sig('3')], [B]: [F, sig('4')] }), [A, B]);
  assert.deepEqual(fundingLinks([A, B], funding), []);
});

test('trace reports progress for each level', async () => {
  const seen = [];
  await trace(genericRpc({ [A]: [F, sig('3')] }), [A], { onProgress: (p) => seen.push(`${p.step}:${p.done}/${p.total}`) });
  assert.deepEqual(seen, ['0:0/1', '0:1/1', '1:0/1', '1:1/1']);
});

test('groupsOf joins chains and puts the largest group first', () => {
  assert.deepEqual(groupsOf([A, B, C, D], [{ a: B, b: C }, { a: C, b: D }]), [[B, C, D], [A]]);
});

test('splitWallets keeps system accounts and empty addresses, skips the rest', async () => {
  const sent = [];
  const rpc = async (method, [addresses]) => {
    sent.push(method, addresses);
    return { value: [{ owner: SYSTEM_PROGRAM }, null, { owner: 'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA' }] };
  };
  const bad = 'z'.repeat(44); // base58, but longer than 32 bytes
  assert.deepEqual(await splitWallets(rpc, [A, B, C, bad]), { wallets: [A, B], skipped: [C, bad] });
  assert.deepEqual(sent, ['getMultipleAccounts', [A, B, C]]);
});

const reply = (status, body) => ({ status, text: async () => JSON.stringify(body) });

test('createRpc retries rate limits and network errors', async () => {
  const replies = [reply(429, {}), null, reply(503, {}), reply(200, { result: 5 })];
  const waits = [];
  const rpc = createRpc('https://rpc.test', {
    minIntervalMs: 0,
    sleep: async (ms) => waits.push(ms),
    fetch: async () => { const r = replies.shift(); if (!r) throw new TypeError('offline'); return r; },
  });
  assert.equal(await rpc('getSlot', []), 5);
  assert.deepEqual(waits, [1000, 2000, 3000]);
});

test('createRpc gives up after four retries', async () => {
  let calls = 0;
  const rpc = createRpc('https://rpc.test', { minIntervalMs: 0, sleep: async () => {}, fetch: async () => { calls += 1; return reply(429, {}); } });
  await assert.rejects(rpc('getSlot', []), { status: 429 });
  assert.equal(calls, 5);
});

test('createRpc exposes the JSON-RPC error code without retrying', async () => {
  let calls = 0;
  const rpc = createRpc('https://rpc.test', { minIntervalMs: 0, fetch: async () => { calls += 1; return reply(200, { error: { code: -32601 } }); } });
  await assert.rejects(rpc('nope', []), { code: -32601 });
  assert.equal(calls, 1);
});

test('a stopped run throws instead of reporting unknown wallets', async () => {
  const stop = new AbortController();
  stop.abort();
  const rpc = createRpc('https://rpc.test', { signal: stop.signal, fetch: async () => reply(200, {}) });
  await assert.rejects(trace(rpc, [A], { signal: stop.signal }), { name: 'AbortError' });
});
