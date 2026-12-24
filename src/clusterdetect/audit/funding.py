"""Trace who first sent SOL to a wallet, using read-only Solana JSON-RPC calls.

A result is always one of three things: a funder with the transaction that proves it, a
``busy`` account whose history is too long to walk (exchange, bot or router), or ``unknown``.
Busy accounts never link two wallets: thousands of strangers share an exchange hot wallet.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any, Protocol

import httpx

PUBLIC_RPC = "https://api.mainnet-beta.solana.com"
SYSTEM_PROGRAM = "11111111111111111111111111111111"
MIN_FUNDING_LAMPORTS = 1_000_000  # below 0.001 SOL is dust or spam, not funding


@dataclass(frozen=True)
class Funding:
    wallet: str
    status: str  # funded | busy | unknown
    funder: str | None = None
    signature: str | None = None
    timestamp: int | None = None
    lamports: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FundingSource(Protocol):
    async def funding(self, wallet: str) -> Funding: ...


def find_sol_sender(tx: dict[str, Any] | None, wallet: str) -> tuple[str, int] | None:
    """Return (sender, lamports) for the largest SOL transfer into ``wallet`` in a parsed tx."""

    if not tx or (tx.get("meta") or {}).get("err"):
        return None
    message = (tx.get("transaction") or {}).get("message") or {}
    instructions = list(message.get("instructions") or [])
    for inner in (tx.get("meta") or {}).get("innerInstructions") or []:
        instructions.extend(inner.get("instructions") or [])
    best: tuple[str, int] | None = None
    for ix in instructions:
        parsed = ix.get("parsed")
        if ix.get("programId") != SYSTEM_PROGRAM or not isinstance(parsed, dict):
            continue
        info = parsed.get("info") or {}
        target = info.get("destination") or info.get("newAccount")
        sender = info.get("source")
        lamports = int(info.get("lamports") or 0)
        if target != wallet or not sender or sender == wallet or lamports < MIN_FUNDING_LAMPORTS:
            continue
        if best is None or lamports > best[1]:
            best = (sender, lamports)
    return best


class RpcFundingSource:
    """Works with any Solana RPC endpoint, including the public one (slowly)."""

    def __init__(
        self,
        rpc_url: str = PUBLIC_RPC,
        *,
        max_pages: int = 2,
        page_size: int = 1000,
        inspect: int = 3,
        min_interval: float = 1.05,
        client: httpx.AsyncClient | None = None,
    ):
        self.rpc_url = rpc_url
        self.max_pages = max_pages
        self.page_size = page_size
        self.inspect = inspect
        self.min_interval = min_interval
        self.client = client or httpx.AsyncClient(timeout=30)
        self.calls = 0
        self._cache: dict[str, Funding] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._next: dict[str, float] = {}

    async def close(self) -> None:
        await self.client.aclose()

    async def _rpc(self, method: str, params: list[Any]) -> Any:
        # The public endpoint limits each method separately, so pace each one separately.
        lock = self._locks.setdefault(method, asyncio.Lock())
        for attempt in range(5):
            async with lock:
                loop = asyncio.get_running_loop()
                wait = self._next.get(method, 0.0) - loop.time()
                if wait > 0:
                    await asyncio.sleep(wait)
                self._next[method] = loop.time() + self.min_interval
            self.calls += 1
            try:
                r = await self.client.post(
                    self.rpc_url,
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                )
            except httpx.HTTPError:
                await asyncio.sleep(1 + attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                await asyncio.sleep(2 * (attempt + 1))
                continue
            body = r.json() if r.status_code == 200 else {}
            if "error" in body or r.status_code != 200:
                raise RuntimeError(f"{method} failed with HTTP {r.status_code}")
            return body.get("result")
        raise RuntimeError(f"{method} kept failing")

    async def funding(self, wallet: str) -> Funding:
        if wallet not in self._cache:
            try:
                self._cache[wallet] = await self._lookup(wallet)
            except RuntimeError:
                return Funding(wallet, "unknown")  # not cached, so a later run can retry
        return self._cache[wallet]

    async def _lookup(self, wallet: str) -> Funding:
        before: str | None = None
        oldest: list[dict[str, Any]] = []
        for _ in range(self.max_pages):
            options: dict[str, Any] = {"limit": self.page_size}
            if before:
                options["before"] = before
            page = await self._rpc("getSignaturesForAddress", [wallet, options]) or []
            if page:
                oldest = page[-self.inspect :]
                before = page[-1]["signature"]
            if len(page) < self.page_size:
                break
        else:
            return Funding(wallet, "busy")
        for item in reversed(oldest):
            if item.get("err"):
                continue
            tx = await self._rpc(
                "getTransaction",
                [
                    item["signature"],
                    {"maxSupportedTransactionVersion": 1, "encoding": "jsonParsed"},
                ],
            )
            found = find_sol_sender(tx, wallet)
            if found:
                return Funding(
                    wallet, "funded", found[0], item["signature"], item.get("blockTime"), found[1]
                )
        return Funding(wallet, "unknown")


class HeliusFundingSource(RpcFundingSource):
    """Reads a wallet's oldest transactions first, so very active wallets resolve too.

    ``getTransactionsForAddress`` with ascending order is a Helius extension. A busy wallet keeps
    its funder here, but it still never counts as the shared funder of two other wallets.
    """

    def __init__(
        self,
        rpc_url: str,
        *,
        oldest: int = 25,
        max_pages: int = 5,
        min_interval: float = 0.22,
        **kw: Any,
    ):
        super().__init__(rpc_url, max_pages=max_pages, min_interval=min_interval, **kw)
        self.oldest = oldest

    async def _lookup(self, wallet: str) -> Funding:
        options = {
            "transactionDetails": "full",
            "sortOrder": "asc",
            "limit": self.oldest,
            "encoding": "jsonParsed",
            "maxSupportedTransactionVersion": 1,
        }
        result = await self._rpc("getTransactionsForAddress", [wallet, options]) or {}
        for tx in result.get("data") or []:
            found = find_sol_sender(tx, wallet)
            if found:
                status = "busy" if await self._is_busy(wallet) else "funded"
                signature = tx["transaction"]["signatures"][0]
                return Funding(wallet, status, found[0], signature, tx.get("blockTime"), found[1])
        return Funding(wallet, "unknown")

    async def _is_busy(self, wallet: str) -> bool:
        before: str | None = None
        for _ in range(self.max_pages):
            options: dict[str, Any] = {"limit": self.page_size}
            if before:
                options["before"] = before
            page = await self._rpc("getSignaturesForAddress", [wallet, options]) or []
            if len(page) < self.page_size:
                return False
            before = page[-1]["signature"]
        return True


async def trace(
    source: FundingSource, wallets: Iterable[str], *, hops: int = 2
) -> dict[str, Funding]:
    """Look up the funder of every wallet, then of every funder, up to ``hops`` levels."""

    seen: dict[str, Funding] = {}
    level = list(dict.fromkeys(wallets))
    # One level past ``hops`` is only needed to learn whether the last funder is busy.
    for step in range(hops + 1):
        results = await asyncio.gather(*(source.funding(w) for w in level))
        seen.update({f.wallet: f for f in results})
        # Nothing above a busy funder can link wallets, so stop there.
        up = [f.funder for f in results if f.funder and (step == 0 or f.status == "funded")]
        level = [w for w in dict.fromkeys(up) if w not in seen]
        if not level:
            break
    return seen
