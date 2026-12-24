import pytest

from clusterdetect.audit.outcome import compare, follow, summarize


def candle(ts, price):
    return [ts, price, price, price, price, 1]


ARGS = {"delay": 60, "horizon": 3600, "cost_pct": 0.0, "now": 10**6}


def test_follower_pays_the_price_after_the_delay_not_the_signal_price():
    candles = [candle(0, 1.0), candle(60, 2.0), candle(3600, 3.0)]
    assert follow(candles, 0, **ARGS).net == pytest.approx(0.5)
    assert follow(candles, 0, **{**ARGS, "delay": 0}).net == pytest.approx(2.0)


def test_costs_apply_to_both_sides():
    candles = [candle(60, 1.0), candle(3600, 1.0)]
    assert follow(candles, 0, **{**ARGS, "cost_pct": 0.02}).net == pytest.approx(0.98**2 - 1)


def test_candle_order_does_not_matter_and_later_prices_are_ignored():
    candles = [candle(9000, 99.0), candle(3600, 1.5), candle(60, 1.0)]
    assert follow(candles, 0, **ARGS).net == pytest.approx(0.5)


def test_token_that_stopped_trading_is_a_total_loss():
    out = follow([candle(60, 1.0), candle(120, 5.0)], 0, **{**ARGS, "horizon": 86400})
    assert (out.status, out.net) == ("dead", -1.0)


def test_unfinished_and_unfillable_signals_are_not_scored():
    assert follow([candle(60, 1.0)], 0, **{**ARGS, "now": 1000}).status == "pending"
    assert follow([], 0, **ARGS).status == "no_entry"
    assert follow([candle(3000, 1.0)], 0, **ARGS).status == "no_entry"


def test_summary_and_comparison():
    assert summarize([]).n == 0
    stats = summarize([-0.5, -0.2, 0.1, 0.4])
    assert (stats.n, stats.win_rate) == (4, 0.5)
    assert stats.median_low <= stats.median <= stats.median_high
    assert compare([0.1] * 5, [0.2] * 50)["verdict"] == "not_enough_data"
    low, high = [x / 100 for x in range(-50, 0)], [x / 100 for x in range(50, 100)]
    assert compare(high, low)["verdict"] == "a_better"
    assert compare(low, high)["verdict"] == "b_better"
    assert compare(low, list(low))["verdict"] == "no_clear_difference"


def test_one_candle_price_glitch_is_ignored_but_a_real_jump_is_kept():
    glitch = [candle(60, 1.0), candle(3500, 1.2), candle(3660, 4000.0), candle(3720, 1.2)]
    assert follow(glitch, 0, **ARGS).net == pytest.approx(0.2)
    jump = [candle(60, 1.0), candle(3500, 1.2), candle(3660, 40.0), candle(3720, 39.0)]
    assert follow(jump, 0, **ARGS).net == pytest.approx(39.0)


def test_spike_in_the_last_candle_is_not_a_price_anyone_sold_at():
    # Seen on 2026-12-24: the pool emptied in the last candle and the token never traded again.
    held = [candle(60, 1.0), candle(120, 1.2), candle(180, 50.0)]
    assert follow(held, 0, **ARGS).net == pytest.approx(0.2)
    assert follow([candle(0, 1.0), [60, 1.0, 50.0, 1.0, 50.0, 1]], 0, **ARGS).status == "no_entry"
    ordinary = [candle(60, 1.0), candle(120, 1.2), candle(180, 6.0)]
    assert follow(ordinary, 0, **ARGS).net == pytest.approx(5.0)
