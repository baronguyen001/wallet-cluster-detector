"""Command-line entry points for the audit."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from clusterdetect.audit.funding import PUBLIC_RPC, HeliusFundingSource, RpcFundingSource
from clusterdetect.audit.render import to_html, to_markdown
from clusterdetect.audit.run import GeckoPrices, Settings, Signal, load_csv, load_trades, run_audit
from clusterdetect.audit.service import make_http_server, serve_mcp
from clusterdetect.config import Config

RENDERERS = {".html": to_html, ".md": to_markdown, ".json": lambda r: json.dumps(r, indent=2)}


def funding_source(cfg: Config) -> RpcFundingSource:
    if cfg.helius_api_keys:
        url = f"https://mainnet.helius-rpc.com/?api-key={cfg.helius_api_keys[0]}"
        return HeliusFundingSource(url)
    return RpcFundingSource(os.getenv("SOLANA_RPC_URL") or PUBLIC_RPC)


def parse_horizon(text: str) -> int:
    units = {"m": 60, "h": 3600, "d": 86400}
    try:
        seconds = int(text[:-1]) * units[text[-1]]
    except (KeyError, ValueError, IndexError):
        raise argparse.ArgumentTypeError(f"use 30m, 1h or 7d, not {text!r}") from None
    if not 60 <= seconds <= 3 * 86400:
        raise argparse.ArgumentTypeError("horizon must be between 1m and 3d")
    return seconds


def add_parsers(sub: Any) -> None:
    p = sub.add_parser(
        "audit", help="count the actors behind past signals and what followers earned"
    )
    p.add_argument("--csv", help="columns: token,timestamp,wallets (wallets separated by ;)")
    p.add_argument("--trades", help="past buys of those wallets: wallet,token,timestamp")
    p.add_argument("--limit", type=int, default=50, help="newest signals to audit")
    p.add_argument("--delay", type=int, default=60, help="seconds between alert and follower buy")
    p.add_argument(
        "--horizon", type=parse_horizon, action="append", help="1h, 24h ... (repeatable)"
    )
    p.add_argument("--cost", type=float, default=2.0, help="fee plus slippage per side, in percent")
    p.add_argument("--no-prices", action="store_true", help="only count actors")
    p.add_argument("--out", help="write .html, .md or .json instead of printing Markdown")
    p = sub.add_parser("serve", help="local HTTP API for the audit")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8788)
    sub.add_parser("mcp", help="MCP server over stdio, for AI agents")


def stored_signals(limit: int) -> tuple[list[Signal], list[dict[str, Any]]]:
    from clusterdetect.db import conn, init_db

    init_db()
    with conn() as c:
        rows = c.execute(
            "SELECT * FROM clusters WHERE chain='solana' ORDER BY last_buy_ts DESC LIMIT ?",
            (limit,),
        ).fetchall()
        history = [
            dict(r)
            for r in c.execute(
                "SELECT wallet, token_mint, timestamp, side FROM swaps WHERE side='buy' AND chain='solana'"
            ).fetchall()
        ]
    signals = [
        Signal(
            r["token_mint"],
            r["last_buy_ts"],
            tuple(json.loads(r["wallets_json"] or "[]")),
            r["first_buy_ts"],
        )
        for r in rows
    ]
    return signals, history


async def cmd_audit(args: argparse.Namespace, cfg: Config) -> int:
    out = Path(args.out) if args.out else None
    if out and out.suffix not in RENDERERS:
        print("--out must end in .html, .md or .json")
        return 2
    if not 0 <= args.cost < 100 or args.delay < 0:
        print("--cost must be 0 to 100 and --delay cannot be negative")
        return 2
    history: list[dict[str, Any]] = []
    if args.trades:
        try:
            trades = load_trades(args.trades)
        except (OSError, ValueError) as exc:
            print(f"cannot read {args.trades}: {exc}")
            return 2
    else:
        trades = []
    if args.csv:
        try:
            signals = sorted(load_csv(args.csv), key=lambda s: s.timestamp, reverse=True)
        except (OSError, ValueError) as exc:
            print(f"cannot read {args.csv}: {exc}")
            return 2
        signals = signals[: args.limit]
    else:
        signals, history = stored_signals(args.limit)
    history = history + trades
    if not signals:
        print("No signals to audit. Run a scan first, or pass --csv.")
        return 1
    settings = Settings(
        delay=args.delay,
        horizons=tuple(sorted(set(args.horizon or Settings().horizons))),
        cost_pct=args.cost / 100,
    )
    funding, prices = funding_source(cfg), None if args.no_prices else GeckoPrices()
    try:
        report = await run_audit(signals, funding, prices, settings=settings, history=history)
    finally:
        await funding.close()
        if prices:
            await prices.close()
    if out:
        out.write_text(RENDERERS[out.suffix](report), encoding="utf-8")
        print(f"wrote {out}")
    else:
        print(to_markdown(report))
    return 0


def run_service(args: argparse.Namespace, cfg: Config, version: str) -> int:
    def sources():
        return funding_source(cfg), GeckoPrices()

    if args.cmd == "mcp":
        serve_mcp(sources, version)
        return 0
    server = make_http_server(args.host, args.port, sources)
    print(f"listening on http://{args.host}:{server.server_address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
