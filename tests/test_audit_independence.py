import httpx
import pytest

from clusterdetect.audit.funding import (
    SYSTEM_PROGRAM,
    Funding,
    RpcFundingSource,
    find_sol_sender,
    trace,
)
from clusterdetect.audit.independence import co_trading_links, estimate


def funded(wallet, funder, sig=None):
    return Funding(wallet, "funded", funder, sig or f"sig-{wallet}", 1, 10**9)


def by_wallet(*items):
    return {f.wallet: f for f in items}


def sol_tx(source, destination, lamports, *, inner=False, err=None):
    ix = {
        "programId": SYSTEM_PROGRAM,
        "parsed": {
            "type": "transfer",
            "info": {"source": source, "destination": destination, "lamports": lamports},
        },
    }
    return {
        "meta": {"err": err, "innerInstructions": [{"instructions": [ix]}] if inner else []},
        "transaction": {"message": {"instructions": [] if inner else [ix]}},
    }


def test_shared_private_funder_joins_wallets_and_keeps_the_proof():
    data = by_wallet(
        funded("a", "F"), funded("b", "F"), funded("c", "G"), funded("F", "X"), funded("G", "Y")
    )
    result = estimate(["a", "b", "c"], data)
    assert (result.wallets, result.at_most, result.shrinks) == (3, 2, True)
    assert result.groups[0] == ["a", "b"]
    assert result.links[0].via == "F"
    assert result.links[0].signatures == ("sig-a", "sig-b")
    assert result.coverage == 1


@pytest.mark.parametrize("status", ["busy", "unknown"])
def test_exchange_or_unchecked_funder_never_joins_wallets(status):
    data = by_wallet(funded("a", "EX"), funded("b", "EX"), Funding("EX", status))
    result = estimate(["a", "b"], data)
    assert result.at_most == 2 and not result.links
    assert result.unresolved == ["a", "b"]


def test_second_hop_and_direct_funding():
    data = by_wallet(
        funded("a", "m1"),
        funded("b", "m2"),
        funded("m1", "R"),
        funded("m2", "R"),
        funded("R", "Z"),
        funded("c", "a"),
    )
    assert estimate(["a", "b"], data, hops=1).at_most == 2
    assert estimate(["a", "b"], data, hops=2).at_most == 1
    result = estimate(["a", "c"], data)
    assert [link.kind for link in result.links] == ["direct_funding"]


def test_funding_loops_terminate():
    data = by_wallet(funded("a", "b"), funded("b", "a"), funded("c", "d"), funded("d", "c"))
    assert estimate(["a", "c"], data, hops=5).at_most == 2


def test_co_trading_ignores_the_signal_itself_and_later_trades():
    def buy(wallet, token, ts):
        return {"wallet": wallet, "token_mint": token, "timestamp": ts, "side": "buy"}

    history = [
        buy(w, t, 100 * i + d)
        for i, t in enumerate("xyz")
        for w, d in (("a", 0), ("b", 1), ("c", 60))
    ]
    history += [buy("a", "SIG", 1000), buy("b", "SIG", 1001)]
    links = co_trading_links(["a", "b", "c"], history, exclude_token="SIG", before_ts=1000)
    assert [(link.a, link.b) for link in links] == [("a", "b")]
    assert co_trading_links(["a", "b"], history, exclude_token="SIG", before_ts=150) == []
    assert estimate(["a", "b", "c"], {}, extra_links=links).at_most == 2


def test_find_sol_sender():
    assert find_sol_sender(sol_tx("F", "w", 5 * 10**7), "w") == ("F", 5 * 10**7)
    assert find_sol_sender(sol_tx("F", "w", 5 * 10**7, inner=True), "w") == ("F", 5 * 10**7)
    assert find_sol_sender(sol_tx("F", "w", 5), "w") is None  # dust
    assert find_sol_sender(sol_tx("F", "other", 10**9), "w") is None
    assert find_sol_sender(sol_tx("F", "w", 10**9, err={"x": 1}), "w") is None


