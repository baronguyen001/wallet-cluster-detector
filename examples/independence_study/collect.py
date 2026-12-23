"""Step 1: save recent buys from trending and new Solana pools (GeckoTerminal, no key)."""

import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

BASE = "https://api.geckoterminal.com/api/v2/networks/solana"
OUT = Path(sys.argv[1])
PAGES = int(sys.argv[2]) if len(sys.argv) > 2 else 5


def get(client: httpx.Client, path: str, **params):
    for attempt in range(6):
        r = client.get(BASE + path, params=params)
        if r.status_code == 200:
            time.sleep(2.2)
            return r.json()["data"]
        time.sleep(15 if r.status_code == 429 else 2 + attempt)
    return []


with httpx.Client(timeout=20) as client:
    pools = {}
    for kind in ("trending_pools", "new_pools", "pools"):
        for page in range(1, PAGES + 1):
            for p in get(client, f"/{kind}", page=page):
                base = p["relationships"]["base_token"]["data"]["id"].removeprefix("solana_")
                pools.setdefault(base, (p["attributes"]["address"], p["attributes"]["name"], kind))
    print(len(pools), "tokens", flush=True)
    buys = []
    for i, (token, (pool, name, kind)) in enumerate(pools.items(), 1):
        for t in get(client, f"/pools/{pool}/trades"):
            a = t["attributes"]
            if a["kind"] != "buy" or a["to_token_address"] != token:
                continue
            ts = int(
                datetime.fromisoformat(a["block_timestamp"].replace("Z", "+00:00")).timestamp()
            )
            buys.append(
                {
                    "signature": a["tx_hash"],
                    "wallet": a["tx_from_address"],
                    "timestamp": ts,
                    "side": "buy",
                    "token_mint": token,
                    "usd_value": float(a["volume_in_usd"] or 0),
                    "pool": pool,
                    "name": name,
                    "pool_list": kind,
                }
            )
        if i % 20 == 0:
            print(i, len(buys), flush=True)
            OUT.write_text(json.dumps(buys))
    OUT.write_text(json.dumps(buys))
    print("done", len(buys), "buys", flush=True)
