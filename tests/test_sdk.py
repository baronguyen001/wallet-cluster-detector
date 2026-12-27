import asyncio
from dataclasses import FrozenInstanceError
from types import MappingProxyType

import pytest

from clusterdetect import WalletCheck, audit_signals, check_wallets
from clusterdetect.audit import service
from clusterdetect.audit.funding import Funding
from clusterdetect.sdk import aaudit_signals, acheck_wallets

W = ["A" * 40, "B" * 40]


class Funders:
    def __init__(self, mode="linked"):
        self.mode = mode
        self.closed = False

    async def funding(self, wallet):
        if self.mode == "linked" and wallet == W[0]:
            return Funding(wallet, "funded", W[1], "demo-transfer", 1, 1000000)
        if self.mode == "apart":
            parent = {W[0]: "F", W[1]: "G", "F": "X", "G": "Y"}.get(wallet)
            if parent:
                return Funding(wallet, "funded", parent, "proof", 1, 1000000)
        return Funding(wallet, "unknown")

    async def close(self):
        self.closed = True


class Prices:
    def __init__(self):
        self.closed = False

    async def candles(self, token, start, end):
        return []

    async def close(self):
        self.closed = True


def sources():
    return Funders(), Prices()


def test_linked_wallets_and_raw():
    funding, prices = sources()
    result = check_wallets(tuple(W), sources=lambda: (funding, prices))
    assert isinstance(result, WalletCheck)
    assert result.verdict == "linked"
    assert result.should_skip is True
    assert result.linked_groups == [["A" * 40, "B" * 40]]
    assert result.unchecked == []
    assert result.evidence == [
        {
            "a": "A" * 40,
            "b": "B" * 40,
            "kind": "direct_funding",
            "via": None,
            "signatures": ("demo-transfer",),
            "detail": "",
        }
    ]
    assert result.raw == {
        "wallets": 2,
        "at_most": 1,
        "groups": [["A" * 40, "B" * 40]],
        "links": [
            {
                "a": "A" * 40,
                "b": "B" * 40,
                "kind": "direct_funding",
                "via": None,
                "signatures": ("demo-transfer",),
                "detail": "",
            }
        ],
        "unresolved": [],
        "shrinks": True,
        "coverage": 1.0,
        "note": "At most 1 separate actors behind 2 wallets. No link found does not prove independence.",
    }
    assert funding.closed is True
    assert prices.closed is True
    with pytest.raises(FrozenInstanceError):
        result.verdict = "unresolved"


def test_no_link_found():
    result = check_wallets(W, sources=lambda: (Funders("apart"), Prices()))
    assert result.verdict == "no_link_found"
    assert result.should_skip is False
    assert result.linked_groups == []
    assert result.unchecked == []


def test_not_enough_data():
    result = check_wallets(W, sources=lambda: (Funders("unknown"), Prices()))
    assert result.verdict == "unresolved"
    assert result.should_skip is False
    assert result.unchecked == ["A" * 40, "B" * 40]


def test_empty_wallets_surface_service_error():
    with pytest.raises(service.BadRequest, match="^wallets must be a non-empty list$"):
        check_wallets([], sources=sources)


def test_sync_functions_inside_running_loop():
    async def inside():
        with pytest.raises(RuntimeError, match="use await acheck_wallets"):
            check_wallets(W, sources=sources)
        with pytest.raises(RuntimeError, match="use await aaudit_signals"):
            audit_signals([], sources=sources)

    asyncio.run(inside())


def test_async_variants_and_untouched_raw():
    async def inside():
        expected = await service.check_wallets({"wallets": W}, sources)
        result = await acheck_wallets(W, sources=sources)
        assert result.raw == expected
        report = await aaudit_signals(
            (MappingProxyType({"token": "T" * 40, "timestamp": 1, "wallets": tuple(W)}),),
            sources=sources,
        )
        assert report["groups"] == {"linked": 1, "no_link_found": 0, "unresolved": 0}

    asyncio.run(inside())


def test_audit_converts_sequences_and_mappings():
    report = audit_signals(
        (MappingProxyType({"token": "T" * 40, "timestamp": 1000, "wallets": tuple(W)}),),
        trades=(MappingProxyType({"wallet": W[0], "token": "X" * 40, "timestamp": 1}),),
        delay_seconds=120,
        sources=sources,
    )
    assert report["settings"] == {
        "delay": 120,
        "horizons": (3600, 86400),
        "cost_pct": 0.02,
        "hops": 2,
        "min_coverage": 0.5,
    }
    assert report["groups"] == {"linked": 1, "no_link_found": 0, "unresolved": 0}


@pytest.mark.parametrize(
    ("rpc_url", "key", "env_url", "kind", "expected_url"),
    [
        (None, None, None, "rpc", "https://api.mainnet-beta.solana.com"),
        (None, None, "https://environment.invalid", "rpc", "https://environment.invalid"),
        (
            "https://explicit.invalid",
            None,
            "https://environment.invalid",
            "rpc",
            "https://explicit.invalid",
        ),
        (
            "https://explicit.invalid",
            "fake-demo-key",
            None,
            "helius",
            "https://mainnet.helius-rpc.com/?api-key=fake-demo-key",
        ),
    ],
)
def test_default_source_selection(monkeypatch, rpc_url, key, env_url, kind, expected_url):
    from clusterdetect import sdk

    selected = []

    def rpc(url):
        selected.append(("rpc", url))
        return Funders()

    def helius(url):
        selected.append(("helius", url))
        return Funders()

    monkeypatch.delenv("SOLANA_RPC_URL", raising=False)
    if env_url:
        monkeypatch.setenv("SOLANA_RPC_URL", env_url)
    monkeypatch.setattr(sdk, "RpcFundingSource", rpc)
    monkeypatch.setattr(sdk, "HeliusFundingSource", helius)
    monkeypatch.setattr(sdk, "GeckoPrices", Prices)
    assert check_wallets(W, rpc_url=rpc_url, helius_api_key=key).verdict == "linked"
    assert selected == [(kind, expected_url)]
