# wallet-cluster-detector

**Five smart wallets bought the same token. Is that five opinions, or one actor with five wallets?**

An open-source, read-only auditor for wallet signals on Solana. Give it past alerts from any tool and it reports which wallets act together, and what someone following those alerts would have earned after delay and costs.

![CI](https://github.com/baronguyen001/wallet-cluster-detector/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

[![Watch the 46-second intro video](docs/intro.png)](docs/intro.mp4)

**[Try it in your browser](https://baronguyen001.github.io/wallet-cluster-detector/)**: guess how many buyers are behind a real alert, then see the evidence.

**[Check an alert without installing](https://baronguyen001.github.io/wallet-cluster-detector/check.html)**: paste wallet addresses, see who funded them.

[Watch the 46-second intro](docs/intro.mp4) · [Read the deck](docs/deck.pdf)

## Audit your signals

[Install](#install) first, then:

```bash
clusterdetect audit --csv signals.csv --trades trades.csv --horizon 1h --horizon 24h --out report.html
```

`signals.csv` holds the alerts. `trades.csv` holds past buys of the same wallets (`wallet,token,timestamp`); it is optional, but without it the tool cannot see whether wallets buy in step. No API key is required.

```csv
token,timestamp,wallets
<token mint>,2026-12-01T08:30:00Z,<wallet 1>;<wallet 2>;<wallet 3>
```

Without `--csv`, it audits the clusters this tool has already stored, using the stored swaps as trading history.

| Question | How it is answered |
| --- | --- |
| Do these wallets act together? | They bought 3+ other tokens within 2 seconds of each other before the signal, or a private wallet funded both. Funding links come with the transactions that prove them. |
| What did followers earn? | Buy at the first price after your delay, sell at each horizon, pay costs on both sides. A token that stopped trading is a total loss. |
| Is the difference real? | Medians with 95% bootstrap intervals. Below 30 signals per group it says there is not enough data. |

**Pilot result.** In 100 clusters from one day of public data, 16 contained wallets that had already bought 3+ other tokens within 10 seconds of each other. Random timing produces about 1. With the stricter 2-second window the tool uses, it was 11 against 0.1. After costs, 78% of followers lost money within an hour, and the first wallet did no better. Method, code and limits: [independence study](examples/independence_study/).

### Limits

- Acting together is not proof of one owner. Separate bots can react to the same trigger.
- No link found is not proof of independence.
- Without `--trades` or stored swaps, only funding is checked, and most active wallets will show as unchecked. `check_wallets` checks funding only.
- The public RPC cannot walk back through very active wallets. In the pilot it resolved 1% of them. With a Helius key (the free plan is enough) the tool reads the oldest transactions first, and on a second day it found the first funder of 96% of 361 wallets. More than half of those funders were busy accounts, so many wallets still show as unchecked. Exchanges and other busy accounts are never used to link wallets.
- Prices come from the token's deepest pool today, which favours tokens that survived.

### Use it from code or an AI agent

```python
from clusterdetect import check_wallets

result = check_wallets(alert["wallets"])
print(result.verdict, result.evidence)
if result.should_skip or result.unchecked:
    return  # inside your bot's alert handler: skip this alert
```

[Integration guide](docs/integration.md) and [offline bot gate](examples/bot_gate/).

```bash
clusterdetect mcp      # MCP server over stdio: check_wallets, audit_signals
clusterdetect serve    # HTTP on 127.0.0.1:8788: /v1/check-wallets, /v1/audit-signals
```

Funding lookups use the public Solana RPC, `SOLANA_RPC_URL`, or your Helius key if one is set. Nothing here signs or trades.

## Detect clusters

The rest of this page covers the live detector, which produces signals you can then audit.

![Anonymized Telegram alert](screenshots/hero_telegram_alert.png)

## 30-second example

```python
from clusterdetect import ClusterDetector, ClusterScorer, TelegramAlerter

swaps = [
    {"signature": "s1", "wallet": "DemoA", "timestamp": 100, "side": "buy", "token_mint": "DemoMint", "usd_value": 40},
    {"signature": "s2", "wallet": "DemoB", "timestamp": 220, "side": "buy", "token_mint": "DemoMint", "usd_value": 55},
    {"signature": "s3", "wallet": "DemoC", "timestamp": 500, "side": "buy", "token_mint": "DemoMint", "usd_value": 25},
]

detector = ClusterDetector(min_wallets=3, window_minutes=15, min_total_score=6)
clusters = detector.detect(swaps, {"DemoA": 3, "DemoB": 2, "DemoC": 1})
review = ClusterScorer().evaluate(
    clusters[0],
    {"symbol": "DEMO", "liquidity_usd": 80000, "mcap": 900000},
    None,
    [{"address": w, "score": clusters[0].wallet_scores[w]} for w in clusters[0].wallets],
)
print(review.one_liner)
```

## Architecture

```mermaid
flowchart LR
  H[Helius + enrichers] --> P[swap parser]
  P --> C[score-weighted cluster detector]
  C --> R[rule reasoner]
  R --> A[Telegram / Discord alert]
  R --> T[paper trade]
  R -. optional .-> G[Gemini narration]
  A -. optional .-> S[scheduler]
```

## What's included

- Helius client with rate-limit, circuit breaker, multi-key rotation, daily budget, signature-first polling, and redacted logs.
- Swap parser for Helius enhanced SWAP transactions, including raw amount formats and inner swap fallback.
- Score-weighted sliding-window cluster detector.
- Keyless **Base / EVM read adapter**: reconstructs swaps from on-chain ERC-20 transfers, normalized to the same swap shape, so detection runs on Base via `scan --chain base`.
- Inbound **webhook receiver**: accepts a signature-verified Helius-style swap payload for lower-latency cluster capture, no extra polling credits.
- Rule-based signal reasoner with STRONG / OK / RISKY / SKIP outputs.
- DexScreener, GeckoTerminal, Rugcheck, and Pump.fun enrichers. All are free public sources.
- Optional Pump.fun graduation gate for graduated or near-graduation launch clusters.
- Winner-discovery watchlist builder: reverse-engineer early buyers from recent winners instead of buying a list.
- Telegram or Discord alerts, optional Gemini commentary, scheduler snippets, SQLite persistence, cluster export, rank leaderboard, and a parameterized paper-trade simulator.

## Helius free-tier survival

Helius free credits are monthly, not daily. This client rotates keys on the `"max usage reached"` response, opens a 24h circuit when all keys are exhausted, and keeps a local credit counter so loops stop before they become abusive. See [docs/helius_setup.md](docs/helius_setup.md).

![Helius circuit log](screenshots/helius_circuit_log.png)

## Build your own watchlist

The detector ships dummy wallets only. Wallets found by looking back at winners always look good on those same winners, so judge them only on signals that came after you added them. Use [examples/winner_discovery](examples/winner_discovery/) or paste your own scored list. This is a framework, bring your own watchlist + thresholds.

![Cluster signal vs single wallet](screenshots/cluster_signal_vs_single.png)

## Install

PyPI publish is pending. Until the first PyPI release, install from GitHub:

```bash
pip install git+https://github.com/baronguyen001/wallet-cluster-detector.git
clusterdetect init-db
clusterdetect doctor
clusterdetect discover 20 --dry
clusterdetect scan --graduated-only
clusterdetect export --format csv --out clusters.csv
clusterdetect rank
```

## Alerts and filters

Use Telegram, Discord, or both:

```yaml
alert:
  channel: both
  webhook_url: https://discord.com/api/webhooks/WEBHOOK_ID/WEBHOOK_TOKEN
```

Set `DISCORD_WEBHOOK_URL` in `.env` for Discord. To only surface clusters whose target token is already graduated or near graduation on Pump.fun, set:

```yaml
filters:
  pumpfun_graduation: true
```

Or run one scan with `clusterdetect scan --graduated-only`.

## Export and leaderboard

Export detected clusters from SQLite for review:

```bash
clusterdetect export --format json --out clusters.json
clusterdetect export --format csv --out clusters.csv
clusterdetect rank --limit 20
```

The export includes token mint, wallet count, public wallet-score total, tier flag, timestamp, and total cluster buy value.

## Report and graph (read-only)

Two read-only views of clusters that are *already* detected — they format what is
in the database and collect nothing new:

```bash
# A single self-contained HTML summary page (no JS, no network)
clusterdetect report --out clusters_report.html

# A wallet/token graph for Gephi / Cytoscape / networkx
clusterdetect graph --format graphml --out clusters.graphml
clusterdetect graph --format dot --out clusters.dot
clusterdetect graph --format json
```

In the graph a wallet that shows up across several clusters becomes one shared
node, which is exactly what makes coordinated buying easy to see.

## Performance and calibration (offline)

Two offline views over data that is already on disk — no network, no new collection:

```bash
# Quality metrics for the closed paper trades: win rate, expectancy, profit factor,
# max drawdown, streaks, hold time, and a per-exit-reason breakdown.
clusterdetect stats
clusterdetect stats 30 --format markdown

# What-if grid: re-run the detector over stored swaps for every threshold combination,
# so min-wallets / window / score come from data instead of a guess.
clusterdetect calibrate 30 --min-wallets 2,3,4 --window 5,15,30 --score 4,6,9
clusterdetect calibrate --format json
```

`pnl` answers "what did each day look like", `stats` answers "what does the distribution
look like", and `calibrate` answers "how many clusters would each threshold produce". It does not measure
profit; use `audit` for that.
Both new commands take `--format text|json|markdown`.

## Base / EVM (opt-in)

The detector started Solana-only. v0.3.0 adds a keyless **Base** read adapter that reconstructs swaps from on-chain ERC-20 `Transfer` logs and normalizes them into the same swap shape, so the existing cluster detector runs on Base unchanged. The default Solana path is untouched.

```bash
# Offline demo (no RPC, no keys):
python examples/base_adapter/run_base.py

# Live: add wallets with chain=base to your watchlist, then opt in:
clusterdetect scan --chain base
```

It reads the free public Base RPC (`https://mainnet.base.org`) by default. Bring your own endpoint via `EVM_RPC_URL` for higher rate limits. See [examples/base_adapter](examples/base_adapter/).

## Webhook receiver (lower latency)

Instead of polling Helius, run an inbound **webhook receiver** that ingests pushed swaps the moment they land and feeds them into the same pipeline. It is HMAC-SHA256 signature-verified (bring your own `WEBHOOK_SECRET`, constant-time check, no default secret) and never trades.

```bash
# Offline demo (no socket, no keys):
python examples/webhook/post_swap.py

# Live receiver — point your Helius webhook here:
WEBHOOK_SECRET=your-shared-secret clusterdetect webhook --host 127.0.0.1 --port 8787
```

Every request must carry `X-Webhook-Signature: sha256=<hmac>`. See [examples/webhook](examples/webhook/).

For development:

```bash
pip install -e ".[dev,viz]"
pytest -q
```

## Comparison

| Tool | Focus | This repo differs by |
| --- | --- | --- |
| Birdeye / Solscan tracker | Inspect token or wallet manually | Programmable cluster detection and paper trading |
| Cielo Finance | Hosted alerts, including several wallets buying one token | Open code; checks whether those wallets act together and what followers earned |
| CredLayer | Sybil screening for launchpads | Audits trading signals and their returns |
| MadeOnSol | Hosted signals with published hit rates | Audits your own signals, from any source |
| Paid wallet lists | Static source of wallets | Winner-discovery builds your own list from recent public winners |

## Trawlkit case study

This is one application of the `scrape -> score -> AI -> alert -> schedule` pattern used by [Trawlkit](https://github.com/baronguyen001/Trawlkit). For free automation learning material, see [ai-automation-skills](https://github.com/baronguyen001/ai-automation-skills).

-> Build the full bot with [Trawlkit](https://github.com/baronguyen001/Trawlkit).

## Disclaimer

Research and education only. This is not financial advice. You bring your own API keys, wallet list, thresholds, execution rules, and risk management.
