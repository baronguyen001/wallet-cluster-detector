import io
import json
import threading

import httpx
import pytest

from clusterdetect.audit.commands import parse_horizon
from clusterdetect.audit.funding import Funding
from clusterdetect.audit.render import to_html, to_markdown
from clusterdetect.audit.run import Settings, Signal, load_csv, parse_ts, run_audit
from clusterdetect.audit.service import make_http_server, serve_mcp
from clusterdetect.cli import main

W = ["A" * 40, "B" * 40, "C" * 40]
TOKEN = "T" * 40


class Funders:
    """A and B share a private funder. C was funded by an exchange."""

    async def funding(self, wallet):
        parent = {W[0]: "F", W[1]: "F", W[2]: "EX", "F": "X", "X": "Y"}.get(wallet)
        if wallet == "EX":
            return Funding(wallet, "busy")
        return (
            Funding(wallet, "funded", parent, f"sig-{wallet[0]}", 1, 1)
            if parent
            else Funding(wallet, "unknown")
        )


class Prices:
    async def candles(self, token, start, end):
        return [[t, p, p, p, p, 1] for t, p in ((1000, 1.0), (1160, 2.0), (4700, 3.0))]


class BrokenPrices:
    async def candles(self, token, start, end):
        raise RuntimeError("down")


SIGNAL = Signal(TOKEN, 1100, tuple(W), 1000)
SETTINGS = Settings(horizons=(3600,), cost_pct=0)


async def test_audit_reports_actors_and_the_gap_between_leader_and_follower():
    report = await run_audit([SIGNAL], Funders(), Prices(), settings=SETTINGS, now=10**6)
    assert (report["wallets"], report["actors_at_most"]) == (3, 2)
    assert report["groups"] == {"linked": 1, "no_link_found": 0, "unresolved": 0}
    row = report["rows"][0]
    assert row["follower"]["1h"]["net"] == pytest.approx(0.5)
    assert row["leader"]["1h"]["net"] == pytest.approx(1.0)
    json.dumps(report)


async def test_price_failure_keeps_the_actor_count():
    report = await run_audit([SIGNAL], Funders(), BrokenPrices(), settings=SETTINGS, now=10**6)
    assert report["rows"][0]["price_error"] == "down"
    assert report["actors_at_most"] == 2
    assert "3 → 2" in to_markdown(report)


async def test_mostly_unknown_funding_is_not_called_independent():
    report = await run_audit([Signal(TOKEN, 1, (W[2],))], Funders(), None)
    assert report["groups"]["unresolved"] == 1


async def test_rendered_reports_escape_input():
    bad = Signal("<script>|x", 1100, tuple(W), 1000)
    report = await run_audit([bad], Funders(), Prices(), settings=SETTINGS, now=10**6)
    assert "<script>" not in to_html(report)
    assert "<script>/x" in to_markdown(report)
    assert "+50.0%" in to_html(report)


