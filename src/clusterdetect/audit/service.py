"""Expose the audit to other programs: a small local HTTP API and an MCP server over stdio.

Both are read-only. Neither accepts keys or signs anything.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, TextIO

from clusterdetect.audit.funding import FundingSource, trace
from clusterdetect.audit.independence import estimate
from clusterdetect.audit.run import (
    PriceSource,
    Settings,
    run_audit,
    signals_from_rows,
    trades_from_rows,
)

MAX_WALLETS = 25
MAX_SIGNALS = 50
MAX_TRADES = 5000
MAX_BODY = 2_000_000
ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")


class BadRequest(ValueError):
    pass


def _addresses(values: Any, limit: int) -> list[str]:
    if not isinstance(values, list) or not values:
        raise BadRequest("wallets must be a non-empty list")
    wallets = list(dict.fromkeys(str(v) for v in values))
    if len(wallets) > limit:
        raise BadRequest(f"at most {limit} wallets per request")
    bad = next((w for w in wallets if not ADDRESS.fullmatch(w)), None)
    if bad:
        raise BadRequest(f"not a Solana address: {bad[:60]}")
    return wallets


Sources = Callable[[], tuple[FundingSource, PriceSource]]


async def _close(*sources: Any) -> None:
    for source in sources:
        close = getattr(source, "close", None)
        if close:
            await close()


async def check_wallets(args: dict[str, Any], sources: Sources) -> dict[str, Any]:
    wallets = _addresses(args.get("wallets"), MAX_WALLETS)
    funding, prices = sources()
    try:
        result = estimate(wallets, await trace(funding, wallets, hops=2)).to_dict()
    finally:
        await _close(funding, prices)
    result["note"] = (
        f"At most {result['at_most']} separate actors behind {result['wallets']} wallets. "
        "No link found does not prove independence."
    )
    return result


async def audit_signals(args: dict[str, Any], sources: Sources) -> dict[str, Any]:
    raw = args.get("signals")
    if not isinstance(raw, list) or not raw or len(raw) > MAX_SIGNALS:
        raise BadRequest(f"signals must be a list of 1 to {MAX_SIGNALS} items")
    try:
        signals = signals_from_rows(raw)
        trades = args.get("trades") or []
        if not isinstance(trades, list) or len(trades) > MAX_TRADES:
            raise ValueError(f"trades must be a list of at most {MAX_TRADES} items")
        history = trades_from_rows(trades)
        delay = int(args.get("delay_seconds", 60))
    except (TypeError, ValueError) as exc:
        raise BadRequest(str(exc)) from exc
    if not 0 <= delay <= 86400:
        raise BadRequest("delay_seconds must be between 0 and 86400")
    for s in signals:
        _addresses([s.token], 1)
        _addresses(list(s.wallets), MAX_WALLETS)
    funding, prices = sources()
    try:
        return await run_audit(
            signals, funding, prices, settings=Settings(delay=delay), history=history
        )
    finally:
        await _close(funding, prices)


_WALLETS = {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_WALLETS}
TOOLS: dict[str, tuple[Any, str, dict[str, Any]]] = {
    "check_wallets": (
        check_wallets,
        "Estimate how many separate actors are behind a list of Solana wallets, with the funding "
        "transactions that link them. Read-only.",
        {"type": "object", "properties": {"wallets": _WALLETS}, "required": ["wallets"]},
    ),
    "audit_signals": (
        audit_signals,
        "For past signals (token, timestamp, wallets), report linked wallets and what a follower "
        "would have earned after delay and costs. Read-only. Can take several minutes.",
        {
            "type": "object",
            "properties": {
                "signals": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_SIGNALS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "token": {"type": "string"},
                            "timestamp": {"type": ["integer", "string"]},
                            "wallets": _WALLETS,
                        },
                        "required": ["token", "timestamp", "wallets"],
                    },
                },
                "trades": {
                    "type": "array",
                    "maxItems": MAX_TRADES,
                    "description": "Past buys of these wallets, needed to see whether they buy in step",
                    "items": {
                        "type": "object",
                        "properties": {
                            "wallet": {"type": "string"},
                            "token": {"type": "string"},
                            "timestamp": {"type": ["integer", "string"]},
                        },
                        "required": ["wallet", "token", "timestamp"],
                    },
                },
                "delay_seconds": {"type": "integer", "minimum": 0, "maximum": 86400},
            },
            "required": ["signals"],
        },
    ),
}


def handle_mcp(message: Any, sources: Sources, version: str) -> dict[str, Any] | None:
    """Answer one JSON-RPC message. Notifications return None."""

    if not isinstance(message, dict) or "method" not in message:
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid request"},
        }
    if "id" not in message:
        return None
    method, params = message["method"], message.get("params") or {}
    reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
    if method == "initialize":
        asked = params.get("protocolVersion")
        reply["result"] = {
            "protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "wallet-cluster-detector", "version": version},
        }
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/list":
        reply["result"] = {
            "tools": [
                {"name": n, "description": d, "inputSchema": s} for n, (_, d, s) in TOOLS.items()
            ]
        }
    elif method == "tools/call" and params.get("name") in TOOLS:
        try:
            data = asyncio.run(TOOLS[params["name"]][0](params.get("arguments") or {}, sources))
            text, failed = json.dumps(data), False
        except BadRequest as exc:
            text, failed = str(exc), True
        except Exception as exc:  # the client must get an answer, not a dead server
            text, failed = f"internal error: {type(exc).__name__}", True
        reply["result"] = {"content": [{"type": "text", "text": text}], "isError": failed}
    elif method == "tools/call":
        reply["error"] = {"code": -32602, "message": "Unknown tool"}
    else:
        reply["error"] = {"code": -32601, "message": "Method not found"}
    return reply


def serve_mcp(
    sources: Sources, version: str, stdin: TextIO | None = None, stdout: TextIO | None = None
):
    out = stdout or sys.stdout
    for line in stdin or sys.stdin:
        if not line.strip():
            continue
        try:
            reply = handle_mcp(json.loads(line), sources, version)
        except json.JSONDecodeError:
            reply = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        if reply is not None:
            out.write(json.dumps(reply) + "\n")
            out.flush()


def make_http_server(host: str, port: int, sources: Sources) -> ThreadingHTTPServer:
    routes = {"/v1/check-wallets": check_wallets, "/v1/audit-signals": audit_signals}

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            ok = self.path == "/health"
            self._reply(200 if ok else 404, {"ok": True} if ok else {"error": "not found"})

        def do_POST(self) -> None:
            # Requiring JSON makes browsers preflight, so other sites cannot call a local server.
            if self.headers.get_content_type() != "application/json":
                return self._reply(415, {"error": "send application/json"})
            route = routes.get(self.path)
            if not route:
                return self._reply(404, {"error": "not found"})
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 < size <= MAX_BODY:
                    raise BadRequest("body is empty or too large")
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise BadRequest("body must be a JSON object")
                self._reply(200, asyncio.run(route(body, sources)))
            except (BadRequest, json.JSONDecodeError, UnicodeDecodeError) as exc:
                self._reply(400, {"error": str(exc)})
            except Exception as exc:
                self._reply(502, {"error": f"upstream failure: {type(exc).__name__}"})

        def log_message(self, *args: Any) -> None:
            pass

    return ThreadingHTTPServer((host, port), Handler)
