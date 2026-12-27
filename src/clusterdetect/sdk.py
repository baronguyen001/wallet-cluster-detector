"""Synchronous and asynchronous entry points for auditing Solana alerts.

Sources are factories: each call owns and closes the sources it creates.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Coroutine, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from clusterdetect.audit import service
from clusterdetect.audit.funding import PUBLIC_RPC, HeliusFundingSource, RpcFundingSource
from clusterdetect.audit.run import GeckoPrices
from clusterdetect.audit.service import Sources

T = TypeVar("T")


@dataclass(frozen=True)
class WalletCheck:
    """Funding-only check; no link found does not prove independence.

    Frozen fields hold the service's mutable lists and dict without deep freezing them.
    """

    verdict: Literal["linked", "no_link_found", "unresolved"]
    linked_groups: list[list[str]]
    evidence: list[dict[str, Any]]
    unchecked: list[str]
    raw: dict[str, Any]

    @property
    def should_skip(self) -> bool:
        return self.verdict == "linked"


def _sources(rpc_url: str | None, helius_api_key: str | None) -> Sources:
    def create():
        funding = (
            HeliusFundingSource(f"https://mainnet.helius-rpc.com/?api-key={helius_api_key}")
            if helius_api_key
            else RpcFundingSource(rpc_url or os.getenv("SOLANA_RPC_URL") or PUBLIC_RPC)
        )
        return funding, GeckoPrices()

    return create


def _run(coroutine: Coroutine[Any, Any, T], async_name: str) -> T:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    coroutine.close()
    raise RuntimeError(f"A running event loop was found; use await {async_name}(...) instead.")


async def acheck_wallets(
    wallets: Sequence[str],
    *,
    rpc_url: str | None = None,
    helius_api_key: str | None = None,
    sources: Sources | None = None,
) -> WalletCheck:
    """Check funding links, preserving service validation and source cleanup."""
    raw = await service.check_wallets(
        {"wallets": list(wallets)},
        sources if sources is not None else _sources(rpc_url, helius_api_key),
    )
    verdict: Literal["linked", "no_link_found", "unresolved"] = (
        "linked" if raw["shrinks"] else "no_link_found" if raw["coverage"] >= 0.5 else "unresolved"
    )
    return WalletCheck(
        verdict=verdict,
        linked_groups=[group for group in raw["groups"] if len(group) > 1],
        evidence=raw["links"],
        unchecked=raw["unresolved"],
        raw=raw,
    )


def check_wallets(
    wallets: Sequence[str],
    *,
    rpc_url: str | None = None,
    helius_api_key: str | None = None,
    sources: Sources | None = None,
) -> WalletCheck:
    """Check funding links; inside an event loop use acheck_wallets instead."""
    return _run(
        acheck_wallets(wallets, rpc_url=rpc_url, helius_api_key=helius_api_key, sources=sources),
        "acheck_wallets",
    )


async def aaudit_signals(
    signals: Sequence[Mapping[str, Any]],
    *,
    trades: Sequence[Mapping[str, Any]] | None = None,
    delay_seconds: int = 60,
    rpc_url: str | None = None,
    helius_api_key: str | None = None,
    sources: Sources | None = None,
) -> dict[str, Any]:
    """Audit past alerts with the service's fixed 1h and 24h horizons."""
    return await service.audit_signals(
        {
            "signals": [dict(row) for row in signals],
            "trades": [dict(row) for row in trades] if trades is not None else [],
            "delay_seconds": delay_seconds,
        },
        sources if sources is not None else _sources(rpc_url, helius_api_key),
    )


def audit_signals(
    signals: Sequence[Mapping[str, Any]],
    *,
    trades: Sequence[Mapping[str, Any]] | None = None,
    delay_seconds: int = 60,
    rpc_url: str | None = None,
    helius_api_key: str | None = None,
    sources: Sources | None = None,
) -> dict[str, Any]:
    """Audit past alerts; inside an event loop use aaudit_signals instead."""
    return _run(
        aaudit_signals(
            signals,
            trades=trades,
            delay_seconds=delay_seconds,
            rpc_url=rpc_url,
            helius_api_key=helius_api_key,
            sources=sources,
        ),
        "aaudit_signals",
    )
