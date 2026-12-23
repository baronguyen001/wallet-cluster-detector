"""Estimate how many separate actors are behind a group of wallets.

Wallets are joined when evidence links them. ``at_most`` is the number of groups that remain:
the true number of actors can be lower, because a missing link is not proof of independence.
Wallets that could not be checked either way are listed, so a thin answer looks thin.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from itertools import combinations
from typing import Any

from clusterdetect.audit.funding import Funding


@dataclass(frozen=True)
class Link:
    a: str
    b: str
    kind: str  # shared_funder | direct_funding | co_trading
    via: str | None = None
    signatures: tuple[str, ...] = ()
    detail: str = ""


@dataclass
class Independence:
    wallets: int
    at_most: int
    groups: list[list[str]]
    links: list[Link] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)

    @property
    def shrinks(self) -> bool:
        return self.at_most < self.wallets

    @property
    def coverage(self) -> float:
        """Share of wallets with enough trading history or a resolved funder to be checked."""

        return 1 - len(self.unresolved) / self.wallets if self.wallets else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "shrinks": self.shrinks, "coverage": round(self.coverage, 3)}


def ancestors(wallet: str, funding: Mapping[str, Funding], hops: int) -> dict[str, tuple[str, ...]]:
    """Funders above ``wallet``, nearest first, mapped to the transactions that prove the path.

    Stops at busy accounts and at funders that could not be checked: either could be an exchange.
    """

    found: dict[str, tuple[str, ...]] = {}
    current = wallet
    proof: tuple[str, ...] = ()
    for _ in range(hops):
        record = funding.get(current)
        if not record or not record.funder or record.funder == wallet or record.funder in found:
            break
        upper = funding.get(record.funder)
        if upper is None or upper.status != "funded":
            break
        proof = (*proof, record.signature or "")
        found[record.funder] = proof
        current = record.funder
    return found


def funding_links(wallets: Sequence[str], funding: Mapping[str, Funding], hops: int) -> list[Link]:
    above = {w: ancestors(w, funding, hops) for w in wallets}
    links: list[Link] = []
    for a, b in combinations(wallets, 2):
        direct = next(
            (
                funding[child]
                for child, parent in ((a, b), (b, a))
                if child in funding and funding[child].funder == parent
            ),
            None,
        )
        if direct:
            links.append(Link(a, b, "direct_funding", signatures=(direct.signature or "",)))
            continue
        shared = next((addr for addr in above[a] if addr in above[b]), None)
        if shared:
            proof = (*above[a][shared], *above[b][shared])
            links.append(Link(a, b, "shared_funder", via=shared, signatures=proof))
    return links


def comparable_wallets(
    wallets: Sequence[str],
    history: Iterable[Mapping[str, Any]],
    *,
    exclude_token: str | None = None,
    before_ts: int | None = None,
    min_tokens: int = 3,
) -> set[str]:
    """Wallets with enough earlier buys for a co-trading check to be able to find anything."""

    tokens: dict[str, set[str]] = {w: set() for w in wallets}
    for swap in history:
        wallet, token = swap.get("wallet"), swap.get("token_mint")
        if wallet not in tokens or not token or token == exclude_token or swap.get("side") != "buy":
            continue
        if before_ts is None or int(swap["timestamp"]) < before_ts:
            tokens[str(wallet)].add(token)
    return {w for w, seen in tokens.items() if len(seen) >= min_tokens}


def co_trading_links(
    wallets: Sequence[str],
    history: Iterable[Mapping[str, Any]],
    *,
    exclude_token: str | None = None,
    before_ts: int | None = None,
    window_seconds: int = 2,
    min_tokens: int = 3,
) -> list[Link]:
    """Link wallets that repeatedly bought the same tokens within seconds of each other."""

    group = set(wallets)
    first_buy: dict[str, dict[str, int]] = {}
    for swap in history:
        wallet, token = swap.get("wallet"), swap.get("token_mint")
        if wallet not in group or not token or token == exclude_token or swap.get("side") != "buy":
            continue
        ts = int(swap["timestamp"])
        if before_ts is not None and ts >= before_ts:
            continue  # evidence must exist at the time of the signal
        tokens = first_buy.setdefault(str(wallet), {})
        tokens[token] = min(ts, tokens.get(token, ts))
    links: list[Link] = []
    for a, b in combinations(wallets, 2):
        both = first_buy.get(a, {}).keys() & first_buy.get(b, {}).keys()
        close = [t for t in both if abs(first_buy[a][t] - first_buy[b][t]) <= window_seconds]
        if len(close) >= min_tokens:
            detail = f"{len(close)} other tokens bought within {window_seconds}s of each other"
            links.append(Link(a, b, "co_trading", detail=detail))
    return links


def estimate(
    wallets: Sequence[str],
    funding: Mapping[str, Funding],
    *,
    hops: int = 2,
    extra_links: Sequence[Link] = (),
    comparable: Iterable[str] = (),
) -> Independence:
    wallets = list(dict.fromkeys(wallets))
    links = [*funding_links(wallets, funding, hops), *extra_links]
    parent = {w: w for w in wallets}

    def root(w: str) -> str:
        while parent[w] != w:
            parent[w] = parent[parent[w]]
            w = parent[w]
        return w

    for link in links:
        parent[root(link.a)] = root(link.b)
    groups: dict[str, list[str]] = {}
    for w in wallets:
        groups.setdefault(root(w), []).append(w)
    checked = {w for link in links for w in (link.a, link.b)} | set(comparable)
    return Independence(
        wallets=len(wallets),
        at_most=len(groups),
        groups=sorted(groups.values(), key=len, reverse=True),
        links=links,
        unresolved=[w for w in wallets if w not in checked and not ancestors(w, funding, hops)],
    )
