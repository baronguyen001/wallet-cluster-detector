"""Audit a list of past signals: independent actors behind each one, and follower returns."""

from __future__ import annotations

import asyncio
import csv
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from clusterdetect.audit.funding import FundingSource, trace
from clusterdetect.audit.independence import co_trading_links, comparable_wallets, estimate
from clusterdetect.audit.outcome import Candle, compare, follow, summarize
from clusterdetect.config import GECKO_BASE


@dataclass(frozen=True)
class Signal:
    token: str
    timestamp: int  # when the alert fired, i.e. when the last wallet bought
    wallets: tuple[str, ...]
    first_buy_ts: int | None = None


@dataclass(frozen=True)
class Settings:
    delay: int = 60
    horizons: tuple[int, ...] = (3600, 86400)
    cost_pct: float = 0.02
    hops: int = 2
    min_coverage: float = 0.5


class PriceSource(Protocol):
    async def candles(self, token: str, start: int, end: int) -> list[Candle]: ...


def parse_ts(value: str) -> int:
    text = value.strip()
    try:
        number = float(text)
        return int(number / 1000 if number > 1e11 else number)
    except ValueError:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError(f"timestamp needs a timezone: {value!r}") from None
        return int(parsed.timestamp())


def signals_from_rows(rows: Iterable[Mapping[str, Any]]) -> list[Signal]:
    signals = []
    for number, row in enumerate(rows, 1):
        try:
            raw = row["wallets"]
            parts = (
                raw.replace("|", ";").replace(",", ";").split(";") if isinstance(raw, str) else raw
            )
            wallets = tuple(dict.fromkeys(str(w).strip() for w in parts if str(w).strip()))
            token = str(row["token"]).strip()
            first = row.get("first_buy_ts")
            signal = Signal(
                token,
                parse_ts(str(row["timestamp"])),
                wallets,
                parse_ts(str(first)) if first else None,
            )
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError(f"signal {number}: {exc!r}") from exc
        if not token or not wallets:
            raise ValueError(f"signal {number}: token and wallets are required")
        signals.append(signal)
    return signals


def load_csv(path: str | Path) -> list[Signal]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return signals_from_rows(csv.DictReader(f))


def trades_from_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Past buys of the watched wallets: wallet, token, timestamp and an optional side."""

    trades = []
    for number, row in enumerate(rows, 1):
        try:
            wallet, token = str(row["wallet"] or "").strip(), str(row["token"] or "").strip()
            stamp = parse_ts(str(row["timestamp"]))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError(f"trade {number}: {exc!r}") from exc
        if not wallet or not token:
            raise ValueError(f"trade {number}: wallet and token are required")
        side = str(row.get("side") or "buy").strip().lower()
        trades.append({"wallet": wallet, "token_mint": token, "timestamp": stamp, "side": side})
    return trades


def load_trades(path: str | Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return trades_from_rows(csv.DictReader(f))


class GeckoPrices:
    """Historical candles from the free GeckoTerminal API, using the token's deepest pool today."""

    def __init__(self, *, min_interval: float = 6.0, client: httpx.AsyncClient | None = None):
        self.client = client or httpx.AsyncClient(timeout=20)
        self.min_interval = min_interval
        self._pools: dict[str, str | None] = {}
        self._next = 0.0

    async def close(self) -> None:
        await self.client.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        for attempt in range(5):
            await asyncio.sleep(max(0.0, self._next - time.monotonic()))
            self._next = time.monotonic() + self.min_interval
            r = await self.client.get(f"{GECKO_BASE}/networks/solana{path}", params=params)
            if r.status_code == 200:
                return r.json().get("data")
            if r.status_code == 404:
                return None
            await asyncio.sleep(self.min_interval * (attempt + 1))
        raise RuntimeError(f"GeckoTerminal kept failing for {path}")

    async def candles(self, token: str, start: int, end: int) -> list[Candle]:
        if token not in self._pools:
            pools = await self._get(f"/tokens/{token}/pools") or []
            self._pools[token] = pools[0]["attributes"]["address"] if pools else None
        pool = self._pools[token]
        if not pool:
            return []
        minutes = 1 if end - start <= 12 * 3600 else 5
        data = await self._get(
            f"/pools/{pool}/ohlcv/minute",
            {
                "aggregate": minutes,
                "limit": 1000,
                "before_timestamp": end + 60 * minutes,
                "currency": "usd",
                "token": token,
            },
        )
        rows = ((data or {}).get("attributes") or {}).get("ohlcv_list") or []
        return [r for r in rows if r[0] >= start - 60 * minutes]


