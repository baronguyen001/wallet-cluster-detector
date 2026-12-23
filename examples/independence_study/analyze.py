"""Step 2: rebuild clusters from the saved buys and count actors by funding source."""

import asyncio
import json
import sys
import time
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from clusterdetect.audit.funding import Funding, RpcFundingSource, trace
from clusterdetect.audit.independence import co_trading_links, estimate
from clusterdetect.domain.cluster import ClusterDetector

BUYS, OUT = Path(sys.argv[1]), Path(sys.argv[2])
MAX_CLUSTERS = int(sys.argv[3]) if len(sys.argv) > 3 else 100
MAX_WALLETS = 8  # per cluster, the earliest buyers


def pick_clusters(buys):
    """A stand-in watchlist: wallets seen buying at least two of the sampled tokens."""

    tokens = defaultdict(set)
    for b in buys:
        tokens[b["wallet"]].add(b["token_mint"])
    watch = {w: 1 for w, t in tokens.items() if len(t) >= 2}
    rows = [b for b in buys if b["wallet"] in watch and b["usd_value"] >= 10]
    clusters = ClusterDetector(min_wallets=3, window_minutes=15, min_total_score=3).detect(
        rows, watch
    )
    first = {}
    for b in rows:
        key = (b["token_mint"], b["wallet"])
        first[key] = min(first.get(key, b["timestamp"]), b["timestamp"])
    picked = []
    for c in clusters:
        early = sorted(c.wallets, key=lambda w: first[(c.token_mint, w)])[:MAX_WALLETS]
        picked.append(
            {
                "token": c.token_mint,
                "ts": max(first[(c.token_mint, w)] for w in early),
                "wallets": early,
            }
        )
    return len(watch), picked


async def main():
    buys = json.loads(BUYS.read_text())
    watch, clusters = pick_clusters(buys)
    # One cluster per token keeps a single busy token from dominating the sample.
    by_token = {}
    for c in clusters:
        by_token.setdefault(c["token"], c)
    clusters = list(by_token.values())[:MAX_CLUSTERS]
    wallets = {w for c in clusters for w in c["wallets"]}
    print(
        f"{len(buys)} buys, watchlist {watch}, {len(clusters)} clusters, {len(wallets)} wallets",
        flush=True,
    )

    cache_file = OUT.with_suffix(".funding.json")
    source = RpcFundingSource(max_pages=1)
    if cache_file.exists():
        source._cache = {k: Funding(**v) for k, v in json.loads(cache_file.read_text()).items()}
    started = time.time()
    done = []
    for i, c in enumerate(clusters, 1):
        funding = await trace(source, c["wallets"], hops=2)
        links = co_trading_links(c["wallets"], buys, exclude_token=c["token"])
        by_funding = estimate(c["wallets"], funding)
        both = estimate(c["wallets"], funding, extra_links=links)
        done.append({**c, "funding_only": by_funding.to_dict(), "all_evidence": both.to_dict()})
        if i % 5 == 0 or i == len(clusters):
            cache_file.write_text(json.dumps({k: asdict(v) for k, v in source._cache.items()}))
            OUT.write_text(json.dumps(done))
            shrunk = sum(d["funding_only"]["shrinks"] for d in done)
            print(
                f"{i}/{len(clusters)} shrunk={shrunk} calls={source.calls} t={time.time() - started:.0f}s",
                flush=True,
            )
    await source.close()

    for name in ("funding_only", "all_evidence"):
        rows = [d[name] for d in done]
        shrunk = sum(r["shrinks"] for r in rows)
        coverage = sum(r["coverage"] for r in rows) / len(rows)
        below = sum(r["wallets"] >= 3 > r["at_most"] for r in rows)
        print(
            f"{name}: {shrunk}/{len(rows)} clusters shrink, {below} fall below 3 actors, mean coverage {coverage:.0%}"
        )


asyncio.run(main())