def rpc(handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return RpcFundingSource("http://rpc", page_size=2, min_interval=0, client=client)


async def test_rpc_source_walks_to_the_first_transaction_and_caches():
    import json

    def handler(request):
        body = json.loads(request.content)
        if body["method"] == "getSignaturesForAddress":
            before = body["params"][1].get("before")
            page = (
                [{"signature": "s1"}]
                if before == "s2"
                else [{"signature": "s3"}, {"signature": "s2"}]
            )
            return httpx.Response(200, json={"result": page})
        assert body["params"][0] == "s1"
        return httpx.Response(200, json={"result": sol_tx("F", "w", 10**9)})

    source = rpc(handler)
    first = await source.funding("w")
    assert (first.status, first.funder, first.signature) == ("funded", "F", "s1")
    calls = source.calls
    assert await source.funding("w") == first and source.calls == calls


async def test_rpc_source_reports_busy_and_unknown():
    full = [{"signature": "s2"}, {"signature": "s1"}]
    assert (
        await rpc(lambda _: httpx.Response(200, json={"result": full})).funding("w")
    ).status == "busy"
    assert (
        await rpc(lambda _: httpx.Response(200, json={"result": []})).funding("w")
    ).status == "unknown"
    assert (await rpc(lambda _: httpx.Response(403)).funding("w")).status == "unknown"


async def test_trace_checks_one_level_above_the_last_hop():
    class Chain:
        async def funding(self, wallet):
            return funded(wallet, f"{wallet}^")

    assert set(await trace(Chain(), ["a"], hops=1)) == {"a", "a^"}


async def test_funding_lookup_accepts_version_1_transactions():
    # Since version 1 went live, an RPC refuses the whole request if the client only allows 0.
    import json

    import httpx

    from clusterdetect.audit.funding import RpcFundingSource

    asked = []

    def answer(request):
        body = json.loads(request.content)
        if body["method"] == "getSignaturesForAddress":
            return httpx.Response(200, json={"result": [{"signature": "s", "err": None}]})
        asked.append(body["params"][1]["maxSupportedTransactionVersion"])
        return httpx.Response(200, json={"result": None})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    source = RpcFundingSource("https://rpc.example", min_interval=0, client=client)
    assert (await source.funding("w")).status == "unknown"
    await source.close()
    assert asked == [1]


async def test_helius_source_links_active_wallets_but_never_through_an_exchange():
    import json

    import httpx

    from clusterdetect.audit.funding import HeliusFundingSource, trace

    funders = {"a": "P", "b": "P", "c": "EX", "d": "EX", "P": "EX", "EX": "Z"}
    active = {"a", "b", "c", "d", "EX"}  # P is a quiet private wallet
    traced = []

    def answer(request):
        body = json.loads(request.content)
        wallet, options = body["params"]
        if body["method"] == "getSignaturesForAddress":
            page = [{"signature": "s"}] * (2 if wallet in active else 1)
            return httpx.Response(200, json={"result": page})
        assert options["sortOrder"] == "asc"
        traced.append(wallet)
        tx = sol_tx(funders[wallet], wallet, 10**9)
        tx["transaction"]["signatures"] = ["sig-" + wallet]
        return httpx.Response(200, json={"result": {"data": [tx]}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    source = HeliusFundingSource("https://rpc.example", page_size=2, min_interval=0, client=client)
    found = await trace(source, ["a", "b", "c", "d"], hops=2)
    await source.close()

    assert (found["a"].status, found["a"].funder) == ("busy", "P")
    assert (found["P"].status, found["EX"].status) == ("funded", "busy")
    links = estimate(["a", "b", "c", "d"], found).links
    assert [(x.a, x.b, x.via) for x in links] == [("a", "b", "P")]
    assert "Z" not in traced
