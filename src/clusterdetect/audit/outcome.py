"""What would someone have earned by buying after a signal, once delay and costs are paid?"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from statistics import mean, median
from typing import Any

Candle = Sequence[float]  # [unix_ts, open, high, low, close, volume]


@dataclass(frozen=True)
class Outcome:
    status: str  # ok | dead | no_entry | pending
    net: float | None = None  # -1.0 is a total loss, 0.5 is +50%
    entry_price: float | None = None
    exit_price: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _drop_spikes(rows: list[Candle], factor: float = 10.0) -> list[Candle]:
    """Remove single candles far above both neighbours. Nobody could have sold at that price.

    The last candle has no later neighbour, so it is compared with the one before it only. A real
    jump in the very last minute is dropped too, which can only understate a return.
    """

    return [
        c
        for i, c in enumerate(rows)
        if not (
            i > 0
            and c[4] > factor * rows[i - 1][4]
            and (i == len(rows) - 1 or c[4] > factor * rows[i + 1][4])
        )
    ]


def follow(
    candles: Sequence[Candle],
    signal_ts: int,
    *,
    delay: int,
    horizon: int,
    cost_pct: float,
    now: int,
    max_entry_wait: int = 600,
    dead_after: int = 6 * 3600,
) -> Outcome:
    """Buy at the first price at least ``delay`` seconds after the signal, sell at ``horizon``.

    A token with no trade in the ``dead_after`` seconds before the exit is booked as a total
    loss, because its last quoted price is not a price anyone could sell at.
    """

    start = signal_ts + delay
    end = start + horizon
    if now < end:
        return Outcome("pending")
    rows = _drop_spikes(sorted((c for c in candles if c[1] > 0 and c[4] > 0), key=lambda c: c[0]))
    entry = next((c for c in rows if c[0] >= start), None)
    if entry is None or entry[0] - start > max_entry_wait or entry[0] > end:
        return Outcome("no_entry")
    price_in = float(entry[1])
    last = [c for c in rows if entry[0] <= c[0] <= end][-1]
    if end - last[0] > dead_after:
        return Outcome("dead", -1.0, price_in, 0.0)
    price_out = float(last[4])
    net = price_out / price_in * (1 - cost_pct) ** 2 - 1
    return Outcome("ok", net, price_in, price_out)


@dataclass(frozen=True)
class Stats:
    n: int
    win_rate: float | None = None
    mean: float | None = None
    median: float | None = None
    median_low: float | None = None  # 95% bootstrap interval of the median
    median_high: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _interval(samples: list[float]) -> tuple[float, float]:
    samples.sort()
    return samples[int(0.025 * len(samples))], samples[int(0.975 * len(samples)) - 1]


def summarize(returns: Sequence[float], *, rounds: int = 2000, seed: int = 7) -> Stats:
    values = list(returns)
    if not values:
        return Stats(0)
    rng = random.Random(seed)
    low, high = _interval([median(rng.choices(values, k=len(values))) for _ in range(rounds)])
    return Stats(
        n=len(values),
        win_rate=sum(v > 0 for v in values) / len(values),
        mean=mean(values),
        median=median(values),
        median_low=low,
        median_high=high,
    )


def compare(
    a: Sequence[float], b: Sequence[float], *, rounds: int = 2000, seed: int = 7, min_n: int = 30
) -> dict[str, Any]:
    """Difference in medians (a - b) and whether the data can support a claim about it."""

    if min(len(a), len(b)) < min_n:
        return {"verdict": "not_enough_data", "n_a": len(a), "n_b": len(b), "needed": min_n}
    rng = random.Random(seed)
    low, high = _interval(
        [
            median(rng.choices(list(a), k=len(a))) - median(rng.choices(list(b), k=len(b)))
            for _ in range(rounds)
        ]
    )
    verdict = "no_clear_difference" if low <= 0 <= high else ("a_better" if low > 0 else "b_better")
    return {
        "verdict": verdict,
        "difference": median(a) - median(b),
        "low": low,
        "high": high,
        "n_a": len(a),
        "n_b": len(b),
    }
