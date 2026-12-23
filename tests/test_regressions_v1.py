"""Regressions found in the v0.5.0 review. Each one failed on v0.5.0."""

import sqlite3

import pytest

from clusterdetect import db
from clusterdetect.config import USDC_SOL
from clusterdetect.domain.cluster import Cluster, ClusterDetector, save_clusters
from clusterdetect.domain.paper_trade import PaperTrader
from clusterdetect.domain.reasoner import ClusterScorer
from clusterdetect.domain.swap_parser import parse_swap


def cluster(wallets=("a", "b", "c"), score=1, last=60):
    scores = dict.fromkeys(wallets, score)
    return Cluster("T", 0, last, list(wallets), len(wallets), 30.0, scores, sum(scores.values()))


def test_dead_token_is_a_total_loss_not_an_exit_at_peak():
    trader = PaperTrader()
    trade = trader.open(cluster(), 1.0, ts=0)
    trader.update(trade, 2.5, now=3600)
    trader.update(trade, None, now=100 * 3600)
    assert trade.exit_reason == "time_stop_dead"
    assert trade.pnl_pct == pytest.approx(-100)


def test_missing_price_gets_a_grace_period_before_it_counts_as_dead():
    trader = PaperTrader()
    trade = trader.open(cluster(), 1.0, ts=0)
    trader.update(trade, None, now=49 * 3600)
    assert trade.status == "open"


def test_take_profit_levels_are_applied():
    trader = PaperTrader(cost_pct=0)
    trade = trader.open(cluster(), 1.0, ts=0)
    trader.update(trade, 4.0, now=3600)  # sells 50% at 4x
    trader.update(trade, 1.9, now=7200)  # trails out of the other 50%
    assert trade.pnl_pct == pytest.approx((0.5 * 4.0 + 0.5 * 1.9 - 1) * 100)


def test_costs_are_charged_on_both_sides():
    trader = PaperTrader(cost_pct=0.01, time_stop_hours=1)
    trade = trader.open(cluster(), 1.0, ts=0)
    trader.update(trade, 1.0, now=3601)
    assert trade.pnl_pct == pytest.approx((0.99 * 0.99 - 1) * 100)


def test_usdc_buy_has_a_usd_value():
    tx = {
        "type": "SWAP",
        "signature": "s",
        "timestamp": 1,
        "events": {
            "swap": {
                "tokenInputs": [{"userAccount": "W", "mint": USDC_SOL, "tokenAmount": 5000}],
                "tokenOutputs": [{"userAccount": "W", "mint": "TOK", "tokenAmount": 10}],
            }
        },
    }
    assert parse_swap(tx, "W", 150)["usd_value"] == 5000


def test_unknown_usd_value_does_not_pass_the_minimum_size_filter():
    swaps = [
        {
            "signature": w,
            "wallet": w,
            "timestamp": 1,
            "side": "buy",
            "token_mint": "T",
            "usd_value": None,
        }
        for w in "abc"
    ]
    assert ClusterDetector(min_total_score=1, min_usd=1000).detect(swaps, {}) == []
    assert len(ClusterDetector(min_total_score=1).detect(swaps, {})) == 1


def test_unproven_wallets_do_not_earn_strong():
    token = {"mcap": 300_000, "liquidity_usd": 80_000, "volume_h1": 80_000}
    details = [{"address": w, "score": 1} for w in "abc"]
    assert ClusterScorer().evaluate(cluster(), token, None, details).decision != "STRONG"


INSERT = "INSERT INTO swaps(signature, wallet, timestamp, side, token_mint) VALUES('s', ?, 1, 'buy', 'T')"


def test_two_wallets_in_one_transaction_are_both_stored():
    with db.conn() as c:
        c.execute(INSERT, ("a",))
        c.execute(INSERT, ("b",))
        assert c.execute("SELECT COUNT(*) FROM swaps").fetchone()[0] == 2


def test_old_database_is_migrated_without_losing_swaps(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE swaps (signature TEXT PRIMARY KEY, wallet TEXT NOT NULL, timestamp INTEGER NOT NULL,"
        " side TEXT NOT NULL, token_mint TEXT NOT NULL, token_amount REAL, sol_amount REAL,"
        " usd_value REAL, source TEXT, raw JSON)"
    )
    old.execute(INSERT, ("a",))
    old.commit()
    old.close()
    db.init_db(path)
    db.init_db(path)
    with db.conn(path) as c:
        c.execute(INSERT, ("b",))
        rows = c.execute("SELECT wallet, chain FROM swaps ORDER BY wallet").fetchall()
    assert [tuple(r) for r in rows] == [("a", "solana"), ("b", "solana")]


def test_growing_cluster_updates_the_stored_row():
    save_clusters([cluster()])
    save_clusters([cluster(("a", "b", "c", "d"), last=90)])
    with db.conn() as c:
        rows = c.execute("SELECT wallet_count, last_buy_ts FROM clusters").fetchall()
    assert [tuple(r) for r in rows] == [(4, 90)]


async def test_scan_cycle_closes_open_paper_trades():
    from clusterdetect.cli import _settle_paper_trades

    class Prices:
        async def dexscreener_tokens_batch(self, mints, **_):
            return {m: {"price_usd": 0.5} for m in mints}

    with db.conn() as c:
        c.execute(
            "INSERT INTO paper_trades(token_mint, entry_ts, entry_price_usd, position_usd) VALUES('T', 0, 1.0, 50)"
        )
    assert await _settle_paper_trades(Prices(), now=60) == 1
    with db.conn() as c:
        row = c.execute("SELECT status, exit_reason, pnl_usd FROM paper_trades").fetchone()
        assert c.execute("SELECT COUNT(*) FROM price_snapshots").fetchone()[0] == 1
    assert (row["status"], row["exit_reason"]) == ("closed", "hard_stop")
    assert row["pnl_usd"] < -25


async def test_one_failed_price_lookup_does_not_kill_a_recently_priced_trade():
    from clusterdetect.cli import _settle_paper_trades

    class Down:
        async def dexscreener_tokens_batch(self, mints, **_):
            return {}

    now = 80 * 3600
    with db.conn() as c:
        c.execute(
            "INSERT INTO paper_trades(token_mint, entry_ts, entry_price_usd, position_usd) VALUES('T', 0, 1.0, 50)"
        )
        c.execute(
            "INSERT INTO price_snapshots(token_mint, ts, price_usd) VALUES('T', ?, 1.0)",
            (now - 60,),
        )
    assert await _settle_paper_trades(Down(), now=now) == 0
    assert await _settle_paper_trades(Down(), now=now + 25 * 3600) == 1
