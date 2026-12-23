"""Step 4: what a follower of these clusters would have earned. No funding lookups."""

import asyncio
import json
import sys
from pathlib import Path

from clusterdetect.audit.funding import Funding
from clusterdetect.audit.render import to_html
from clusterdetect.audit.run import GeckoPrices, Settings, Signal, run_audit


class NoFunding:
    async def funding(self, wallet):
        return Funding(wallet, "unknown")


async def main():
    buys = json.loads(Path(sys.argv[1]).read_text())
    study = json.loads(Path(sys.argv[2]).read_text())
    out = Path(sys.argv[3])
    prices = GeckoPrices(min_interval=6)
    prices._pools = {b["token_mint"]: b["pool"] for b in buys}
    signals = []
    for c in study:
        first = min(
            b["timestamp"]
            for b in buys
            if b["token_mint"] == c["token"] and b["wallet"] in c["wallets"]
        )
        signals.append(Signal(c["token"], c["ts"], tuple(c["wallets"]), first))
    settings = Settings(horizons=(900, 3600))
    report = await run_audit(signals, NoFunding(), prices, settings=settings, history=buys)
    await prices.close()
    out.write_text(json.dumps(report))
    out.with_suffix(".html").write_text(to_html(report), encoding="utf-8")
    print(report["groups"], sum("price_error" in r for r in report["rows"]), "price errors")
    print(json.dumps(report["returns"], indent=1))


asyncio.run(main())
