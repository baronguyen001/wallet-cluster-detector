# Changelog

## Unreleased

- Add a Python SDK for alert checks and historical audits, with an offline bot gate and integration guide.

## v1.0.0 - unreleased

Added

- `clusterdetect audit`: which wallets behind a signal act together, and follower returns after delay and costs. Markdown, HTML or JSON.
- `clusterdetect mcp` and `clusterdetect serve` for AI agents and other programs.
- `examples/independence_study`: a reproducible pilot on public data.
- With a Helius key, `audit` finds the first funder of very active wallets too.
- A web page that checks who funded the wallets in one pasted alert, with nothing to install.

Fixed

- Paper trades were opened but never priced or closed. Every scan now settles them.
- A dead token was closed at its peak price. It is now a total loss.
- `audit` counted a price spike in the last candle before trading stopped as a profit.
- Wallets with version 1 transactions had no funding result, because the RPC refused the request.
- Partial take-profits were ignored, and costs were never charged.
- USDC and USDT buys had no USD value, and buys of unknown size passed the size filter.
- Every cluster earned the "wallet score clears the floor" bonus.
- Two watched wallets in one transaction were stored as one. Old databases migrate on start.
- A cluster that kept growing was not updated.
- Winner discovery counted pools and fee accounts as buyers.

## v0.5.0 - 2026-07-29

- Added **paper-trade quality metrics** (`clusterdetect stats`): win rate, expectancy,
  profit factor, max drawdown of the simulated equity curve, win/loss streaks, median
  hold time and a breakdown by exit reason, computed from the closed paper trades
  already in the local database. This is the distribution view; the existing `pnl`
  command stays the per-calendar-day view.
- Added an offline **threshold sensitivity grid** (`clusterdetect calibrate`): re-runs the
  existing detector over the swaps you already stored for every combination of
  `--min-wallets`, `--window` and `--score`, so the tuning knobs can be picked from data
  instead of guessed. It also highlights the most selective combinations that still
  detect something. Unlike `backtest` (one configuration), this compares many side by side.
- Both commands support `--format text|json|markdown`, so a run can be pasted straight
  into a README, an issue or a notebook.
- New `clusterdetect.analytics` package holding both as pure functions — no network, no
  new data collection, no per-identity analysis: they only reshape rows already on disk.

## v0.4.0 - 2026-06-21

- Added a **static HTML report** (`clusterdetect report`) that renders the
  clusters already in the database as a single self-contained page (token, tier,
  score, wallet count, total USD, detected-at). Pure templating, no JavaScript,
  no network — read-only presentation of public-data clusters.
- Added a **cluster graph export** (`clusterdetect graph --format json|dot|graphml`)
  that reshapes detected clusters into a bipartite wallet/token graph for offline
  visualisation in Gephi, Cytoscape or networkx. A wallet seen across clusters
  becomes one shared node. Pure transform of existing data; collects nothing new.
- Both are framework/presentation tooling — no new tracking or data collection.

## v0.3.0 - 2026-06-10

- Added a keyless **Base / EVM read adapter** (`clusterdetect.clients.evm`) that reconstructs swaps from on-chain ERC-20 `Transfer` logs and normalizes them into the same swap shape as the Solana parser. Opt in with `clusterdetect scan --chain base`; the default Solana path is unchanged. BYO endpoint via `EVM_RPC_URL`, otherwise the free public Base RPC is used.
- Added an **inbound webhook receiver** (`clusterdetect.schedule.webhook` + `clusterdetect webhook`) that accepts a Helius-style swap payload for lower-latency cluster capture. HMAC-SHA256 signature-verified (BYO `WEBHOOK_SECRET`, constant-time check, no default secret), feeds the existing pipeline, and never trades.
- Added examples for both (`examples/base_adapter`, `examples/webhook`) that run fully offline, plus fixtured tests with no live network.

## v0.2.0 - 2026-06-04

- Added an opt-in Pump.fun graduation filter with `filters.pumpfun_graduation` and `clusterdetect scan --graduated-only`.
- Added Discord webhook alerts with `alert.channel = telegram|discord|both`.
- Added `clusterdetect export` and `clusterdetect rank` for cluster CSV/JSON export and leaderboard review.

## v0.1.0 - 2026-06-03

- Initial public MIT release of `wallet-cluster-detector`.
- Added Helius client with rate limiting, circuit breaker, key rotation, credit tracking, and signature-first polling.
- Added swap parser, score-weighted cluster detector, generic rule reasoner, watchlist winner-discovery, paper trader, Telegram alerts, optional Gemini commentary, scheduler emitters, examples, docs, and tests.

## Roadmap

- v0.3: webhook subscription adapter. (shipped)
- v0.3: Base wallet-tracking once the wallet layer is wired. (shipped: read adapter)
- v0.4: cluster scoring by recency and public paper-trade performance.
- v0.4: stronger anti-honeypot checks around LP and mint authority data.
