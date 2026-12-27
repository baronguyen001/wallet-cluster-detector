# Bot gate

From a checkout with the package installed, run:

```bash
python examples/bot_gate/gate.py --demo
python examples/bot_gate/gate.py WALLET_1 WALLET_2
```

The demo uses bundled fake funding records, makes no network requests, prints JSON
with verdict, evidence and the raw response, and exits **2** because its wallets are linked.
For a source checkout without an editable install, set `PYTHONPATH=src` first
(PowerShell: `$env:PYTHONPATH = "$PWD/src"`).

Call `gate(wallets_from_alert)` from your bot before considering a trade.
Exit codes: **0** = following is allowed by this gate (all wallets checked, no link
found); **2** = skip because wallets are linked; **3** = could not check every
wallet or an error occurred. Linked evidence takes priority over unchecked wallets.
The gate prints exception types without upstream messages, which might contain URLs.

Live mode checks funding only, using `SOLANA_RPC_URL` or the public Solana RPC.
To supply a Helius key explicitly, use the SDK directly as described in the
[integration guide](../../docs/integration.md). This example never builds, signs,
or sends a transaction. Exit 0 does not establish independence or profitability.
