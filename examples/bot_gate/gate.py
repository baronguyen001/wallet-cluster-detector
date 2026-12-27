"""Read-only pre-trade gate: 0 allowed, 2 linked, 3 could not check."""

import argparse
import json
from collections.abc import Sequence

from clusterdetect import check_wallets
from clusterdetect.audit.funding import Funding
from clusterdetect.audit.service import Sources


class DemoFunding:
    async def funding(self, wallet: str) -> Funding:
        if wallet == "A" * 40:
            return Funding(wallet, "funded", "B" * 40, "demo-transfer", 1, 1000000)
        return Funding(wallet, "unknown")


class DemoPrices:
    async def candles(self, token: str, start: int, end: int) -> list:
        raise AssertionError("A wallet check must not request prices")


def demo_sources():
    return DemoFunding(), DemoPrices()


def gate(wallets: Sequence[str], *, sources: Sources | None = None) -> int:
    """Call with wallets from your alert; apply your own policy after exit code 0."""
    try:
        result = check_wallets(wallets, sources=sources)
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__}))
        return 3
    print(json.dumps({"verdict": result.verdict, "evidence": result.evidence, "raw": result.raw}))
    if result.should_skip:
        return 2
    return 3 if result.unchecked else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wallets", nargs="*")
    parser.add_argument("--demo", action="store_true", help="use bundled fakes, no network")
    args = parser.parse_args()
    raise SystemExit(
        gate(
            ["A" * 40, "B" * 40] if args.demo else args.wallets,
            sources=demo_sources if args.demo else None,
        )
    )
