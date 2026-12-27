# Integrate an alert check

Install from the repository (no database setup is needed for the SDK):

```bash
pip install git+https://github.com/baronguyen001/wallet-cluster-detector.git
```

Pass the wallets from your alert before your bot considers following it:

```python
from clusterdetect import check_wallets

result = check_wallets(alert["wallets"])
print(result.verdict, result.evidence)
if result.should_skip or result.unchecked:
    return  # skip this alert; this example requires every wallet to be checked
```

The `return` belongs inside your bot's alert handler. This snippet checks funding
only. [Run the bot gate](../examples/bot_gate/) with `--demo` for bundled fake data,
no key and no network. Its exit codes are 0 (allowed), 2 (linked), 3 (could not check).

`check_wallets(wallets, *, rpc_url=None, helius_api_key=None, sources=None)` returns
a frozen `WalletCheck`. An explicit Helius key selects Helius; otherwise the SDK
uses `rpc_url`, then `SOLANA_RPC_URL`, then the public Solana RPC. It does not load
`.env` or implicitly read a Helius key. `sources` is an optional factory returning
funding and price sources; the service closes both after each call.

Inside an event loop, use `await acheck_wallets(...)` or
`await aaudit_signals(...)` imported from `clusterdetect.sdk`. The synchronous
functions raise `RuntimeError` there with a hint to use the async variant.
Service validation errors surface as `clusterdetect.audit.service.BadRequest`.
Other upstream exceptions can propagate; callers should handle failures.

For historical alerts, `audit_signals(signals, *, trades=None, delay_seconds=60,
rpc_url=None, helius_api_key=None, sources=None)` returns the untouched service
report dict. Each signal has `token`, `timestamp`, `wallets` and optional
`first_buy_ts`; each trade has `wallet`, `token`, `timestamp` and optional `side`.
Timestamps can be Unix seconds or ISO strings with a timezone. The service fixes
horizons at 1h and 24h, costs at 2% per side, and funding depth at two hops.
It accepts 1–50 signals, up to 25 wallets per signal, up to 5,000 trades and
`delay_seconds` from 0 to 86,400. The report includes `settings`, `generated_at`,
`groups`, and `rows` with `independence`, `follower`, and `leader` results.

For HTTP, start `clusterdetect serve` locally, then use the equivalent funding check:

```bash
curl -X POST http://127.0.0.1:8788/v1/check-wallets \
  -H 'Content-Type: application/json' \
  -d '{"wallets":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"]}'
```

Those addresses are illustrative; live HTTP uses real RPC data. HTTP returns the
raw service dict, without the SDK wrapper. Historical audits use
`POST /v1/audit-signals` with `signals`, optional `trades` and `delay_seconds`.
`clusterdetect mcp` exposes the tools `check_wallets` and `audit_signals` over stdio.
The CLI servers use their existing configuration, including a configured Helius key.

| SDK field | Meaning |
| --- | --- |
| `verdict` | `linked` if groups shrink; otherwise `no_link_found` if coverage is at least 0.5, else `unresolved`. These are the historical audit's group labels. |
| `should_skip` | True only for `linked`; False can still mean insufficient data. |
| `linked_groups` | Groups containing two or more wallets. |
| `evidence` | Raw `links`: wallet pair, kind, optional intermediary, transaction signatures and detail. |
| `unchecked` | Raw `unresolved`: wallets lacking enough data to check. |
| `raw` | Unmodified service dict: `wallets` count, `at_most` actors, all `groups`, `links`, `unresolved`, `shrinks`, `coverage`, `note`. |

Actual output from `python examples/bot_gate/gate.py --demo` (exit 2):

```json
{
  "verdict": "linked",
  "evidence": [
    {
      "a": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
      "b": "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB",
      "kind": "direct_funding",
      "via": null,
      "signatures": [
        "demo-transfer"
      ],
      "detail": ""
    }
  ],
  "raw": {
    "wallets": 2,
    "at_most": 1,
    "groups": [
      [
        "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
      ]
    ],
    "links": [
      {
        "a": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        "b": "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB",
        "kind": "direct_funding",
        "via": null,
        "signatures": [
          "demo-transfer"
        ],
        "detail": ""
      }
    ],
    "unresolved": [],
    "shrinks": true,
    "coverage": 1.0,
    "note": "At most 1 separate actors behind 2 wallets. No link found does not prove independence."
  }
}
```

## Limits and request cost

Acting together is not proof of one owner: separate bots can react to the same
trigger. No link found is not proof of independence. Without trades or stored
swaps, only funding is checked and most active wallets will be unchecked;
`check_wallets` always checks funding only. Public RPC cannot walk back through
very active wallets: the README pilot resolved 1%. With a Helius key, oldest-first
lookups found the first funder of 96% of 361 wallets on a second day, but more than
half of those funders were busy, leaving many wallets unchecked. Exchanges and
other busy accounts are never used as shared funders to link wallets. Historical
prices use the token's deepest pool today, which favours survivors.

For N input wallets (maximum 25), a two-hop check looks up at most 3N distinct
addresses, including the last funders to check whether they are busy. With default
public RPC settings, each uncached address uses up to two
`getSignaturesForAddress` calls and up to three `getTransaction` calls (at most
15N logical calls total). Helius uses one `getTransactionsForAddress` call plus,
when funding is found, up to five signature-page calls (at most 18N total).
Each logical call can attempt HTTP up to five times. Sources cache results within
a call; the SDK creates fresh sources for each invocation. Wallet checks request
no prices. Historical audits also fetch GeckoTerminal pools/candles, with retries;
there is no fixed monetary cost in the code. Provider rates and limits determine it.