def label(horizon: int) -> str:
    return f"{horizon // 3600}h" if horizon % 3600 == 0 else f"{horizon // 60}m"


async def run_audit(
    signals: Sequence[Signal],
    funding: FundingSource,
    prices: PriceSource | None,
    *,
    settings: Settings | None = None,
    history: Sequence[Mapping[str, Any]] = (),
    now: int | None = None,
) -> dict[str, Any]:
    settings = settings or Settings()
    now = int(time.time()) if now is None else now
    rows: list[dict[str, Any]] = []
    for signal in signals:
        funders = await trace(funding, signal.wallets, hops=settings.hops)
        first = signal.first_buy_ts or signal.timestamp
        past: dict[str, Any] = {"exclude_token": signal.token, "before_ts": first}
        independence = estimate(
            signal.wallets,
            funders,
            hops=settings.hops,
            extra_links=co_trading_links(signal.wallets, history, **past),
            comparable=comparable_wallets(signal.wallets, history, **past),
        )
        if independence.shrinks:
            group = "linked"
        elif independence.coverage >= settings.min_coverage:
            group = "no_link_found"
        else:
            group = "unresolved"
        row: dict[str, Any] = {
            "token": signal.token,
            "timestamp": signal.timestamp,
            "group": group,
            "independence": independence.to_dict(),
            "follower": {},
            "leader": {},
        }
        if prices is not None:
            end = signal.timestamp + settings.delay + max(settings.horizons)
            try:
                candles = await prices.candles(signal.token, first, min(end, now))
            except (RuntimeError, httpx.HTTPError) as exc:
                row["price_error"] = str(exc)
                candles = None
            if candles is not None:
                for h in settings.horizons:
                    common: dict[str, Any] = {
                        "horizon": h,
                        "cost_pct": settings.cost_pct,
                        "now": now,
                    }
                    row["follower"][label(h)] = follow(
                        candles, signal.timestamp, delay=settings.delay, **common
                    ).to_dict()
                    row["leader"][label(h)] = follow(candles, first, delay=0, **common).to_dict()
        rows.append(row)
    return {"settings": asdict(settings), "generated_at": now, **aggregate(rows, settings)}


def aggregate(rows: list[dict[str, Any]], settings: Settings) -> dict[str, Any]:
    def returns(who: str, h: str, group: str | None = None) -> list[float]:
        return [
            r[who][h]["net"]
            for r in rows
            if r[who].get(h, {}).get("net") is not None and group in (None, r["group"])
        ]

    returns_by_horizon: dict[str, Any] = {}
    for h in map(label, settings.horizons):
        statuses = [r["follower"][h]["status"] for r in rows if h in r["follower"]]
        returns_by_horizon[h] = {
            "follower": summarize(returns("follower", h)).to_dict(),
            "leader": summarize(returns("leader", h)).to_dict(),
            "linked": summarize(returns("follower", h, "linked")).to_dict(),
            "no_link_found": summarize(returns("follower", h, "no_link_found")).to_dict(),
            "no_link_vs_linked": compare(
                returns("follower", h, "no_link_found"), returns("follower", h, "linked")
            ),
            "statuses": {s: statuses.count(s) for s in sorted(set(statuses))},
        }
    groups = [r["group"] for r in rows]
    return {
        "signals": len(rows),
        "wallets": sum(r["independence"]["wallets"] for r in rows),
        "actors_at_most": sum(r["independence"]["at_most"] for r in rows),
        "groups": {g: groups.count(g) for g in ("linked", "no_link_found", "unresolved")},
        "returns": returns_by_horizon,
        "rows": rows,
    }