def test_csv_and_timestamps(tmp_path):
    f = tmp_path / "s.csv"
    f.write_text("token,timestamp,wallets\nT,2026-12-01T00:00:00Z,a; b;a\n", encoding="utf-8")
    assert load_csv(f) == [Signal("T", 1796083200, ("a", "b"))]
    assert parse_ts("1796083200000") == 1796083200
    with pytest.raises(ValueError, match="timezone"):
        parse_ts("2026-12-01 00:00:00")
    f.write_text("token,timestamp\nT,1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="signal 1"):
        load_csv(f)
    assert parse_horizon("24h") == 86400


def sources():
    return Funders(), Prices()


def mcp(*messages):
    out = io.StringIO()
    lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
    serve_mcp(sources, "1", io.StringIO("\n".join(lines) + "\n"), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def call(name, arguments):
    return {
        "jsonrpc": "2.0",
        "id": 9,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


def test_mcp_session():
    init, tools, result, bad, unknown, parse = mcp(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26"},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        call("check_wallets", {"wallets": W}),
        call("check_wallets", {"wallets": ["nope!"]}),
        {"jsonrpc": "2.0", "id": 3, "method": "nope"},
        "{broken",
    )
    assert init["result"]["protocolVersion"] == "2025-03-26"
    assert [t["name"] for t in tools["result"]["tools"]] == ["check_wallets", "audit_signals"]
    assert json.loads(result["result"]["content"][0]["text"])["at_most"] == 2
    assert (
        bad["result"]["isError"] and "not a Solana address" in bad["result"]["content"][0]["text"]
    )
    assert unknown["error"]["code"] == -32601
    assert parse["error"]["code"] == -32700


def test_http_api():
    server = make_http_server("127.0.0.1", 0, sources)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{server.server_address[1]}", trust_env=False
        ) as c:
            assert c.get("/health").json() == {"ok": True}
            assert c.post("/v1/check-wallets", json={"wallets": W}).json()["at_most"] == 2
            body = {"signals": [{"token": TOKEN, "timestamp": 1100, "wallets": W}]}
            assert c.post("/v1/audit-signals", json=body).json()["signals"] == 1
            body["trades"] = [
                {"wallet": w, "token": t, "timestamp": 100 * i}
                for i, t in enumerate("xyz", 1)
                for w in W
            ]
            assert c.post("/v1/audit-signals", json=body).json()["actors_at_most"] == 1
            assert c.post("/v1/audit-signals", json={**body, "trades": [{}]}).status_code == 400
            assert c.post("/v1/check-wallets", json={"wallets": []}).status_code == 400
            assert c.post("/v1/check-wallets", json=[]).status_code == 400
            assert c.post("/v1/check-wallets", content="{}").status_code == 415
            assert c.post("/nope", json={}).status_code == 404
    finally:
        server.shutdown()
        server.server_close()


def test_cli_audits_a_csv(tmp_path, monkeypatch, capsys):
    from clusterdetect.audit import commands

    class Source(Funders):
        async def close(self):
            pass

    monkeypatch.setattr(commands, "funding_source", lambda cfg: Source())
    f = tmp_path / "s.csv"
    f.write_text(f"token,timestamp,wallets\n{TOKEN},1100,{';'.join(W)}\n", encoding="utf-8")
    out = tmp_path / "r.html"
    assert main(["audit", "--csv", str(f), "--no-prices", "--out", str(out)]) == 0
    assert "at most 2 actors" in out.read_text(encoding="utf-8")
    trades = tmp_path / "t.csv"
    lines = [f"{w},{t},{100 * i}" for i, t in enumerate("xyz", 1) for w in W]
    trades.write_text("wallet,token,timestamp\n" + "\n".join(lines), encoding="utf-8")
    assert (
        main(["audit", "--csv", str(f), "--trades", str(trades), "--no-prices", "--out", str(out)])
        == 0
    )
    assert "at most 1 actors" in out.read_text(encoding="utf-8")
    trades.write_text("wallet,token\na,b\n", encoding="utf-8")
    assert main(["audit", "--csv", str(f), "--trades", str(trades)]) == 2
    assert main(["audit", "--csv", str(f), "--out", "r.pdf"]) == 2
    assert main(["audit", "--csv", str(tmp_path / "missing.csv")]) == 2
    assert main(["audit"]) == 1


async def test_wallets_with_history_are_checked_even_when_funding_is_not():
    def buy(wallet, token, ts):
        return {"wallet": wallet, "token_mint": token, "timestamp": ts, "side": "buy"}

    class Unknown:
        async def funding(self, wallet):
            return Funding(wallet, "busy")

    apart = [buy(w, t, 100 * i + 30 * k) for i, t in enumerate("xyz") for k, w in enumerate(W)]
    together = [buy(w, t, 100 * i) for i, t in enumerate("xyz") for w in W]
    late = [{**b, "timestamp": b["timestamp"] + 5000} for b in together]
    for history, group in ((apart, "no_link_found"), (together, "linked"), (late, "unresolved")):
        report = await run_audit([SIGNAL], Unknown(), None, history=history)
        assert report["groups"][group] == 1
